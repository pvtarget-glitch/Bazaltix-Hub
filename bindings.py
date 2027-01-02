"""Owner-approved changes to local integration keys. Never serialize the raw plan."""
import hmac
import json
import os
import re
import secrets
from uuid import UUID

import agent
import compatibility
import pair
import pairing
import settings

KEYS = {"crm:docs":"CRM_DOCS_KEY", "flow:forms":"FORMS_FLOW_KEY",
        "flow:notify":"NOTIFY_FLOW_KEY", "flow:portal":"PORTAL_FLOW_KEY",
        "flow:crm":"CRM_KEY"}
MIN = dict(flow="0.8.1", crm="1.1.0-beta.13", docs="0.7.0", forms="0.7.0", notify="0.5.1", portal="0.6.1")
NETWORK = "bazaltix-crm_default"


def run(service, *args):
    folder, name, files = service
    flags = [part for f in files for part in ("-f", f.name)]
    return pairing.command(folder,"docker","compose",*flags,"exec","-T",name,*args, timeout=10)


def current(service, pid, raw):
    if pid=="crm":
        return run(service,"node","-e","fetch('http://127.0.0.1:3000/api/health').then(r=>r.json()).then(x=>console.log(x.version))")
    port=str(settings.PORTS[pid])
    if pid in ("flow","monitor"):
        port=pair.get(raw,pid.upper()+"_PORT") or port
    if not port.isdecimal() or not 1024<=int(port)<=65535:
        raise ValueError()
    return run(service,"python","-B","-c","import json,urllib.request; print(json.load(urllib.request.urlopen('http://127.0.0.1:"+port+"/api/health',timeout=3))['version'])")


def organizations(folder):
    result=pairing.command(folder,"docker","compose","-f","compose.yaml","exec","-T","db",
        "psql","-XAt","-U","crm","-d","crm","-c",
        "SELECT json_build_object('id',id,'name',left(name,80)) FROM organizations ORDER BY id LIMIT 101")
    rows=[json.loads(line) for line in result.splitlines()]
    if len(rows)>100 or any(not isinstance(row["name"],str) or str(UUID(row["id"]))!=row["id"] for row in rows):
        raise ValueError()
    return [dict(id=row["id"],name=row["name"][:80]) for row in rows]


def impact(target):
    folder=agent.ROOT.parent/"Bazaltix-Flow"
    if not folder.exists() and not folder.is_symlink():
        return None
    try:
        if not (folder/".env").exists() and not pairing.command(agent.ROOT,"docker","ps","-aq",
                "--filter","label=com.docker.compose.project.working_dir="+str(folder)):
            return None
        service=settings.service(settings.project("flow"),"flow")
        report=json.loads(run(service,"python","-B","-m","impact",target))
        counts={k:report[k] for k in ("active","total","pending")}
        if (any(type(n) is not int or n<0 for n in counts.values()) or counts["active"]>counts["total"]
                or not isinstance(report["rules"],list) or len(report["rules"])!=min(20,counts["total"])):
            raise ValueError()
        return dict(**counts,rules=[dict(id=int(r["id"]),name=str(r["name"])[:72],enabled=bool(r["enabled"]))
                                   for r in report["rules"]])
    except pairing.ERRORS:
        return {"unknown":True}


def inspect(route):
    key=KEYS[route]
    src,dst=route.split(":")
    docs=src=="crm"
    a,b=settings.project(src),settings.project(dst)
    before={f/".env":pair.read(f/".env") for f in (a,b)}
    left,right=[v or "" for v in before.values()]
    if (src!="crm" and not left) or (dst!="crm" and not right):
        raise ValueError()
    services=[settings.service(b,"api" if dst=="crm" else dst),settings.service(a,"api" if docs else src)]
    if docs:
        services.append(settings.service(a,"web"))
    versions={}
    errors=[]
    for pid,svc,raw in ((src,services[1],left),(dst,services[0],right)):
        version=current(svc,pid,raw)
        versions[pid]=version
        if compatibility.version(version)<compatibility.version(MIN[pid]):
            errors.append(agent.NAMES[pid]+" · требуется "+MIN[pid]+" или новее")
    secret=pair.get(left,key)
    shared=dst!="crm"
    if shared and (pair.get(right,key)!=secret or secret and not re.fullmatch("[0-9a-f]{64}",secret)):
        errors.append("Ключи приложений не совпадают. Автоматическая замена остановлена.")
    if not shared and secret and not re.fullmatch("bzk_[a-f0-9]{64}",secret):
        errors.append("Неизвестный формат ключа CRM.")
    view=dict(versions=versions,enabled=bool(secret),errors=errors,organizations=[],org="",impact=None)
    if docs:
        network=pair.get(right,"CRM_NETWORK")
        extra=b/"compose.crm.yaml"
        if (network not in ("",NETWORK) or bool(network)!=(extra in services[0][2])
                or pair.get(right,"CRM_URL") or pair.get(left,"CRM_DOCS_URL") not in ("","http://docs:8100")
                or not extra.is_file() or extra.is_symlink()
                or pairing.command(b,"git","status","--porcelain","--",extra.name)):
            errors.append("Нужна стандартная сеть Docker Compose для CRM и Docs.")
        pairing.command(a,"docker","network","inspect",NETWORK,"--format","{{.Id}}")
        view["organizations"]=organizations(a)
        view["org"]=pair.get(left,"CRM_DOCS_ORG")
        if not secret and not view["organizations"]:
            errors.append("Завершите регистрацию компании в CRM.")
        if view["org"] and not re.fullmatch("[a-f0-9-]{36}",view["org"]):
            raise ValueError()
        if bool(secret)!=bool(view["org"]):
            errors.append("Проверьте прежнюю привязку организации CRM.")
        fields=([key],[key,"CRM_DOCS_ORG","FLOW_DOCS_TEMPLATE"])
        if any(k in os.environ for k in ("CRM_NETWORK","CRM_DOCS_URL","CRM_URL")):
            errors.append("Сеть переопределена в окружении агента.")
    else:
        address=dst.upper()+"_URL"
        port=pair.get(right,dst.upper()+"_PORT") or str(settings.PORTS[dst])
        settings.validate(dst,{dst.upper()+"_PORT":port})
        url="http://127.0.0.1:"+port
        published=pairing.command(b,"docker","compose","-f","compose.yaml","port",
            "web" if dst=="crm" else dst,"80" if dst=="crm" else str(settings.PORTS[dst]))
        if published!=url[7:] or pair.get(left,address) not in ("",url,"http://127.0.0.1:"+str(settings.PORTS[dst])):
            errors.append("Проверьте локальный адрес и опубликованный порт.")
        fields=([key] if shared else [],[key,address])
    for svc,names,raw in zip(services,fields,(right,left)):
        _,env=pairing.runtime(*svc[:2])
        if any(k in os.environ or env.get(k,"")!=pair.get(raw,k) for k in names):
            errors.append("Настройки контейнера отличаются от локальных параметров.")
    if secret:
        view["impact"]=impact(dst)
    material=repr((route,before,services,view)).encode()
    view["revision"]=hmac.digest(settings.SIGNING,material,"sha256").hex()
    return view,before,services,fields


def docs_probe(service):
    script="""const e=process.env;
    fetch('http://docs:8100/api/v1/crm/'+e.CRM_DOCS_ORG+'/00000000-0000-0000-0000-000000000000',
      {headers:{Authorization:'Bearer '+e.CRM_DOCS_KEY},redirect:'error',signal:AbortSignal.timeout(4500)})
      .then(async r=>{if(r.ok && Array.isArray((await r.json()).templates))console.log('ok')})"""
    return run(service,"node","-e",script)=="ok"


def apply(job_id, msg):
    route,action=msg["route"],msg["change"]
    view,before,services,fields=inspect(route)
    if view["errors"] or msg["revision"]!=view["revision"]:
        return "changed"
    enabled=action!="disable"
    if action not in ("enable","rotate","disable") or view["enabled"]!=(action!="enable"):
        return "changed"
    info=view["impact"] or {}
    if not enabled and any(info.get(k) for k in ("active","pending","unknown")):
        return "dependent"
    src,dst=route.split(":")
    docs=src=="crm"
    if dst=="crm" and enabled:
        return "preflight"
    key=KEYS[route]
    secret=secrets.token_hex(32) if enabled else ""
    left,right=list(before)
    after={left:pair.update(before[left] or "",key,secret)}
    if dst!="crm":
        after[right]=pair.update(before[right],key,secret)
    rollback=list(services)
    if docs:
        org=msg["org"] if action=="enable" else view["org"]
        if enabled and org not in [r["id"] for r in view["organizations"]]:
            return "changed"
        after[left]=pair.update(after[left],"CRM_DOCS_ORG",org if enabled else "")
        if action in ("enable","disable"):
            after[left]=pair.update(after[left],"FLOW_DOCS_TEMPLATE","")
        if enabled and not pair.get(before[right],"CRM_NETWORK"):
            after[right]=pair.update(after[right],"CRM_NETWORK",NETWORK)
            folder,name,files=services[0]
            services[0]=(folder,name,[files[0],folder/"compose.crm.yaml",*files[1:]])
    else:
        port=pair.get(before[right] or "",dst.upper()+"_PORT") or str(settings.PORTS[dst])
        after[left]=pair.update(after[left],dst.upper()+"_URL","http://127.0.0.1:"+port if enabled else "")
        if dst=="crm":
            services=services[1:]
            rollback=rollback[1:]
            fields=fields[1:]

    def verify(applied):
        for (folder,name,files),names in zip(services if applied else rollback,fields):
            active,env=pairing.runtime(folder,name)
            raw=(after if applied else before)[folder/".env"] or ""
            if files!=active or any(env.get(k,"")!=pair.get(raw,k) for k in names):
                return False
        return not applied or not enabled or (docs_probe(services[1]) if docs else settings.flow_probe(dst))
    return pairing.commit_settings(job_id,"settings",before,after,services,verify,rollback)
