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

PORTS=dict(crm=8080,forms=8090,docs=8100,desk=8110,portal=8120,analytics=8130,monitor=8150)
EXTRA={
    "crm":{"ALLOW_REGISTRATION":"first","TZ":"Europe/Moscow"},
    "docs":{"CRM_DOCS_TEMPLATES":"1,2,3,4","TZ":"Europe/Moscow"},
    "desk":{"RESPONSE_HOURS":"4","WIDGET_ORIGIN":""},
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
        if key=="TZ":
            if not re.fullmatch(r"[a-zA-Z0-9_+-]+(?:/[a-zA-Z0-9_+-]+)*",v):
                raise ValueError()
            try:
                ZoneInfo(v)
            except ZoneInfoNotFoundError:
                raise ValueError() from None
        elif key=="ALLOW_REGISTRATION":
            if v not in ("first","true","false"):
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
                    if field==port and pid!="monitor":
                        continue
                    if env.get(field,"")!=expected[field] and not (
                        field==port and pid=="monitor" and field not in env and expected[field]=="8150"):
                        return False
        if move and pid!="monitor":
            internal="80" if pid=="crm" else str(PORTS[pid])
            published=pairing.command(folder,"docker","compose","-f","compose.yaml","port",
                                      "web" if pid=="crm" else pid,internal)
            if published!="127.0.0.1:"+expected[port]:
                return False
        return True

    if not verify(False):
        return "changed"
    return pairing.commit_settings(job_id,"settings",before,after,services,verify)
