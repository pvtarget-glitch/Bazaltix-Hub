"""A single queued, owner-approved installation plan. Only public IDs enter the journal."""
import os
import subprocess
import sys
import time

import agent
import pairing

# Connections that need a separate partner credential stay in the integration editor.
NETWORKS=agent.CONNECTIONS-{"portal:crm","desk:crm","forms:analytics"}


def validate(plan):
    if not isinstance(plan,dict) or set(plan)!={"install","links","sso"}:
        raise ValueError()
    for key,items in plan.items():
        allowed=NETWORKS if key=="links" else agent.NAMES
        if (not isinstance(items,list) or len(items)>len(allowed)
                or any(not isinstance(i,str) or i not in allowed for i in items)
                or len(items)!=len(set(items))):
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
    return [dict(step,state="waiting") for step in result]


def preflight(plan,install_state):
    validate(plan)
    selected=set(plan["install"])
    needed=selected|set(plan["sso"])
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


def run(plan,job_id,publish):
    rows=steps(plan)
    for row in rows:
        row["state"]="running"
        publish(rows)
        try:
            code=apply(row,job_id)
        except TimeoutError:
            code="health"
        except pairing.ERRORS:
            code="failed"
        row.update(state="done" if code=="verified" else "error",code=code)
        if code!="verified":
            for remaining in rows:
                if remaining["state"]=="waiting":
                    remaining["state"]="skipped"
            publish(rows)
            return False
    publish(rows)
    return True
