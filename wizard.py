"""A single queued, owner-approved installation plan. Only public IDs enter the journal."""
import os
import subprocess
import sys
import time

import agent
import pairing
import bindings
import compatibility
import settings
import pair

SHARED={"flow:portal","flow:notify","flow:forms"}
INCIDENTS={"flow:desk","monitor:desk"}
FOLLOW={"crm:docs","flow:crm","portal:crm","desk:crm","forms:analytics",
        "flow:notify","monitor:notify","desk:notify","crm:notify"}

# Connections that need a separate partner credential stay in the integration editor.
NETWORKS=agent.CONNECTIONS-{"portal:crm","desk:crm","forms:analytics"}


def validate(plan):
    if not isinstance(plan,dict) or not {"install","links","sso"}<=set(plan)<={"install","links","sso","verify","follow","desktop"}:
        raise ValueError()
    for key,items in plan.items():
        allowed={"links":NETWORKS|SHARED|INCIDENTS,"follow":FOLLOW,"desktop":{"enable","disable"}}.get(key,agent.NAMES)
        if (not isinstance(items,list) or len(items)>len(allowed)
                or any(not isinstance(i,str) or i not in allowed for i in items)
                or len(items)!=len(set(items))):
            raise ValueError()
    if len(plan.get("desktop",[]))>1 or any(not set(route.split(":"))<=set(plan.get("verify",[])) for route in plan.get("follow",[])):
        raise ValueError()
    if not any(plan.values()):
        raise ValueError()


def steps(plan):
    validate(plan)
    result=[dict(action="install",product=p) for p in plan["install"]]
    for link in plan["links"]:
        pid,target=link.split(":")
        result.append(dict(action="connect",product=pid,target=target))
    if plan["sso"]:
        result.append(dict(action="pair",product=plan["sso"][0],subject=",".join(plan["sso"])))
    if plan.get("desktop"):
        result.append(dict(action="desktop",product="hub",subject=plan["desktop"][0]))
    result.extend(dict(action="health",product=p) for p in plan.get("verify",[]))
    return [dict(step,state="waiting") for step in result]


def preflight(plan,install_state):
    validate(plan)
    selected=set(plan["install"])
    needed=selected|set(plan["sso"])|set(plan.get("verify",[]))
    for link in plan["links"]:
        needed.update(link.split(":"))
    for pid in needed:
        if install_state(pid)!=("absent" if pid in selected else "local"):
            raise ValueError()
    if selected or plan["links"]:
        agent.storage().require_space()


def wait_healthy(pid):
    folder=agent.ROOT.parent/("Bazaltix-"+agent.NAMES[pid])
    deadline=time.monotonic()+150
    while True:
        try:
            pairing.runtime(folder,"api" if pid=="crm" else pid)
            return
        except pairing.ERRORS:
            if time.monotonic()>=deadline:
                raise TimeoutError()
            time.sleep(2)


def apply(step,job_id):
    pid=step["product"]
    if step["action"]=="health":
        folder=settings.project(pid)
        service=settings.service(folder,"api" if pid=="crm" else pid)
        if pid=="crm":
            pairing.runtime(folder,"web")
        version=bindings.current(service,pid,pair.read(folder/".env") or "")
        compatibility.version(version)
        step["version"]=version
        return "verified"
    if step["action"]=="connect":
        route=pid+":"+step["target"]
        if route in SHARED:
            with agent.operation_lock():
                view=bindings.inspect(route)[0]
                if view["errors"]:
                    return "preflight"
                if view["enabled"]:
                    return "verified" if settings.flow_probe(step["target"]) else "changed"
                return bindings.apply(job_id,dict(route=route,change="enable",revision=view["revision"],org=""))
        if route in INCIDENTS:
            with agent.operation_lock():
                if settings.desk_probe(pid):
                    return "verified"
                return settings.connect_incidents(job_id,pid)
    if step["action"]=="pair":
        with agent.operation_lock():
            return pairing.transact(step["subject"].split(","),True,job_id)
    args=[sys.executable,str(agent.ROOT/"agent.py"),step["action"],pid]
    if step["action"]=="connect":
        args.append(step["target"])
    subprocess.run(args,cwd=agent.ROOT,check=True,env=dict(os.environ,GIT_TERMINAL_PROMPT="0",BZ_AGENT_PIPE="1"),
                   stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    wait_healthy(pid)
    return "verified"


def run(plan,job_id,publish,store=None):
    rows=steps(plan)
    failed=False
    for row in rows:
        row["state"]="running"
        publish(rows)
        try:
            if row["action"]=="desktop":
                enabled=row["subject"]=="enable"
                code="verified" if store.desktop(enabled)==enabled else "failed"
            else:
                code=apply(row,job_id)
        except TimeoutError:
            code="health"
        except pairing.ERRORS:
            code="failed"
        row.update(state="done" if code=="verified" else "error",code=code)
        if code!="verified" and row["action"]=="health":
            failed=True
            continue
        if code!="verified":
            for remaining in rows:
                if remaining["state"]=="waiting":
                    remaining["state"]="skipped"
            publish(rows)
            return False
    publish(rows)
    return not failed
