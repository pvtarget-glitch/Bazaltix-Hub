"""Optional local supervisor. Run on the Docker host with the current user's rights."""
import fcntl
import json
import os
import re
import shutil
import secrets
import socketserver
import ssl
import tempfile
import subprocess as sp
import sys
import threading
import time
from pathlib import Path

import agent

ROOT=Path(__file__).resolve().parent
RUNTIME=ROOT/".agent"/"run"
SERVICES={k:{k} for k in agent.NAMES}
SERVICES.update(crm={"api","web","db","redis","init"},docs={"docs","converter"})
LOCK=threading.Lock()
JOBS=[]
ACTIONS=("install","check","backup","update","connect")


def docker(*args):
    return sp.run(["docker",*args],check=True,text=True,errors="replace",
                  stdout=sp.PIPE,stderr=sp.STDOUT,timeout=12).stdout


def containers():
    fmt='{{.ID}}|{{.Label "com.docker.compose.project"}}|{{.Label "com.docker.compose.service"}}|{{.State}}|{{.Size}}'
    rows={}
    for line in docker("ps","-a","--size","--filter","label=com.docker.compose.project","--format",fmt).splitlines():
        fields=line.split("|")
        if len(fields)!=5:
            continue
        cid,project,service,state,size=fields
        pid=project.removeprefix("bazaltix-")
        if (project!="bazaltix-"+pid or service not in SERVICES.get(pid,()) or
                not re.fullmatch("[a-f0-9]{12,64}",cid)):
            continue
        rows[cid]=dict(id=pid,service=service,state=state,size=size.split(" (")[0],cpu="—",ram="—")
    return rows


def metrics():
    rows=containers()
    running=[cid for cid,item in rows.items() if item["state"]=="running"]
    if running:
        fmt="{{.ID}}|{{.CPUPerc}}|{{.MemUsage}}"
        for line in docker("stats","--no-stream","--format",fmt,*running).splitlines():
            values=line.split("|")
            if len(values)==3 and values[0] in rows:
                rows[values[0]].update(cpu=values[1],ram=values[2].split(" /")[0])
    usage=shutil.disk_usage(ROOT)
    return dict(items=list(rows.values()),total=usage.total,free=usage.free,at=int(time.time()))


def logs(pid,service):
    if service not in SERVICES.get(pid,()):
        raise ValueError()
    matches=[cid for cid,r in containers().items() if r["id"]==pid and r["service"]==service]
    if len(matches)!=1:
        return {"error":"Нужен один контейнер выбранного сервиса"}
    raw=docker("logs","--timestamps","--tail","100",matches[0])
    result=[]
    for line in raw.splitlines()[-100:]:
        if re.search(r"(?i)bearer|password|token|secret|authorization|cookie|api[-_ ]?key|парол|ключ|bzk_|://[^/ ]+@",line):
            line="[Строка скрыта]"
        line=re.sub(r"\b[0-9a-fA-F]{48,}\b","[скрыто]",line)
        result.append(line[:1000])
    return {"lines":"\n".join(result)[-32000:]}


def install_state(pid):
    path=ROOT.parent/("Bazaltix-"+agent.NAMES[pid])
    if path.is_symlink():
        return "blocked"
    if not path.exists():
        return "absent"
    return "local" if (path/".git").is_dir() else "blocked"


def execute(job,secret):
    pid=job["product"]
    args=[sys.executable,str(ROOT/"agent.py"),job["action"],pid]
    if job["target"]:
        args.append(job["target"])
    state="error"
    try:
        # Output (including setup passwords) stays in the operator's terminal.
        env=dict(os.environ,GIT_TERMINAL_PROMPT="0",BZ_AGENT_PIPE="1")
        proc=sp.run(args,cwd=ROOT,input=secret+"\n",text=True,env=env)
        if proc.returncode==0:
            state="done"
    except OSError:
        pass
    finally:
        with LOCK:
            job.update(state=state,finished=int(time.time()))


def dispatch(msg):
    if not isinstance(msg,dict):
        raise ValueError()
    if msg=={"op":"status"}:
        with LOCK:
            return dict(version="0.2.0",jobs=[j.copy() for j in JOBS],
                        projects={p:install_state(p) for p in agent.NAMES})
    if msg=={"op":"metrics"}:
        return metrics()
    if not all(isinstance(v,str) for v in msg.values()):
        raise ValueError()
    pid=msg.get("product")
    if pid not in agent.NAMES:
        raise ValueError()
    if msg.get("op")=="logs" and set(msg)=={"op","product","service"}:
        return logs(pid,msg["service"])
    if msg.get("op")!="start" or set(msg)!={"op","action","product","target","secret"}:
        raise ValueError()
    action,target,secret=msg["action"],msg["target"],msg["secret"]
    if action not in ACTIONS or (action=="connect" and pid+":"+target not in agent.CONNECTIONS):
        raise ValueError()
    if action!="connect" and target:
        raise ValueError()
    if (target=="analytics" and not re.fullmatch("[a-f0-9]{64}",secret)) or (target!="analytics" and secret):
        raise ValueError()
    if install_state(pid)!=("absent" if action=="install" else "local"):
        return {"error":"Проверьте папку проекта рядом с Hub"}
    with LOCK:
        if JOBS and JOBS[0]["state"]=="running":
            return {"error":"Дождитесь окончания предыдущей операции"}
        job=dict(product=pid,action=action,target=target,started=int(time.time()),state="running")
        JOBS.insert(0,job)
        del JOBS[20:]
        threading.Thread(target=execute,args=(job,secret),daemon=False).start()
        return dict(job=job.copy())


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(4)
        try:
            with self.server.tls.wrap_socket(self.request,server_side=True) as conn:
                with conn.makefile("rb") as stream:
                    raw=stream.readline(2049)
                if len(raw)>2048 or not raw.endswith(b"\n"):
                    return
                msg=json.loads(raw)
                if not isinstance(msg,dict):
                    return
                token=msg.pop("token",None)
                if not isinstance(token,str) or not secrets.compare_digest(token.encode(),self.server.token.encode()):
                    return
                try:
                    answer=dispatch(msg)
                except (ValueError,TypeError):
                    answer={"error":"Недопустимый запрос к агенту"}
                except (OSError,sp.SubprocessError):
                    answer={"error":"Не удалось получить данные Docker. Проверьте запуск и права пользователя."}
                conn.sendall(json.dumps(answer,ensure_ascii=False).encode()+b"\n")
        except (OSError,ValueError,RecursionError):
            return


def serve():
    os.umask(0o077)
    for path,mode in ((RUNTIME.parent,0o700),(RUNTIME,0o755)):
        path.mkdir(exist_ok=True)
        if path.is_symlink() or path.stat().st_uid!=os.getuid():
            sys.exit("Проверьте владельца каталога .agent")
        path.chmod(mode)
    config=RUNTIME/"session.json"
    with (RUNTIME.parent/"lock").open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("Агент уже запущен")
        with socketserver.ThreadingTCPServer(("127.0.0.1",0),Handler) as server:
            server.tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server.token=secrets.token_hex(32)
            with tempfile.TemporaryDirectory(dir=RUNTIME.parent) as tmp:
                cert,key=Path(tmp)/"cert.pem",Path(tmp)/"key.pem"
                sp.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","365",
                        "-subj","/CN=Bazaltix Hub Agent","-addext","subjectAltName=IP:127.0.0.1",
                        "-keyout",str(key),"-out",str(cert)],check=True,stderr=sp.DEVNULL)
                server.tls.load_cert_chain(cert,key)
                data=dict(port=server.server_address[1],cert=cert.read_text(),token=server.token)
                info=Path(tmp)/"session.json"
                info.write_text(json.dumps(data))
                info.chmod(0o644)
                info.replace(config)
            print("Bazaltix Hub · локальный агент запущен. Для остановки нажмите Ctrl+C.",flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                config.unlink(missing_ok=True)


if __name__=="__main__":
    serve()
