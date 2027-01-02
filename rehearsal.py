"""Disposable probes. Only the database goes into the runtime, never the project .env."""
import json
import re
import secrets
import subprocess as sp
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIMITS = ["--memory=768m", "--pids-limit=160", "--security-opt=no-new-privileges",
          "--log-driver=none", "--label=bazaltix.hub.rehearsal=true"]


def docker(*args, stdin=sp.DEVNULL, timeout=120):
    return sp.run(["docker", *args], stdin=stdin, stdout=sp.PIPE, stderr=sp.DEVNULL,
                  check=True, timeout=timeout).stdout


@contextmanager
def container():
    # Only remove the exact resource created by this invocation, even after timeout.
    with tempfile.TemporaryDirectory() as tmp:
        cid = Path(tmp)/"cid"
        try:
            yield ["run", "--cidfile", str(cid), *LIMITS]
        finally:
            if cid.exists():
                value = cid.read_text().strip()
                if not re.fullmatch("[a-f0-9]{64}",value):
                    raise ValueError("Нет идентификатора временного контейнера")
                docker("rm","-fv",value)


def postgres(image, dump):
    with container() as cmd:
        cid = docker(*cmd,"-d","--network=none","-e","POSTGRES_USER=crm","-e","POSTGRES_DB=crm",
                     "-e","POSTGRES_HOST_AUTH_METHOD=trust","postgres:16-alpine",
                     "postgres","-c","listen_addresses=127.0.0.1",timeout=300).decode().strip()
        if not re.fullmatch("[a-f0-9]{64}",cid):
            raise ValueError("PostgreSQL не создан")
        for _ in range(60):
            try:
                docker("exec",cid,"pg_isready","-U","crm","-h","127.0.0.1","-d","crm",timeout=6)
                break
            except sp.CalledProcessError:
                time.sleep(1)
        else:
            raise TimeoutError("PostgreSQL не запустился")
        with dump.open("rb") as stream:
            docker("exec","-i",cid,"pg_restore","-U","crm","-d","crm","--single-transaction",
                   "--no-owner","--no-privileges",stdin=stream,timeout=600)
        with container() as runner:
            return docker(*runner,"--network=container:"+cid,"--cap-drop=ALL","--read-only",
                          "-e","DATABASE_URL=postgresql://crm@127.0.0.1:5432/crm",
                          image,"node","-e",(HERE/"probe.cjs").read_text(),timeout=300)


def run(folder, revision, pid, path, dbs, tables):
    if not re.fullmatch("[a-f0-9]{40,64}",revision):
        raise ValueError("Нужен полный идентификатор коммита")
    image = "bazaltix-trial-"+secrets.token_hex(12)
    target = ["--target","api"] if pid=="crm" else []
    # git archive excludes untracked secrets, local changes and the backup itself.
    with tempfile.TemporaryFile() as src:
        sp.run(["git","archive","--format=tar",revision],cwd=folder,stdout=src,check=True,timeout=90)
        src.seek(0)
        docker("build","-q","-t",image,*target,"-",stdin=src,timeout=1200)
    try:
        return probe(image,revision,pid,path,dbs,tables)
    finally:
        docker("image","rm",image)


def probe(image,revision,pid,path,dbs,tables):
    if pid=="crm":
        result = postgres(image,path)
    else:
        db = path/"payload"/"data"/dbs[pid]
        with db.open("rb") as stream, container() as cmd:
            result = docker(*cmd,"-i","--network=none","--cap-drop=ALL",image,
                            "python","-c",(HERE/"probe_sqlite.py").read_text(),
                            dbs[pid],tables[pid],pid,stdin=stream,timeout=180)
    data = json.loads(result)
    if (not isinstance(data,dict) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9.]+)?",
            str(data.get("version",""))) or type(data.get("changes")) is not int or data["changes"]<0):
        raise ValueError("Неверный результат проверки")
    return dict(commit=revision[:10],version=data["version"],changes=data["changes"])
