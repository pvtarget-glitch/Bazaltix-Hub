"""Optional local supervisor. Run on the Docker host with the current user's rights."""
import fcntl
import json
import os
import re
import shutil
import secrets
import signal
import socketserver
import sqlite3
import ssl
import tempfile
import subprocess as sp
import sys
import threading
import uuid
import time
from pathlib import Path

import agent
import pairing
import wizard
import settings
import bindings
import self_update
import fleet
import recovery
import cutover
import transfer
import zipfile
import routes
import diagnostics
import automation
import vault

ROOT=Path(__file__).resolve().parent
RUNTIME=ROOT/".agent"/"run"
SERVICES={k:{k} for k in agent.NAMES}
SERVICES.update(crm={"api","web","db","redis","init"},docs={"docs","converter"})
LOCK=threading.Lock()
JOBS=[]
STORE=None
WORKER=None
RELOAD=threading.Event()
BACKGROUND=os.environ.get("BZ_HUB_SERVICE")=="1"
ACTIONS=("install","check","backup","update","connect")


def desktop_message(title,text):
    try:
        sp.run(["notify-send","--app-name=Bazaltix Hub",title,text],check=True,
               stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=2)
        return True
    except (OSError,sp.SubprocessError):
        return False


def notify(product, text):
    """Only locally generated messages. Never pass job output or credentials."""
    if STORE.desktop():
        title="Bazaltix Hub" if product=="hub" else "Bazaltix Hub · "+("CMS" if product=="cms" else agent.NAMES[product])
        desktop_message(title,text)


def announce(job):
    state=job["state"]
    if BACKGROUND:
        print(job["product"],job["action"],state,flush=True)
    if state=="missed":
        notify(job["product"],"Пропущено время резервного копирования")
    elif state in ("interrupted","error"):
        label=dict(cutover="Переключение данных",transfer="Перенос приложений",recovery="Восстановление набора",fleet="Управление приложениями",hubupdate="Обновление Hub",binding="Ключ интеграции",settings="Настройки приложения",wizard="Мастер установки",pair="Подключение входа",unpair="Отключение входа",check="Проверка обновлений",backup="Резервная копия",connect="Подключение",
                   trial="Пробный запуск",verify="Проверка копии",restore="Восстановление",clean="Очистка копий",
                   install="Установка",update="Обновление")[job["action"]]
        notify(job["product"],label+" · проверьте операцию в Hub")


def docker(*args):
    return sp.run(["docker",*args],check=True,text=True,errors="replace",
                  stdout=sp.PIPE,stderr=sp.STDOUT,timeout=12).stdout


def network_checks():
    # Report only the shared-network decision, never container metadata.
    fmt='{{.Label "com.docker.compose.project"}}|{{.Label "com.docker.compose.service"}}|{{.Networks}}'
    result=sp.run(["docker","ps","--filter","status=running","--format",fmt],
                  stdout=sp.PIPE,stderr=sp.DEVNULL,text=True,timeout=2,check=True)
    found={}
    for line in result.stdout.splitlines():
        fields=line.split("|")
        if len(fields)!=3:
            continue
        project,service,networks=fields
        pid=project.removeprefix("bazaltix-")
        if pid in agent.NAMES and project=="bazaltix-"+pid and service==("api" if pid=="crm" else pid):
            found.setdefault(pid,[]).append(set(networks.split(","))-{"","bridge","host","none"})
    checks={}
    for pair in agent.CONNECTIONS:
        left,right=pair.split(":")
        if len(found.get(left,[]))==len(found.get(right,[]))==1:
            checks[pair]="shared" if found[left][0]&found[right][0] else "separate"
    return checks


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
    result={}
    try:
        if job["action"]=="transfer":
            with agent.operation_lock():
                if job["subject"]=="export":
                    result=transfer.export(secret["items"],secret["links"],secret["password"])
                else:
                    result=transfer.receive(secret["key"],secret["password"])
            state="done"
            return
        if job["action"]=="hubupdate":
            with agent.operation_lock():
                code=self_update.apply(job["id"],secret)
            result={"upgrade":code}
            if code=="verified":
                state="done"
            return
        if job["action"]=="connect" and job["target"]=="notify" and isinstance(secret,dict):
            try:
                with agent.operation_lock():
                    answer=routes.configure(job["id"],secret)
                result=dict(settings=answer["code"],added=answer.get("added",0))
                if answer["code"]=="verified":
                    state="done"
            except pairing.ERRORS:
                result={"settings":"preflight"}
            return
        if job["action"]=="connect" and (pid=="flow" or pid=="monitor" and job["target"]=="desk"):
            try:
                with agent.operation_lock():
                    code=settings.connect_flow(job["id"],job["target"],secret) if pid=="flow" else settings.connect_incidents(job["id"])
            except pairing.ERRORS:
                code="preflight"
            result={"settings":code}
            if code=="verified":
                state="done"
            return
        if job["action"] in ("settings","binding"):
            try:
                with agent.operation_lock():
                    code=(bindings.apply(job["id"],secret) if job["action"]=="binding" else settings.apply(pid,secret,job["id"]))
            except pairing.ERRORS:
                code="preflight"
            result={"settings":code}
            if code=="verified":
                state="done"
            return
        if job["action"] in ("wizard","fleet","recovery","cutover"):
            def progress(rows):
                with LOCK:
                    job["result"]={"steps":[row.copy() for row in rows]}
                    STORE.finish(job)
            try:
                if job["action"]=="cutover":
                    ok=cutover.run(secret["rows"],progress,check_route,secret["links"])
                elif job["action"]=="recovery":
                    ok=recovery.run(secret,job["subject"],progress)
                elif job["action"]=="fleet":
                    ok=fleet.run(secret,job["id"],progress)
                else:
                    ok=wizard.run(json.loads(job["subject"]),job["id"],progress,STORE)
                if ok:
                    state="done"
            finally:
                result=job["result"]
            return
        if job["action"] in ("pair","unpair"):
            try:
                with agent.operation_lock():
                    code=pairing.transact(job["subject"].split(","),job["action"]=="pair",job["id"])
            except pairing.ERRORS:
                code="preflight"
            result={"pairing":code}
            if code=="verified":
                state="done"
            return
        if job["action"] in ("verify","restore","trial","clean"):
            with agent.operation_lock():
                result=agent.archive(pid,job["action"],job["subject"])
            state="done"
            return
        # A product's setup script may print its password. Never send it to journald.
        env=dict(os.environ,GIT_TERMINAL_PROMPT="0",BZ_AGENT_PIPE="1")
        if job["action"]=="update":
            env["BZ_APPROVAL"]=job["subject"]
            env["BZ_TRIAL_JOB"]=str(job["id"])
        output=sp.DEVNULL if BACKGROUND else None
        proc=sp.run(args,cwd=ROOT,input=secret+"\n",text=True,env=env,
                    stdout=output,stderr=output,start_new_session=True)
        if job["action"]=="update":
            try:
                trial=json.loads((ROOT/"reports"/(pid+".json")).read_text()).get("trial")
                if isinstance(trial,dict) and trial.get("job")==str(job["id"]):
                    result["trial"]=trial
            except (OSError,ValueError,AttributeError):
                pass
        if proc.returncode==0:
            state="done"
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error,sp.SubprocessError,RecursionError,zipfile.BadZipFile,RuntimeError,EOFError):
        pass
    finally:
        with LOCK:
            job.update(state=state,finished=int(time.time()),result=result)
            STORE.finish(job)
            if job["action"]=="hubupdate" and state=="done":
                RELOAD.set()
        announce(job)


def launch(pid,action,target="",secret="",slot=None,now=None,subject=""):
    """Caller holds LOCK. All interactive and scheduled work uses this queue."""
    global WORKER
    if RELOAD.is_set() or JOBS and JOBS[0]["state"]=="running":
        return {"error":"Дождитесь окончания предыдущей операции"}
    job=STORE.begin(pid,action,target,int(time.time()) if now is None else now,slot,subject)
    if not job:
        return {}
    JOBS.insert(0,job)
    del JOBS[20:]
    if job["state"]=="running":
        WORKER=threading.Thread(target=execute,args=(job,secret),daemon=False)
        WORKER.start()
    return dict(job=job.copy())


def tick(now):
    with LOCK:
        if JOBS and JOBS[0]["state"]=="running":
            return
        slots=STORE.schedules()
        if not slots or slots[0]["due"]>now:
            return
        slot=slots[0]
        job=launch(slot["product"],slot["action"],slot=slot,now=now).get("job")
    if job and job["state"]=="missed":
        announce(job)


def storage_request(msg):
    op=msg["op"]
    pid=msg.get("product")
    if op!="reserve" and pid not in agent.NAMES:
        raise ValueError()
    store=agent.storage()
    if op=="backups" and set(msg)=={"op","product","offset"}:
        return store.page(pid,msg["offset"])
    with LOCK:
        if JOBS and JOBS[0]["state"]=="running":
            return {"error":"Дождитесь окончания предыдущей операции"}
        if op=="archive" and set(msg)=={"op","product","action","subject","confirm"}:
            action,subject=msg["action"],msg["subject"]
            if action not in ("verify","restore","trial","clean") or msg["confirm"] is not (action!="verify"):
                raise ValueError()
            if action=="clean":
                if not isinstance(subject,str) or not re.fullmatch("[a-f0-9]{64}",subject):
                    raise ValueError()
            else:
                try:
                    store.path(pid,subject)
                except ValueError:
                    return {"error":"Проверьте имя и наличие копии"}
            return launch(pid,action,subject=subject)
        try:
            with agent.operation_lock():
                if op=="retention" and set(msg)=={"op","product","enabled","keep","days"}:
                    store.configure(pid,msg["enabled"],msg["keep"],msg["days"])
                elif op=="pin" and set(msg)=={"op","product","name","enabled"}:
                    store.pin(pid,msg["name"],msg["enabled"])
                elif op=="reserve" and set(msg)=={"op","reserve"}:
                    store.set_reserve(msg["reserve"])
                else:
                    raise ValueError()
        except BlockingIOError:
            return {"error":"Идёт операция в терминале"}
    return {}


PROBE_LOCK=threading.Lock()


def check_route(pair,delivery):
    if pair in ("flow:forms","flow:notify","flow:crm","flow:portal") and delivery is False:
        try:
            return {"code":"authorized" if settings.flow_probe(pair.split(":")[1]) else "missing"}
        except pairing.ERRORS:
            return {"code":"container"}
    if pair in ("monitor:desk","flow:desk") and delivery is False:
        try:
            return {"code":"authorized" if settings.desk_probe(pair.split(":")[0]) else "missing"}
        except pairing.ERRORS:
            return {"code":"container"}
    if (not isinstance(pair,str) or pair not in agent.CONNECTIONS|{"desk:forms"}
            or type(delivery) is not bool or (delivery and pair not in diagnostics.DELIVERY)):
        raise ValueError()
    if not PROBE_LOCK.acquire(blocking=False):
        return {"error":"Уже идёт диагностика. Повторите через несколько секунд."}
    try:
        source=pair.split(":")[0]
        ids=docker("ps","--filter","status=running","--filter","label=com.docker.compose.project=bazaltix-"+source,
                   "--filter","label=com.docker.compose.service="+source,"--format","{{.ID}}").splitlines()
        if len(ids)!=1 or not re.fullmatch("[0-9a-f]{12,64}",ids[0]):
            return {"code":"container"}
        receipt=uuid.uuid4().hex if delivery else ""
        script=(ROOT/"diagnostics.py").read_text()
        result=sp.run(["docker","exec","-i","--user","10001",ids[0],"python","-I","-B","-",pair,receipt],
                      input=script,stdout=sp.PIPE,stderr=sp.DEVNULL,timeout=14,text=True,errors="replace")
        code=result.stdout.strip()
        if result.returncode or code not in diagnostics.CODES or (code=="receipt" and not delivery):
            return {"code":"timeout" if result.returncode==142 else "invalid"}
        return dict(code=code,receipt=receipt if code=="receipt" else "")
    except sp.TimeoutExpired:
        return {"code":"timeout"}
    finally:
        PROBE_LOCK.release()


def dispatch(msg):
    if not isinstance(msg,dict):
        raise ValueError()
    if msg.get("op")=="chunk" and set(msg)=={"op","key","offset","data"}:
        with LOCK:
            return transfer.chunk(msg["key"],msg["offset"],msg["data"])
    if msg.get("op")=="transfer" and set(msg)=={"op","key","items","links","password"}:
        if not shutil.which("gpg"):
            return {"error":"На хосте агента нужен GnuPG (gpg)."}
        if (not isinstance(msg["password"],str) or not 12<=len(msg["password"])<=128
                or any(c in msg["password"] for c in "\n\r\0")):
            raise ValueError()
        if msg["key"]:
            if msg["items"] or msg["links"]:
                raise ValueError()
            transfer.file(msg["key"],".in")
        else:
            if not msg["items"] or not set(msg["items"])<=set(agent.NAMES):
                raise ValueError()
            transfer.check_links(msg["items"],msg["links"])
        with LOCK:
            return launch("hub","transfer",secret=msg,subject="import" if msg["key"] else "export")
    if msg.get("op")=="cutover" and set(msg)=={"op","confirmation","products","links","ack"}:
        with LOCK:
            try:
                if msg["ack"]!="REPLACE" or not isinstance(msg["links"],list):
                    raise ValueError()
                rows=cutover.prepare(msg["confirmation"],msg["products"],JOBS)
                names={row["name"] for row in rows}
                links=set(msg["links"])
                for job in JOBS:
                    if job["action"]=="transfer" and job["subject"]=="import" and job["state"]=="done":
                        result=job["result"]
                        if names.intersection(c["name"] for c in result["copies"].values()):
                            links.update(result["links"])
                return launch(rows[0]["product"],"cutover",secret=dict(rows=rows,links=links))
            except pairing.ERRORS:
                return {"error":"Проверьте выбранные копии заново и подтвердите замену."}
    if msg.get("op")=="recovery" and set(msg)=={"op","items","confirmation"}:
        with LOCK:
            try:
                rows=recovery.prepare(msg["items"],msg["confirmation"],JOBS)
            except pairing.ERRORS:
                return {"error":"Набор устарел. Выберите копии и повторите проверку."}
            mode="restore" if msg["confirmation"] else "verify"
            return launch(rows[0]["product"],"recovery",secret=rows,subject=mode)
    if msg=={"op":"fleet"}:
        return {"apps":{pid:fleet.describe(pid,rows) for pid,rows in fleet.inventory().items()}}
    if msg.get("op")=="manage" and set(msg)=={"op","plan"}:
        plan=msg["plan"]
        try:
            fleet.validate(plan)
            if any(install_state(pid)!="local" for pid in plan["items"]):
                raise ValueError()
        except pairing.ERRORS:
            return {"error":"Проверьте локальные папки и повторите проверку версий."}
        with LOCK:
            return launch(next(iter(plan["items"])),"fleet",secret=plan,subject=plan["mode"],target=plan["service"])
    if msg=={"op":"hubcheck"}:
        try:
            with agent.operation_lock():
                return self_update.check()
        except pairing.ERRORS+(SyntaxError,):
            return {"error":"Проверьте доступ к GitHub, чистую ветку main и официальный HTTPS-адрес репозитория Hub."}
    if msg.get("op")=="hubupdate" and set(msg)=={"op","approval"}:
        if not re.fullmatch("[a-f0-9]{40}:[a-f0-9]{40}",msg["approval"]):
            raise ValueError()
        with LOCK:
            return launch("hub","hubupdate",secret=msg["approval"],subject=msg["approval"][-40:][:10])
    if msg.get("op")=="notify":
        action=msg.get("action")
        try:
            if action in ("overview","review","change"):
                return routes.inspect_routes(msg)
            if action=="apply":
                plan=msg["plan"]
                if set(plan)!={"product","events","source","targets","revision"}:
                    raise ValueError()
                routes.validate(plan)
                with LOCK:
                    return launch(plan["product"],"connect","notify",secret=plan)
            if action=="list":
                return routes.talk("list")
            if action=="test" and len(msg["targets"])==1 and type(msg["targets"][0])==int:
                result=routes.talk("test",targets=msg["targets"],revision=msg["revision"])
                return result if "job" in result else {"error":"Получатели изменились. Откройте мастер заново."}
            if action=="status" and type(msg["job"])==int:
                return routes.talk("status",job=msg["job"])
        except pairing.ERRORS:
            return {"error":"Проверьте локальный Notify 0.4.0, его контейнер и версию агента."}
        raise ValueError()
    if msg.get("op")=="diagnose" and set(msg)=={"op","pair","delivery"}:
        return check_route(msg["pair"],msg["delivery"])
    if msg.get("op")=="binding" and set(msg)=={"op","route"} and msg["route"] in bindings.KEYS:
        try:
            return bindings.inspect(msg["route"])[0]
        except pairing.ERRORS:
            return {"error":"Проверьте, что оба приложения запущены из соседних каталогов Bazaltix через Docker Compose."}
    if msg.get("op")=="rekey" and set(msg)=={"op","route","change","org","revision"}:
        if (msg["route"] not in bindings.KEYS or msg["change"] not in ("enable","disable","rotate")
                or not re.fullmatch("[a-f0-9]{64}",msg["revision"])
                or not re.fullmatch("(?:[a-f0-9-]{36})?",msg["org"])):
            raise ValueError()
        src,dst=msg["route"].split(":")
        with LOCK:
            return launch(src,"binding",dst,secret=msg,subject=msg["change"])
    if msg.get("op")=="settings" and set(msg)=={"op","product"}:
        try:
            return settings.read(msg["product"])[0]
        except pairing.ERRORS:
            return {"error":"Проверьте папку, HTTPS origin и формат параметров в .env"}
    if msg.get("op")=="configure" and set(msg)=={"op","product","revision","changes"}:
        pid=msg["product"]
        settings.validate(pid,msg["changes"])
        if not isinstance(msg["revision"],str) or not re.fullmatch("[a-f0-9]{64}",msg["revision"]):
            raise ValueError()
        with LOCK:
            return launch(pid,"settings",secret=msg,subject=",".join(sorted(msg["changes"])))
    if msg.get("op")=="wizard" and set(msg)=={"op","plan"}:
        plan=msg["plan"]
        rows=wizard.steps(plan)
        with LOCK:
            try:
                if plan.get("desktop")==["enable"] and not shutil.which("notify-send"):
                    return {"error":"Для уведомлений Linux нужен notify-send."}
                wizard.preflight(plan,install_state)
            except (OSError,ValueError):
                return {"error":"Проверьте папки приложений и резерв места. Обновите список перед запуском."}
            return launch(rows[0]["product"],"wizard",subject=json.dumps(plan))
    if msg=={"op":"pairings"}:
        try:
            return dict(states=pairing.inventory())
        except pairing.ERRORS:
            return {"error":"Проверьте .env, Docker и состояние контейнера Hub"}
    if msg.get("op")=="pair" and set(msg)=={"op","products","enable"}:
        ids=msg["products"]
        if (type(msg["enable"]) is not bool or not isinstance(ids,list) or not ids or
                any(not isinstance(p,str) or p not in agent.NAMES for p in ids) or len(set(ids))!=len(ids)):
            raise ValueError()
        with LOCK:
            return launch(ids[0],"pair" if msg["enable"] else "unpair",subject=",".join(ids))
    if msg=={"op":"networks"}:
        try:
            return dict(networks=network_checks())
        except (OSError,sp.SubprocessError,UnicodeError):
            return dict(networks={})
    if msg=={"op":"status"}:
        try:
            space=agent.storage().space()
        except (OSError,ValueError,sqlite3.Error):
            space=None
        with LOCK:
            return dict(version="0.31.0",jobs=[j.copy() for j in JOBS],space=space,
                        schedules=STORE.schedules(),zone=time.strftime("%Z (UTC%z)"),
                        background=BACKGROUND,desktop=STORE.desktop(),canNotify=bool(shutil.which("notify-send")),
                        projects={p:install_state(p) for p in agent.NAMES})
    if msg.get("op") in ("backups","retention","pin","archive","reserve"):
        return storage_request(msg)
    if msg=={"op":"metrics"}:
        return metrics()
    if msg.get("op")=="desktop" and set(msg)=={"op","enabled"}:
        if type(msg["enabled"]) is not bool:
            raise ValueError()
        if msg["enabled"] and not desktop_message("Bazaltix Hub","Уведомления Linux включены"):
            return {"error":"Не удалось отправить уведомление. Проверьте notify-send и графический сеанс."}
        return dict(desktop=STORE.desktop(msg["enabled"]))
    if msg.get("op")=="incident" and set(msg)=={"op","product","kind"}:
        texts={"offline":"Сервис недоступен. Проверьте его в Hub",
               "recovered":"Сервис снова доступен","update":"В main есть изменения"}
        if msg["product"]=="hub":
            texts={"disk_low":"Мало места для резервных копий","disk_ok":"Места для копий снова достаточно"}
        if msg["kind"] not in texts or msg["product"] not in (*agent.NAMES,"cms","hub"):
            raise ValueError()
        notify(msg["product"],texts[msg["kind"]])
        return {}
    if msg.get("op")=="schedule" and set(msg)=={"op","product","action","day","clock","enabled"}:
        pid=msg["product"]
        automation.validate(pid,msg["action"],msg["day"],msg["clock"])
        if msg["enabled"] and install_state(pid)!="local":
            return {"error":"Проверьте папку проекта рядом с Hub"}
        with LOCK:
            STORE.configure(pid,msg["action"],msg["day"],msg["clock"],msg["enabled"],int(time.time()))
            return dict(schedules=STORE.schedules())
    if not all(isinstance(v,str) for v in msg.values()):
        raise ValueError()
    pid=msg.get("product")
    if pid not in agent.NAMES:
        raise ValueError()
    if msg.get("op")=="logs" and set(msg)=={"op","product","service"}:
        return logs(pid,msg["service"])
    keys={"op","action","product","target","secret"}
    if msg.get("action")=="update":
        keys.add("approval")
    if msg.get("op")!="start" or set(msg)!=keys:
        raise ValueError()
    action,target,secret=msg["action"],msg["target"],msg["secret"]
    if action not in ACTIONS or (action=="connect" and pid+":"+target not in agent.CONNECTIONS|{"monitor:desk","flow:desk","flow:forms","flow:notify","flow:crm","flow:portal"}):
        raise ValueError()
    if action!="connect" and target:
        raise ValueError()
    pattern=("(?:write)?" if pid=="flow" and target=="desk" else
             "[a-f0-9]{64}" if target=="analytics" else
             "bzk_[a-f0-9]{64}" if target=="crm" and (pid in agent.CRM_SCOPES or pid=="flow") else "")
    if not isinstance(secret,str) or not re.fullmatch(pattern,secret):
        raise ValueError()
    if install_state(pid)!=("absent" if action=="install" else "local"):
        return {"error":"Проверьте папку проекта рядом с Hub"}
    if action=="update":
        if not re.fullmatch(r"[a-f0-9]{40,64}:[a-f0-9]{40,64}",msg["approval"]):
            return {"error":"Сначала проверьте обновления"}
        try:
            report=json.loads((ROOT/"reports"/(pid+".json")).read_text())
        except (OSError,ValueError):
            return {"error":"Сначала проверьте обновления"}
        if not report.get("compatible") or report.get("approval")!=msg["approval"]:
            return {"error":"Версия изменилась. Повторите проверку"}
    with LOCK:
        return launch(pid,action,target,secret,subject=msg.get("approval",""))


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(4)
        try:
            with self.server.tls.wrap_socket(self.request,server_side=True) as conn:
                with conn.makefile("rb") as stream:
                    raw=stream.readline(270001)
                if len(raw)>270000 or not raw.endswith(b"\n"):
                    return
                msg=json.loads(raw)
                if not isinstance(msg,dict):
                    return
                token=msg.pop("token",None)
                if not isinstance(token,str) or not secrets.compare_digest(token.encode(),self.server.token.encode()):
                    return
                try:
                    if msg.get("op") not in ("chunk","transfer") and len(raw)>2048:
                        raise ValueError()
                    answer=dispatch(msg)
                except (ValueError,TypeError):
                    answer={"error":"Недопустимый запрос к агенту"}
                except sqlite3.Error:
                    answer={"error":"Проверьте место на диске и каталог .agent"}
                except (OSError,sp.SubprocessError):
                    answer={"error":"Не удалось получить данные Docker. Проверьте запуск и права пользователя."}
                conn.sendall(json.dumps(answer,ensure_ascii=False).encode()+b"\n")
        except (OSError,ValueError,RecursionError):
            return


def serve():
    global STORE,JOBS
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
        STORE=automation.Store(RUNTIME.parent/"automation.sqlite")
        JOBS=STORE.recent()
        if STORE.interrupted and JOBS:
            announce(JOBS[0])
        stopping=threading.Event()
        for sig in (signal.SIGTERM,signal.SIGINT):
            signal.signal(sig,lambda *_: stopping.set())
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
            print("Bazaltix Hub · локальный агент запущен.",flush=True)
            server.timeout=0.5
            next_tick=0
            try:
                while not stopping.is_set() and not RELOAD.is_set():
                    if time.monotonic()>=next_tick:
                        tick(int(time.time()))
                        next_tick=time.monotonic()+10
                    server.handle_request()
            finally:
                config.unlink(missing_ok=True)
        if WORKER:
            WORKER.join()
        if RELOAD.is_set() and not stopping.is_set():
            os.execv(sys.executable,[sys.executable,"-u",str(ROOT/"bridge.py")])


if __name__=="__main__":
    serve()
