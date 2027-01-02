"""Typed, owner-only settings for local Compose projects. Never return raw env files."""
import hmac
import os
import re
import secrets
import socket
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import agent
import pair
import pairing

PORTS=dict(crm=8080,forms=8090,docs=8100,desk=8110,portal=8120,analytics=8130,monitor=8150,flow=8160,notify=8170)
EXTRA={
    "crm":{"FLOW_DOCS_TEMPLATE":"","ALLOW_REGISTRATION":"first","TZ":"Europe/Moscow"},
    "docs":{"CRM_DOCS_TEMPLATES":"1,2,3,4","TZ":"Europe/Moscow"},
    "desk":{"MONITOR_AGENT":"admin","RESPONSE_HOURS":"4","WIDGET_ORIGIN":""},
}
SIGNING=secrets.token_bytes(32)


def defaults(pid):
    return {pid.upper()+"_PORT":str(PORTS[pid]),**EXTRA.get(pid,{})}


def validate(pid,fields):
    if not isinstance(pid,str) or pid not in PORTS or not isinstance(fields,dict) or not fields:
        raise ValueError()
    for key,v in fields.items():
        if key not in defaults(pid) or not isinstance(v,str) or len(v)>200:
            raise ValueError()
        if key=="MONITOR_AGENT":
            if not re.fullmatch("[a-z0-9_.-]{1,40}",v):
                raise ValueError()
        elif key=="TZ":
            if not re.fullmatch(r"[a-zA-Z0-9_+-]+(?:/[a-zA-Z0-9_+-]+)*",v):
                raise ValueError()
            try:
                ZoneInfo(v)
            except ZoneInfoNotFoundError:
                raise ValueError() from None
        elif key=="ALLOW_REGISTRATION":
            if v not in ("first","true","false"):
                raise ValueError()
        elif key=="FLOW_DOCS_TEMPLATE":
            if v and not re.fullmatch("[1-9][0-9]{0,8}:[1-9][0-9]{0,8}",v):
                raise ValueError()
        elif key=="CRM_DOCS_TEMPLATES":
            if not re.fullmatch(r"[1-9][0-9]*(?:,[1-9][0-9]*)*",v):
                raise ValueError()
        elif key=="WIDGET_ORIGIN":
            if v:
                match=re.fullmatch(r"https?://[a-zA-Z0-9.-]+(?::([0-9]{1,5}))?",v)
                if not match or not 1<=int(match[1] or "80")<=65535:
                    raise ValueError()
        else:
            lo,hi=(1,720) if key=="RESPONSE_HOURS" else (1024,65535)
            if not re.fullmatch("[1-9][0-9]*",v) or not lo<=int(v)<=hi:
                raise ValueError()


def project(pid):
    if pid not in PORTS:
        raise ValueError()
    folder=agent.ROOT.parent/("Bazaltix-"+agent.NAMES[pid])
    if (folder.is_symlink() or not (folder/".git").is_dir() or
        pairing.command(folder,"git","remote","get-url","origin").removesuffix(".git")!=
        "https://github.com/pvtarget-glitch/"+folder.name):
        raise ValueError()
    return folder


def read(pid):
    folder=project(pid)
    raw=pair.read(folder/".env")
    hub=pair.read(agent.ROOT/".env")
    if not hub or (pid!="crm" and not raw):
        raise ValueError()
    values={k:pair.get(raw or "",k) or v for k,v in defaults(pid).items()}
    validate(pid,values)
    digest=hmac.digest(SIGNING,repr((pid,raw,hub)).encode(),"sha256").hex()
    url=pair.get(hub,pid.upper()+"_URL","http://127.0.0.1:"+str(PORTS[pid])).rstrip("/")
    port=values[pid.upper()+"_PORT"]
    sync=url in ("http://127.0.0.1:"+port,"http://localhost:"+port)
    return dict(values=values,revision=digest,sync=sync),folder,raw,hub,url


def service(folder,name):
    files,_=pairing.runtime(folder,name)
    if pairing.command(folder,"git","status","--porcelain","--",*[f.name for f in files]):
        raise ValueError()
    return folder,name,files


def apply(pid,request,job_id):
    changes=request["changes"]
    validate(pid,changes)
    view,folder,raw,hub,url=read(pid)
    original=view["values"]
    if view["revision"]!=request["revision"] or all(original[k]==v for k,v in changes.items()):
        return "changed"
    port=pid.upper()+"_PORT"
    move=changes.get(port,original[port])!=original[port]
    if move and pid=="desk" and any(pair.get(raw,k) for k in ("MONITOR_KEY","FLOW_KEY","FLOW_WRITE_KEY")):
        return "linked"
    if move and pid=="portal" and pair.get(raw,"PORTAL_FLOW_KEY"): return "linked"
    if move and pid=="notify" and pair.get(raw,"NOTIFY_FLOW_KEY"): return "linked"
    if move and pid=="notify" and (agent.ROOT.parent/"Bazaltix-Monitor"/".env").exists():
        monitor=pair.read(project("monitor")/".env") or ""
        if pair.get(monitor,"NOTIFY_KEY") and pair.get(monitor,"NOTIFY_URL").rstrip("/") in (
                "http://127.0.0.1:"+original[port],"http://localhost:"+original[port]):
            return "linked"
    if move and pid=="forms" and pair.get(raw,"FORMS_FLOW_KEY"):
        return "linked"
    if move and pid=="crm" and (agent.ROOT.parent/"Bazaltix-Flow").exists() and pair.get(pair.read(project("flow")/".env") or "","CRM_KEY"):
        return "linked"
    if move:
        try:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",int(changes[port])))
        except OSError:
            return "occupied"
    if any(k in os.environ for k in changes):
        return "override"
    services=[]
    if pid!="crm" or set(changes)-{port}:
        services.append(service(folder,"api" if pid=="crm" else pid))
    if pid=="crm" and move:
        services.append(service(folder,"web"))
    path=folder/".env"
    before={path:raw}
    text=raw or ""
    for k,v in changes.items():
        text=pair.update(text,k,v)
    after={path:text}
    sync=move and view["sync"]
    if sync:
        key=pid.upper()+"_URL"
        if key in os.environ:
            return "override"
        new_url=url.rsplit(":",1)[0]+":"+changes[port]
        before[agent.ROOT/".env"]=hub
        after[agent.ROOT/".env"]=pair.update(hub,key,new_url)
        services.append(service(agent.ROOT,"hub"))

    def verify(applied):
        expected={**original,**changes} if applied else original
        for directory,name,files in services:
            active,env=pairing.runtime(directory,name)
            if active!=files:
                return False
            if name=="hub":
                if env.get(key,"http://127.0.0.1:"+str(PORTS[pid])).rstrip("/")!=(new_url if applied else url):
                    return False
            elif name!="web":
                for field in changes:
                    if field==port and pid not in ("monitor","flow"):
                        continue
                    if env.get(field,"")!=expected[field] and not (
                        field==port and pid in ("monitor","flow") and field not in env and expected[field]==str(PORTS[pid])):
                        return False
        if move and pid not in ("monitor","flow"):
            internal="80" if pid=="crm" else str(PORTS[pid])
            published=pairing.command(folder,"docker","compose","-f","compose.yaml","port",
                                      "web" if pid=="crm" else pid,internal)
            if published!="127.0.0.1:"+expected[port]:
                return False
        return True

    if not verify(False):
        return "changed"
    return pairing.commit_settings(job_id,"settings",before,after,services,verify)


def desk_probe(client="monitor"):
    if client not in ("monitor","flow"):
        raise ValueError()
    folder=project(client)
    script="import notifications; notifications.desk(); print('authorized')"
    if client=="flow":
        script="import main; main.feed(); print('authorized')"
    try:
        answer=pairing.command(folder,"docker","compose","-f","compose.yaml","exec","-T",client,
                               "python","-B","-c",script,timeout=14)
        return answer=="authorized"
    except pairing.ERRORS:
        return False


def connect_incidents(job_id,client="monitor"):
    if client not in ("monitor","flow"):
        raise ValueError()
    desk_key,client_key=("FLOW_KEY","FLOW_KEY") if client=="flow" else ("MONITOR_KEY","DESK_KEY")
    desk,source=project("desk"),project(client)
    services=[service(desk,"desk"),service(source,client)]
    before={folder/".env":pair.read(folder/".env") for folder in (desk,source)}
    d,m=before.values()
    if not d or not m or desk_key not in pair.read(desk/"compose.yaml"):
        return "preflight"
    port=pair.get(d,"DESK_PORT") or "8110"
    validate("desk",{"DESK_PORT":port})
    url="http://127.0.0.1:"+port
    if pairing.command(desk,"docker","compose","-f","compose.yaml","port","desk","8110")!="127.0.0.1:"+port:
        return "changed"
    permitted={"",url}
    if client=="flow":
        permitted.add("http://127.0.0.1:8110")  # Default in an unpaired Flow installation
    if pair.get(d,desk_key) or pair.get(m,client_key) or pair.get(m,"DESK_URL") not in permitted:
        return "changed"
    for folder,name,_ in services:
        _,live=pairing.runtime(folder,name)
        if live.get(desk_key if name=="desk" else client_key):
            return "changed"
        if name==client and live.get("DESK_URL","") not in permitted:
            return "changed"
    key=secrets.token_hex(32)
    after={desk/".env":pair.update(d,desk_key,key),
           source/".env":pair.update(pair.update(m,"DESK_URL",url),client_key,key)}
    def verify(applied):
        for folder,name,files in services:
            active,env=pairing.runtime(folder,name)
            if active!=files or env.get(desk_key if name=="desk" else client_key,"")!=(key if applied else ""):
                return False
            if applied and name==client and env.get("DESK_URL")!=url:
                return False
        return not applied or desk_probe(client)
    return pairing.commit_settings(job_id,"settings",before,after,services,verify)


def flow_probe(target):
    if target not in ("forms","desk","crm","notify","portal"):
        raise ValueError()
    script=f"import connectors; print('authorized' if connectors.probe('{target}') else 'missing')"
    return pairing.command(project("flow"),"docker","compose","-f","compose.yaml","exec","-T","flow",
                           "python","-B","-c",script,timeout=12)=="authorized"


def connect_flow(job_id,target,secret):
    """Keep the original read-only Desk pairing available until write access is requested."""
    if target=="desk" and not secret:
        return connect_incidents(job_id,"flow")
    source,peer=project("flow"),project(target)
    web="web" if target=="crm" else target
    key={"portal":"PORTAL_FLOW_KEY","notify":"NOTIFY_FLOW_KEY","forms":"FORMS_FLOW_KEY","desk":"FLOW_WRITE_KEY","crm":"CRM_KEY"}[target]
    keys=[key,"FLOW_KEY"] if target=="desk" else [key]
    services=[service(source,"flow")]
    if target!="crm":
        services.insert(0,service(peer,web))
        if not all(name in pair.read(peer/"compose.yaml") for name in keys):
            return "preflight"
    else:
        service(peer,web)
    port_field=target.upper()+"_PORT"
    port=pair.get(pair.read(peer/".env") or "",port_field) or str(PORTS[target])
    validate(target,{port_field:port})
    internal="80" if target=="crm" else str(PORTS[target])
    if pairing.command(peer,"docker","compose","-f","compose.yaml","port",web,internal)!="127.0.0.1:"+port:
        return "changed"
    address=target.upper()+"_URL"
    url="http://127.0.0.1:"+port
    if target=="portal" and (key in os.environ or address in os.environ):
        return "override"
    before={folder/".env":pair.read(folder/".env") for folder,_,_ in services}
    if not all(before.values()):
        return "preflight"
    original=before[source/".env"]
    old_url=pair.get(original,address)
    if old_url not in ("",url,"http://127.0.0.1:"+str(PORTS[target])):
        return "changed"
    for folder,name,_ in services:
        _,live=pairing.runtime(folder,name)
        if any(live.get(k,"")!=pair.get(before[folder/".env"],k) for k in keys):
            return "changed"
        if name=="flow" and live.get(address,"")!=old_url:
            return "changed"
    if target=="crm":
        import http.client
        import json
        if not re.fullmatch("bzk_[a-f0-9]{64}",secret):
            return "preflight"
        client=http.client.HTTPConnection("127.0.0.1",int(port),timeout=5)
        try:
            client.request("GET","/api/v1/events/check",headers={"Authorization":"Bearer "+secret})
            response=client.getresponse()
            if response.status!=200 or json.loads(response.read(4096))!={"service":"crm","scopes":["orders:create"]}:
                return "preflight"
        finally:
            client.close()
    after=dict(before)
    for k in keys:
        existing=pair.get(original,k)
        if k=="FLOW_KEY" and existing and re.fullmatch("[a-f0-9]{64}",existing) and existing==pair.get(before[peer/".env"],k):
            continue
        if any(pair.get(text,k) for text in before.values()):
            return "changed"
        value=secret if target=="crm" else secrets.token_hex(32)
        for path in after:
            after[path]=pair.update(after[path],k,value)
    after[source/".env"]=pair.update(after[source/".env"],address,url)

    def verify(applied):
        for folder,name,files in services:
            active,live=pairing.runtime(folder,name)
            text=(after if applied else before)[folder/".env"]
            if files!=active or any(live.get(k,"")!=pair.get(text,k) for k in keys):
                return False
            if name=="flow" and live.get(address,"")!=pair.get(text,address):
                return False
        return not applied or flow_probe(target) and (target!="desk" or desk_probe("flow"))
    return pairing.commit_settings(job_id,"settings",before,after,services,verify)
