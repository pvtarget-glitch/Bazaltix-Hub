"""Fixed local Compose probes. Runs inside the source container with Python stdlib only."""
import datetime
import http.client
import json
import os
from pathlib import Path
import re
import signal
import socket
import sys
import uuid

ENDPOINTS={"crm":("api",3000),"analytics":("analytics",8130),"docs":("docs",8100),
           "desk":("desk",8110),"forms":("forms",8090)}
SCOPES={"forms":{"orders:create"},"desk":{"orders:create","orders:status"},"portal":{"orders:status"}}
DELIVERY={"forms:crm","desk:crm","forms:analytics"}
SETTINGS=Path("/app/data/settings.json")
CODES={"missing","external","identity","dns","refused","timeout","http","invalid","unavailable",
       "absent","unauthorized","forbidden","scope","legacy","api","authorized","receipt","mismatch","limited"}


class Failure(Exception):
    pass


def request(target,path,key="",event=None):
    conn=http.client.HTTPConnection(*ENDPOINTS[target],timeout=3)
    try:
        headers={"Accept":"application/json","Content-Type":"application/json"}
        if key:
            headers["Authorization"]="Bearer "+key
        conn.request("GET" if event is None else "POST",path,
                     body=json.dumps(event) if event is not None else None,headers=headers)
        response=conn.getresponse()
        if response.status!=200:
            statuses={401:"unauthorized",403:"forbidden",429:"limited"}
            if key:
                statuses[404]="legacy"
            raise Failure(statuses.get(response.status,"http"))
        raw=response.read(32769)
        if len(raw)>32768:
            raise Failure("invalid")
        result=json.loads(raw)
        if not isinstance(result,dict):
            raise Failure("invalid")
        return result
    finally:
        conn.close()


def probe(pair,receipt=""):
    source,target=pair.split(":")
    host,port=ENDPOINTS[target]
    url=os.getenv(target.upper()+"_URL","")
    key=os.getenv(target.upper()+"_KEY","")
    if pair=="forms:crm" and SETTINGS.exists():
        cfg=json.loads(SETTINGS.read_text())
        if cfg.get("crm") is not True:
            return "missing"
        url,key=cfg.get("url",""),cfg.get("key","")
    if not url:
        return "missing"
    if url.rstrip("/")!=f"http://{host}:{port}":
        return "external"
    health=request(target,"/api/health")
    if health.get("status")!="ok":
        return "unavailable"
    if target=="crm":
        if health.get("db")!="ok":
            return "unavailable"
    elif request(target,"/.well-known/bazaltix.json").get("id")!=target:
        return "identity"
    if target not in ("analytics","crm") or source=="docs":
        return "api"
    pattern=r"bzk_[a-f0-9]{64}" if target=="crm" else r"[a-f0-9]{64}"
    if not isinstance(key,str) or not re.fullmatch(pattern,key):
        return "absent"
    route="/api/v1/"+("events" if target=="crm" else "outcomes")
    check=request(target,route+"/check",key)
    if check.get("service")!=target:
        return "identity"
    if target=="crm" and not SCOPES[source].issubset(check.get("scopes",[])):
        return "scope"
    if not receipt:
        return "authorized"
    if pair not in DELIVERY or not re.fullmatch("[0-9a-f]{32}",receipt):
        return "invalid"
    if target=="crm":
        receipt=str(uuid.UUID(hex=receipt,version=4))
        event=dict(id=receipt,type="crm.order.create.v1",
                   occurredAt=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   data=dict(name="Hub Test",title="Bazaltix Hub test",phone="0000000000"))
    else:
        event=dict(ref=receipt,ticket="0"*48,step=1)
    reply=request(target,route+"/test",key,event)
    return ("receipt" if reply.get("receipt")==receipt and reply.get("service")==target
            and reply.get("stored") is False else "mismatch")


def run(pair,receipt):
    try:
        return probe(pair,receipt)
    except Failure as err:
        return str(err)
    except socket.gaierror:
        return "dns"
    except ConnectionRefusedError:
        return "refused"
    except TimeoutError:
        return "timeout"
    except (OSError,http.client.HTTPException):
        return "unavailable"
    except (TypeError,AttributeError,ValueError,RecursionError):
        return "invalid"


if __name__=="__main__":
    signal.alarm(12)
    print(run(sys.argv[1],sys.argv[2]))
