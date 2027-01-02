"""Two-stage recovery of trusted local backups, always to separate destinations."""
import re
import sqlite3
import time

import agent
import pairing
import vault


def prepare(items, confirmation, jobs):
    if type(confirmation) is not int or confirmation<0 or not isinstance(items,dict):
        raise ValueError()
    if confirmation:
        last=jobs[0] if jobs else {}
        if (items or last.get("action")!="recovery" or last["subject"]!="verify"
                or last["state"]!="done" or last["id"]!=confirmation
                or not 0<=time.time()-last["finished"]<=1800):
            raise ValueError()
        items={s["product"]:[s["name"],s["revision"]] for s in last["result"]["steps"]}
    if not 1<=len(items)<=len(agent.NAMES):
        raise ValueError()
    rows=[]
    for pid,pair in items.items():
        if (pid not in agent.NAMES or not isinstance(pair,list) or len(pair)!=2
                or not vault.matches(pid,pair[0]) or not isinstance(pair[1],str)
                or not re.fullmatch("[0-9a-f]{64}",pair[1])):
            raise ValueError()
        rows.append(dict(product=pid,name=pair[0],revision=pair[1],state="waiting"))
    return rows


def run(rows,mode,publish):
    store=agent.storage()
    success=False
    current=None
    problem="busy"
    try:
        with agent.operation_lock():
            problem="changed"
            total=0
            for current in rows:
                path=store.path(current["product"],current["name"])
                revision,size=vault.inspect(path)
                if revision!=current["revision"]:
                    raise ValueError()
                current["size"]=size
                total+=size
            problem="space"
            store.require_space(total)
            for current in rows:
                current["state"]="running"
                publish(rows)
                problem="changed"
                pid=current["product"]
                if vault.inspect(store.path(pid,current["name"]))[0]!=current["revision"]:
                    raise ValueError()
                problem=mode
                result=agent.archive(pid,mode,current["name"],expected=current["revision"])
                current.update(result,state="done")
                publish(rows)
            success=True
    except (*pairing.ERRORS,sqlite3.Error,RecursionError):
        failed=rows[0] if problem in ("busy","space") else current
        failed.update(state="error",problem=problem)
        for row in rows:
            if row["state"]=="waiting":
                row["state"]="skipped"
    publish(rows)
    return success
