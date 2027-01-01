"""Notify pairing on the Docker host. Only non-secret selections cross the UI boundary."""
import hashlib
import json
import re
import secrets
import subprocess

import pair
import pairing
import settings

EVENTS={"monitor":{"service.down","service.up","service.tls","service.test"},
        "desk":{"ticket.created"},"crm":{"crm.order.created.v1","crm.order.stage.v1"},"flow":set()}


def validate(req):
    pid=req["product"]
    events=req["events"]
    targets=req["targets"]
    if (pid not in EVENTS or not isinstance(events,list) or not 1<=len(events)<=4 or
        any(not re.fullmatch("[a-z0-9][a-z0-9._-]{0,62}",e) for e in events) or
        pid!="flow" and not set(events)<=EVENTS[pid] or
        not isinstance(targets,list) or not 1<=len(targets)<=12 or
        any(type(t)!=int or not 0<t<2**63 for t in targets) or
        type(req["source"])!=int or (req["source"]>0)!=(pid=="crm") or
        not re.fullmatch("[0-9a-f]{64}",req["revision"])):
        raise ValueError()


def talk(op,**data):
    folder=settings.project("notify")
    settings.service(folder,"notify")
    proc=subprocess.run(["docker","compose","-f","compose.yaml","exec","-T","notify","python","-B","hub_routes.py"],
        input=json.dumps(dict(op=op,**data)),text=True,cwd=folder,check=True,timeout=10,
        stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    return json.loads(proc.stdout)


def probe(folder,pid,files):
    args=["docker","compose"]
    for file in files:
        args+=["-f",file.name]
    script="""import httpx, os
url=os.environ['NOTIFY_URL'].rstrip('/')+'/api/v1/check'
r=httpx.get(url,headers={'Authorization':'Bearer '+os.environ['NOTIFY_KEY']},timeout=5,trust_env=False)
print('ok' if r.is_success and r.json().get('service')=='notify' else 'missing')"""
    return pairing.command(folder,*args,"exec","-T",pid,"python","-B","-c",script,timeout=10)=="ok"


def configure(job_id,req):
    validate(req)
    pid=req["product"]
    if pid=="crm":
        return talk("apply",**req)
    peer=settings.project("notify")
    config=pair.read(peer/".env") or ""
    if pid=="flow":
        check=talk("check",**req)
        if check["code"]!="verified":
            return check
        if pair.get(config,"NOTIFY_FLOW_KEY"):
            folder=settings.project("flow")
            _,live=pairing.runtime(folder,"flow")
            port=pair.get(config,"NOTIFY_PORT") or "8170"
            settings.validate("notify",{"NOTIFY_PORT":port})
            local="http://127.0.0.1:"+port
            if (live.get("NOTIFY_FLOW_KEY")!=pair.get(config,"NOTIFY_FLOW_KEY") or
                live.get("NOTIFY_URL","").rstrip("/")!=local or
                pairing.command(peer,"docker","compose","-f","compose.yaml","port","notify","8170")!=local[7:]):
                return dict(code="changed")
            if not settings.flow_probe("notify"):
                return dict(code="missing")
        else:
            code=settings.connect_flow(job_id,"notify","")
            if code!="verified":
                return dict(code=code)
        return talk("apply",**req)

    folder=settings.project(pid)
    _,_,files=settings.service(folder,pid)
    path=folder/".env"
    raw=pair.read(path)
    _,live=pairing.runtime(folder,pid)
    existing=pair.get(raw,"NOTIFY_KEY")
    if existing!=live.get("NOTIFY_KEY","") or existing and not re.fullmatch("[a-f0-9]{64}",existing):
        return dict(code="changed")
    key=existing or secrets.token_hex(32)
    req=dict(req,digest=hashlib.sha256(key.encode()).hexdigest())
    changed=pair.update(raw,"NOTIFY_KEY",key)
    desired=list(files)
    if pid=="monitor":
        port=pair.get(config,"NOTIFY_PORT") or "8170"
        settings.validate("notify",{"NOTIFY_PORT":port})
        if pairing.command(peer,"docker","compose","-f","compose.yaml","port","notify","8170")!="127.0.0.1:"+port:
            return dict(code="changed")
        url="http://127.0.0.1:"+port
        if pair.get(raw,"NOTIFY_URL") not in ("",url) or live.get("NOTIFY_URL","")!=pair.get(raw,"NOTIFY_URL"):
            return dict(code="changed")
        changed=pair.update(changed,"NOTIFY_URL",url)
    else:
        network="bazaltix-notify_default"
        url="http://notify:8170"
        overlay=folder/"compose.notify.yaml"
        if (pair.get(raw,"NOTIFY_NETWORK") not in ("",network) or pair.get(raw,"NOTIFY_URL") or
            live.get("NOTIFY_URL","") not in ("",url) or not overlay.is_file() or overlay.is_symlink() or
            pairing.command(folder,"git","status","--porcelain","--",overlay.name)):
            return dict(code="changed")
        if overlay not in files:
            desired.append(overlay)
        changed=pair.update(changed,"NOTIFY_NETWORK",network)

    if existing:
        if live.get("NOTIFY_URL")!=url or not probe(folder,pid,files):
            return dict(code="missing")
        return talk("apply",**req)
    result=talk("create",**req)
    if result["code"]!="created":
        return result

    def verify(applied):
        active,env=pairing.runtime(folder,pid)
        if not applied:
            return active==files and not env.get("NOTIFY_KEY")
        return (active==desired and env.get("NOTIFY_KEY")==key and env.get("NOTIFY_URL")==url
                and probe(folder,pid,desired))

    try:
        code=pairing.commit_settings(job_id,"settings",{path:raw},{path:changed},
            [(folder,pid,desired)],verify,rollback_services=[(folder,pid,files)])
    except pairing.ERRORS:
        if pair.read(path)==raw:
            talk("remove",**req)
        raise
    if code=="restored":
        talk("remove",**req)
    if code!="verified":
        return dict(code=code)
    return talk("apply",**req)


def inspect_routes(msg):
    mode=msg["action"]
    args={}
    if mode!="overview":
        pid=msg["product"]
        if pid not in EVENTS:
            raise ValueError()
        args.update(product=pid)
    if mode=="review":
        args.update(before=msg["before"],failed=msg["failed"])
    elif mode=="change":
        change=msg["change"]
        action=change["action"]
        if (action not in ("rule","source","retry") or
            not re.fullmatch("[0-9a-f]{64}",change["revision"]) or
            type(change["id"])!=int or type(change["enabled"])!=bool):
            raise ValueError()
        if action=="rule":
            event=change["event"]
            if type(change["target"])!=int or (pid!="flow" and event!="*" and event not in EVENTS[pid]):
                return {"error":"Выберите событие этого приложения."}
        args.update({k:change[k] for k in ("action","revision","id","enabled","target","event")})
    keys={}
    for product in ("desk","monitor","flow"):
        try:
            path=settings.project(product)/".env"
            key=pair.get(pair.read(path) or "","NOTIFY_FLOW_KEY" if product=="flow" else "NOTIFY_KEY")
            if re.fullmatch("[a-f0-9]{64}",key):
                keys[product]=hashlib.sha256(key.encode()).hexdigest()
        except pairing.ERRORS:
            continue
    result=talk(mode,keys=keys,**args)
    if mode=="change" and result.get("code")!="ok":
        return {"error":{"duplicate":"Такое правило уже есть.","unavailable":"Повтор недоступен. Проверьте статус доставки, источник и правило для исходного получателя."}.get(result.get("code"),"Настройки изменились. Обновите список.")}
    return result
