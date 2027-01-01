"""Owner-initiated pairing of running local Compose services. No keys cross the agent API."""
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

import agent
import pair

ERRORS=(ValueError, OSError, subprocess.SubprocessError, KeyError, TypeError, AttributeError, IndexError)


def command(folder,*args,timeout=6,env=None):
    return subprocess.run(args,cwd=folder,check=True,timeout=timeout,env=env,
                          stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL,text=True).stdout.strip()


def runtime(folder,service):
    ids=command(folder,"docker","ps","--filter","label=com.docker.compose.project.working_dir="+str(folder),
                "--filter","label=com.docker.compose.service="+service,"--format","{{.ID}}")
    if not re.fullmatch("[a-f0-9]{12,64}",ids):
        raise ValueError()
    status=".State.Status" if service=="web" else ".State.Health.Status"
    info=json.loads(command(folder,"docker","inspect","--format",
                            "[{{json .Config.Labels}},{{json .Config.Env}},{{json "+status+"}}]",ids))
    labels,values,health=info
    prefix="com.docker.compose.project."
    files=[Path(p) for p in labels[prefix+"config_files"].split(",")]
    if (health!=("running" if service=="web" else "healthy") or labels[prefix+"working_dir"]!=str(folder)
            or labels["com.docker.compose.service"]!=service
            or labels["com.docker.compose.project"]!=folder.name.lower()
            or files[0]!=folder/"compose.yaml"
            or any(p.parent!=folder or not re.fullmatch(r"compose(?:\.[a-z]+)?\.yaml",p.name)
                   or p.is_symlink() or not p.is_file() for p in files)):
        raise ValueError()
    return files,dict(v.split("=",1) for v in values if "=" in v)


def inspect_project(pid,hub,live):
    folder=agent.ROOT.parent/("Bazaltix-"+agent.NAMES[pid])
    var="SSO_"+pid.upper()+"_KEY"
    key=pair.get(hub,var)
    if not folder.exists() and not folder.is_symlink():
        return "missing" if not key else "conflict"
    if folder.is_symlink() or not (folder/".git").is_dir():
        return "blocked"
    text=pair.read(folder/".env") or ""
    if (pid!="crm" and not text) or not (folder/"compose.yaml").is_file():
        return "missing"
    if command(folder,"git","remote","get-url","origin").removesuffix(".git")!=(
            "https://github.com/pvtarget-glitch/"+folder.name):
        return "blocked"
    compose=pair.read(folder/"compose.yaml")
    if not all(s in compose for s in ("BAZALTIX_HUB_KEY","BAZALTIX_HUB_ORIGIN")):
        return "upgrade"
    origin=pair.get(hub,"HUB_ORIGIN","http://127.0.0.1:"+pair.get(hub,"HUB_PORT","8140")).rstrip("/")
    other=pair.get(text,"BAZALTIX_HUB_KEY")
    issuer=pair.get(text,"BAZALTIX_HUB_ORIGIN")
    if (key or other or issuer) and not (re.fullmatch("[a-f0-9]{64}",key) and key==other and issuer==origin):
        return "conflict"
    try:
        files,actual=runtime(folder,"api" if pid=="crm" else pid)
    except ERRORS:
        return "offline"
    if (live.get(var,"")!=key or actual.get("BAZALTIX_HUB_KEY","")!=key or
            actual.get("BAZALTIX_HUB_ORIGIN","")!=issuer):
        return "conflict"
    return "on" if key else "off"


def inventory():
    hub=pair.read(agent.ROOT/".env")
    if not hub:
        raise ValueError()
    _,live=runtime(agent.ROOT,"hub")
    states={}
    for pid in agent.NAMES:
        try:
            states[pid]=inspect_project(pid,hub,live)
        except ERRORS:
            states[pid]="blocked"
    return states


def restart(folder,service,files):
    args=["docker","compose"]
    for file in files:
        args.extend(["-f",file.name])
    env={k:v for k,v in os.environ.items() if not k.startswith(("SSO_","BAZALTIX_HUB_","COMPOSE_"))}
    if service=="forms" and (folder/".forms-network").is_file():
        env["CRM_NETWORK"]=pair.read(folder/".forms-network").strip()
    command(folder,*args,"up","-d","--no-deps","--no-build","--force-recreate","--wait",
            "--wait-timeout","120",service,timeout=150,env=env)


def transact(ids,enable,job_id):
    root=agent.ROOT
    previous="off" if enable else "on"
    old=inventory()
    if any(old[p]!=previous for p in ids):
        return "changed"
    before,after,projects=pair.plan("enable" if enable else "disable",ids)
    services=[]
    for pid,folder in projects+[("hub",root)]:
        service="api" if pid=="crm" else pid
        files,_=runtime(folder,service)
        if command(folder,"git","status","--porcelain","--",*[f.name for f in files]):
            return "changed"
        services.append((folder,service,files))
    def verify(applied):
        states=inventory()
        expected=("on" if enable else "off") if applied else previous
        return all(states[p]==expected for p in ids)
    return commit_settings(job_id,"pairing",before,after,services,verify)


def commit_settings(job_id,category,before,after,services,verify,rollback_services=None):
    backup=agent.ROOT/".agent"/category
    backup.mkdir(mode=0o700,parents=True,exist_ok=True)
    if backup.is_symlink() or backup.stat().st_uid!=os.getuid():
        raise ValueError()
    backup.chmod(0o700)
    directory=Path(tempfile.mkdtemp(prefix=str(job_id)+"-",dir=backup))
    for path,text in before.items():
        name=path.parent.name
        pair.write(directory/(name+".absent" if text is None else name+".env"),text or "")
    written=[]
    touched=[]
    try:
        for path,text in after.items():
            if pair.read(path)!=before[path]:
                raise ValueError()
            pair.write(path,text)
            written.append(path)
        for service in services:
            touched.append(service)
            restart(*service)
        if not verify(True):
            raise ValueError()
        return "verified"
    except ERRORS:
        failed=False
        for path in reversed(written):
            try:
                if pair.read(path)!=after[path]:
                    raise ValueError()
                pair.write(path,before[path])
            except ERRORS:
                failed=True
        for service in (rollback_services or touched)[:len(touched)]:
            try:
                restart(*service)
            except ERRORS:
                failed=True
        try:
            if not verify(False):
                failed=True
        except ERRORS:
            failed=True
        return "manual" if failed else "restored"
