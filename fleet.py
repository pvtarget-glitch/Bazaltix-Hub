"""Owner operations on existing, unambiguous sibling Compose containers."""
import hashlib
import json
import os
import re
import subprocess
import sys
import time

import agent
import pairing
import settings

ORDER={p:(p,) for p in agent.NAMES}
ORDER.update(crm=("db","redis","api","web"),docs=("converter","docs"))
CONTROL=("start","stop","restart")
FMT='{{.Id}}|{{index .Config.Labels "com.docker.compose.project"}}|{{index .Config.Labels "com.docker.compose.project.working_dir"}}|{{index .Config.Labels "com.docker.compose.service"}}|{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}'


def docker(*args):
    return pairing.command(agent.ROOT,"docker",*args,timeout=60 if args[0] in CONTROL else 10)


def inventory():
    ids=docker("ps","-aq","--no-trunc","--filter","label=com.docker.compose.project").splitlines()
    result={pid:{} for pid in ORDER}
    if not ids:
        return result
    if not all(re.fullmatch("[0-9a-f]{64}",c) for c in ids):
        raise ValueError()
    for line in docker("inspect","--type","container","--format",FMT,*ids).splitlines():
        parts=line.split("|")
        if len(parts)!=6:
            continue
        cid,project,path,service,state,health=parts
        pid=project.removeprefix("bazaltix-")
        if (pid not in ORDER or project!="bazaltix-"+pid or service not in ORDER[pid]
                or path!=str(agent.ROOT.parent/("Bazaltix-"+agent.NAMES[pid])) or cid not in ids):
            continue
        rows=result[pid]
        if service in rows:
            rows[service]=dict(state="duplicate",health="unknown",cid="")
        else:
            rows[service]=dict(state=state,health=health,cid=cid)
    return result


def ready(row):
    return row["state"]=="running" and row["health"] in ("healthy","none")


def describe(pid,rows):
    required=set(ORDER[pid])-{"converter"}
    valid=required<=rows.keys() and all(r["state"] in ("running","created","exited") for r in rows.values())
    revision=hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()
    return dict(valid=valid,ready=valid and all(map(ready,rows.values())),revision=revision,
                services=[dict(name=s,state=rows[s]["state"],health=rows[s]["health"]) for s in ORDER[pid] if s in rows])


def validate(body):
    if not isinstance(body,dict) or set(body)!={"mode","items","service"}:
        raise ValueError()
    mode,items,service=body["mode"],body["items"],body["service"]
    if (mode not in (*CONTROL,"check","update") or not isinstance(items,dict) or not 1<=len(items)<=len(ORDER)
            or not isinstance(service,str) or any(p not in ORDER for p in items)):
        raise ValueError()
    if mode in CONTROL and len(items)!=1 or service and (mode!="restart" or service not in ORDER[next(iter(items))]):
        raise ValueError()
    pattern={"check":"","update":"[a-f0-9]{40}:[a-f0-9]{40}"}.get(mode,"[a-f0-9]{64}")
    for pid,value in items.items():
        if not isinstance(value,str) or not re.fullmatch(pattern,value):
            raise ValueError()
        if mode=="update":
            report=json.loads((agent.ROOT/"reports"/(pid+".json")).read_text())
            if not report.get("compatible") or report.get("approval")!=value or report.get("head")==report.get("tip"):
                raise ValueError()


def wait_for(cid,stopped=False):
    end=time.monotonic()+120
    while True:
        status=docker("inspect","--type","container","--format","{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}",cid)
        if stopped and status.startswith("exited|") or not stopped and status in ("running|healthy","running|none"):
            return
        if time.monotonic()>=end or not stopped and status.startswith(("dead|","exited|")):
            raise TimeoutError()
        time.sleep(2)


def control(pid,mode,revision,service):
    with agent.operation_lock():
        settings.project(pid)
        rows=inventory()[pid]
        view=describe(pid,rows)
        if not view["valid"] or view["revision"]!=revision:
            return "changed"
        names=[service] if service else [s for s in ORDER[pid] if s in rows]
        if mode=="stop":
            names.reverse()
        if mode=="restart" and any(rows[s]["state"]!="running" for s in names):
            return "changed"
        for name in names:
            row=rows[name]
            if mode=="stop" and row["state"]!="running":
                continue
            if mode!="start" or row["state"]!="running":
                docker(mode,row["cid"])
            wait_for(row["cid"],mode=="stop")
    return "done"


def product(pid,mode,approval,jid):
    settings.project(pid)
    env=dict(os.environ,BZ_AGENT_PIPE="1",GIT_TERMINAL_PROMPT="0")
    if mode=="update":
        agent.storage().require_space()
        if not describe(pid,inventory()[pid])["ready"]:
            return "offline"
        env.update(BZ_APPROVAL=approval,BZ_TRIAL_JOB=str(jid))
    process=subprocess.run([sys.executable,str(agent.ROOT/"agent.py"),mode,pid],cwd=agent.ROOT,
        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env)
    if process.returncode:
        return "failed"
    if mode=="update":
        end=time.monotonic()+150
        while not describe(pid,inventory()[pid])["ready"]:
            if time.monotonic()>=end:
                return "health"
            time.sleep(2)
    return "done"


def run(body,jid,publish):
    mode=body["mode"]
    steps=[dict(product=p,state="waiting") for p in body["items"]]
    success=True
    for step in steps:
        if not success and mode!="check":
            step["state"]="skipped"
            continue
        pid=step["product"]
        step["state"]="running"
        publish(steps)
        try:
            value=body["items"][pid]
            code=control(pid,mode,value,body["service"]) if mode in CONTROL else product(pid,mode,value,jid)
        except TimeoutError:
            code="health"
        except pairing.ERRORS:
            code="failed"
        step.update(state="done" if code=="done" else "error",code=code)
        success=success and code=="done"
    publish(steps)
    return success
