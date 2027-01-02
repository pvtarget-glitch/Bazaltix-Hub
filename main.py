"""Loopback-only Bazaltix status panel. No Docker or shell access."""
import asyncio
import accounts
import inbox
import json
import os
import re
import secrets
import sqlite3
import ssl
import time
from collections import deque
from contextlib import asynccontextmanager, closing
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import uvicorn
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

VERSION = "0.31.0"
ROOT = Path(__file__).parent
DB = ROOT / "data/hub.sqlite"
REPORTS = ROOT / "reports"
PRODUCTS = json.loads((ROOT/"static/products.json").read_text())
PORTS = dict(crm=8080, cms=None, forms=8090, docs=8100, desk=8110, portal=8120, analytics=8130, monitor=8150,flow=8160,notify=8170)
PAIRS = ["forms:analytics","forms:crm","portal:desk","portal:docs","portal:crm",
         "desk:forms","desk:crm","docs:forms","docs:crm","cms:forms","cms:analytics","monitor:desk","flow:desk","flow:forms","flow:crm","flow:portal","flow:notify","monitor:notify","desk:notify","crm:notify"]
PASSWORD = os.getenv("ADMIN_PASSWORD","")
states = {}
sessions = {}
attempts = deque()
login_slots = asyncio.Semaphore(2)
lock = asyncio.Lock()


def target(pid):
    port = PORTS[pid]
    default = f"http://127.0.0.1:{port}" if port else ""
    address = os.getenv(pid.upper()+"_URL",default).strip().rstrip("/")
    if not address:
        return ""
    u = urlsplit(address)
    if (not u.hostname or u.username is not None or u.path or u.fragment or u.query or
        not re.fullmatch(r"[a-zA-Z0-9.-]+(:[0-9]{1,5})?",u.netloc) or u.port==0 or
        not (u.scheme=="https" or (u.scheme=="http" and u.hostname in ("localhost","127.0.0.1")))):
        raise ValueError(f"Invalid {pid.upper()}_URL")
    return address


def valid_manifest(pid, data):
    return (isinstance(data,dict) and data.get("spec")=="1.0" and data.get("id")==pid and
            data.get("name")=="Bazaltix "+PRODUCTS[pid][0] and
            isinstance(data.get("version"),str) and
            re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+",data["version"]) and
            all(isinstance(data.get(k),list) and
                all(isinstance(s,str) and re.fullmatch(r"[a-z][a-z0-9.-]*\.v[1-9][0-9]*",s)
                    for s in data[k]) and len(set(data[k]))==len(data[k])
                for k in ("api","accepts","publishes")))


async def read(client,url,html=False):
    async with client.stream("GET",url,headers={"Accept-Encoding":"identity"}) as res:
        res.raise_for_status()
        raw = bytearray()
        async for part in res.aiter_bytes():
            raw.extend(part)
            if len(raw)>65536:
                raise ValueError()
        if html:
            return raw.decode()
        data = json.loads(raw)
        if not isinstance(data,dict):
            raise ValueError()
        return data


async def probe(client,pid,url):
    started = time.monotonic()
    row = dict(id=pid,url=url,status="offline",version="",reason="Нет ответа",manifest=None)
    if not url:
        return dict(row,status="disabled",reason="Адрес не задан")
    try:
        if pid=="cms":
            if "Bazaltix CMS" not in await read(client,url+"/admin",True):
                raise ValueError()
            row.update(status="partial",reason="Страница входа доступна, версия неизвестна")
        else:
            info = await read(client,url+"/api/health")
            version = info.get("version")
            if info.get("status")!="ok" or not isinstance(version,str) or not re.fullmatch(
                    r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9.-]+)?",version):
                raise ValueError()
            if pid=="crm":
                if info.get("db")!="ok":
                    raise ValueError()
                row.update(status="partial",version=version,reason="API и БД доступны, без манифеста")
            else:
                data = await read(client,url+"/.well-known/bazaltix.json")
                if not valid_manifest(pid,data) or data["version"]!=version:
                    raise ValueError()
                row.update(status="ok",version=version,manifest=data,reason="Манифест 1.0")
    except httpx.HTTPStatusError as exc:
        row.update(status="warning",reason=f"HTTP {exc.response.status_code}")
    except (ValueError,RecursionError):
        row.update(status="warning",reason="Проверьте адрес, версию и манифест")
    except httpx.HTTPError:
        pass
    row["ms"] = round((time.monotonic()-started)*1000)
    return row


async def limited(client,pid):
    url = target(pid)
    try:
        return await asyncio.wait_for(probe(client,pid,url),5)
    except asyncio.TimeoutError:
        return dict(id=pid,url=url,status="offline",version="",reason="Тайм-аут",manifest=None)


def alert(db,now,pid,kind,action=""):
    db.execute("INSERT INTO alerts(at,product,kind,action) VALUES(?,?,?,?)",(now,pid,kind,action))
    db.execute("DELETE FROM alerts WHERE id <= last_insert_rowid()-100")


def observe(db,row,now,maintenance):
    """Only alert after a healthy baseline and a second failed sample at least 30s later."""
    pid,url,status=row["id"],row["url"],row["status"]
    db.execute("DELETE FROM watch WHERE product=? AND url<>?",(pid,url))
    old=db.execute("SELECT failed,notified FROM watch WHERE product=?",(pid,)).fetchone()
    if status in ("ok","partial"):
        db.execute("INSERT OR REPLACE INTO watch VALUES(?,?,NULL,0)",(pid,url))
        if old and old[1]:
            return "recovered"
    elif old and status in ("warning","offline") and not old[1]:
        if maintenance or old[0] is None:
            db.execute("UPDATE watch SET failed=? WHERE product=?",(None if maintenance else now,pid))
        elif now-old[0]>=30:
            db.execute("UPDATE watch SET notified=1 WHERE product=?",(pid,))
            return "offline"


def read_reports():
    reports={}
    for pid in PORTS:
        try:
            data=json.loads((REPORTS/(pid+".json")).read_text())
            if isinstance(data,dict):
                reports[pid]=data
        except (ValueError,OSError):
            pass
    return reports


def collect(db,agent,reports):
    """Deduplicate events across monitor ticks, browser tabs and Hub restarts."""
    messages=[]
    cursor=dict(db.execute("SELECT name,value FROM cursors"))
    if agent.get("space"):
        level="disk_low" if agent["space"]["low"] else "disk_ok"
        if cursor.get("disk")!=level:
            db.execute("INSERT OR REPLACE INTO cursors VALUES('disk',?)",(level,))
            if level=="disk_low" or "disk" in cursor:
                alert(db,int(time.time()),"hub",level)
                messages.append(("hub",level))
    # Keep two windows of agent IDs. An older response can arrive after a newer one.
    seen=json.loads(cursor.get("jobs","[]"))
    changed=False
    for job in reversed(agent["jobs"]):
        if not job.get("id") or not job.get("finished"):
            continue
        marker=f"{job['id']}-{job['started']}"
        if marker in seen:
            continue
        seen.append(marker)
        changed=True
        if job["state"] in ("error","interrupted","missed"):
            alert(db,job["finished"],job["product"],job["state"],job["action"])
    if changed:
        db.execute("INSERT OR REPLACE INTO cursors VALUES('jobs',?)",(json.dumps(seen[-40:]),))
    for pid,r in reports.items():
        if any(j["product"]==pid and j["state"]=="running" and j["action"]=="update" for j in agent["jobs"]):
            continue
        tip=r.get("tip")
        if not (r.get("compatible") and isinstance(r.get("checked"),int) and
                isinstance(tip,str) and re.fullmatch("[a-f0-9]{10}",tip)):
            continue
        if cursor.get(pid)!=tip:
            db.execute("INSERT OR REPLACE INTO cursors VALUES(?,?)",(pid,tip))
            if r.get("head")!=tip:
                alert(db,r["checked"],pid,"update")
                messages.append((pid,"update"))
    return messages


async def send_desktop(messages):
    for pid,kind in messages:
        try:
            await agent_request("incident",product=pid,kind=kind)
        except HTTPException:
            pass  # The in-panel event is already durable.


def observe_links(db,results,networks,now,maintenance):
    rows={r["id"]:r for r in results}
    for pair, in db.execute("SELECT pair FROM links"):
        if pair not in PAIRS:
            continue
        a,b=pair.split(":")
        if a in maintenance or b in maintenance or a not in rows or b not in rows:
            continue
        snapshot=tuple(rows[pid][field] for pid in (a,b) for field in ("status","version"))+(networks.get(pair,"unknown"),)
        last=db.execute("SELECT src,sv,dst,dv,network FROM link_history WHERE pair=? ORDER BY id DESC LIMIT 1",(pair,)).fetchone()
        if last!=snapshot:
            db.execute("INSERT INTO link_history(at,pair,src,sv,dst,dv,network) VALUES(?,?,?,?,?,?,?)",(now,pair,*snapshot))
            db.execute("DELETE FROM link_history WHERE pair=? AND id NOT IN (SELECT id FROM link_history WHERE pair=? ORDER BY id DESC LIMIT 20)",(pair,pair))


async def refresh():
    async with lock:
        async with httpx.AsyncClient(timeout=2,trust_env=False,follow_redirects=False) as client:
            agent,*results = await asyncio.gather(agent_request("status"),*(limited(client,p) for p in PORTS))
        networks={}
        if agent.get("connected") and agent.get("version")==VERSION:
            try:
                networks=(await agent_request("networks")).get("networks",{})
            except HTTPException:
                pass
        maintenance={j["product"] for j in agent["jobs"] if j["state"]=="running"
                     and j["action"] in ("backup","update","connect")}
        for job in agent["jobs"]:
            if job["action"] in ("fleet","cutover") and job["state"]=="running" and job.get("subject")!="check":
                maintenance.update(s["product"] for s in job.get("result",{}).get("steps",[]) if s["state"]=="running")
        now = int(time.time())
        with closing(sqlite3.connect(DB)) as db, db:
            messages=collect(db,agent,read_reports())
            observe_links(db,results,networks,now,maintenance)
            for row in results:
                pid = row["id"]
                kind=observe(db,row,now,pid in maintenance)
                if kind:
                    alert(db,now,pid,kind)
                    messages.append((pid,kind))
                old = db.execute("SELECT status,version,url FROM current WHERE id=?",(pid,)).fetchone()
                new = (row["status"],row["version"],row["url"])
                if old!=new:
                    db.execute("INSERT INTO history VALUES(?,?,?,?,?)",(now,pid,*new))
                    db.execute("INSERT OR REPLACE INTO current VALUES(?,?,?,?)",(pid,*new))
            db.execute("DELETE FROM history WHERE rowid NOT IN (SELECT rowid FROM history ORDER BY rowid DESC LIMIT 500)")
        states.update(time=now,items=results,networks=networks)
        if messages and agent.get("desktop"):
            await send_desktop(messages)


async def monitor():
    while True:
        await asyncio.sleep(60)
        try:
            await refresh()
        except (sqlite3.Error,OSError):
            states["time"]=0


@asynccontextmanager
async def lifespan(app):
    if len(PASSWORD)<16:
        raise RuntimeError("Run ./setup.sh or set ADMIN_PASSWORD (16+ characters)")
    DB.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(DB)) as db,db:
        accounts.initialize(db)
        inbox.initialize(db)
        db.executescript("""
        CREATE TABLE IF NOT EXISTS current(id TEXT PRIMARY KEY,status TEXT,version TEXT,url TEXT);
        CREATE TABLE IF NOT EXISTS history(at INTEGER,id TEXT,status TEXT,version TEXT,url TEXT);
        CREATE TABLE IF NOT EXISTS links(pair TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS link_history(id INTEGER PRIMARY KEY, at INTEGER,pair TEXT,
            src TEXT,sv TEXT,dst TEXT,dv TEXT,network TEXT);
        CREATE INDEX IF NOT EXISTS link_samples ON link_history(pair,id);
        CREATE TABLE IF NOT EXISTS watch(product TEXT PRIMARY KEY,url TEXT,failed INTEGER,notified INTEGER);
        INSERT OR IGNORE INTO watch SELECT id,url,NULL,0 FROM current WHERE status IN ('ok','partial');
        CREATE TABLE IF NOT EXISTS cursors(name TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY AUTOINCREMENT,at INTEGER,product TEXT,
                                         kind TEXT,action TEXT,seen INTEGER DEFAULT 0);
        """)
    await refresh()
    task=asyncio.create_task(monitor())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)
        sessions.clear()


app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
app.mount("/static",StaticFiles(directory=ROOT/"static"))
app.mount("/assets",StaticFiles(directory=ROOT/"assets"))


@app.exception_handler(RequestValidationError)
async def invalid(req,exc):
    return JSONResponse({"detail":"Проверьте значения полей и формат логина"},422)


@app.middleware("http")
async def protect(req,call_next):
    res=await call_next(req)
    res.headers["Cache-Control"]="no-store"
    res.headers["Content-Security-Policy"]="default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
    if req.url.path=="/" and accounts.key("flow") and target("flow"):
        res.headers["Content-Security-Policy"]+="; frame-src "+target("flow")
    res.headers["Referrer-Policy"]="strict-origin" if req.url.path=="/" else "no-referrer"
    return res


@app.get("/")
def index():
    return FileResponse(ROOT/"static/index.html")


@app.get("/api/health")
def health():
    return dict(status="ok",version=VERSION)


@app.get("/.well-known/bazaltix.json")
def manifest():
    return dict(id="hub",name="Bazaltix Hub",spec="1.0",version=VERSION,api=["hub.catalog.v1"],accepts=[],publishes=[])


@app.post("/api/login")
async def login(data:accounts.Login):
    now=time.monotonic()
    while attempts and attempts[0]<now-60:
        attempts.popleft()
    if len(attempts)>=12:
        raise HTTPException(429)
    attempts.append(now)
    async with login_slots:
        identity=await asyncio.to_thread(accounts.authenticate,DB,data,PASSWORD)
    if not identity:
        raise HTTPException(401)
    if now in attempts:
        attempts.remove(now)
    for k in list(sessions):
        if sessions[k][0]<now:
            del sessions[k]
    token=secrets.token_urlsafe(32)
    sessions["Bearer "+token]=(now+43200,*identity)
    return dict(token=token)


async def principal(request:Request):
    key=request.headers.get("authorization")
    entry=sessions.get(key)
    if not entry or entry[0]<=time.monotonic():
        raise HTTPException(401)
    with closing(sqlite3.connect(DB)) as db:
        # Owner authentication is independent of changes to the owner's app list.
        revision=entry[2] if entry[1]!="admin" else db.execute(
            "SELECT revision FROM members WHERE id='admin'").fetchone()[0]
        return accounts.identity(db,entry[1],revision)


inbox.install(app,principal,lambda:DB,target,PRODUCTS)


async def admin(user=Depends(principal)):
    if user["id"]!="admin":
        raise HTTPException(403,"Только для владельца Hub")
    return user["id"]


@app.post("/api/logout")
async def logout(request:Request,user=Depends(principal)):
    sessions.pop(request.headers["authorization"],None)
    return {}


@app.get("/api/me")
def me(user=Depends(principal)):
    connected=[pid for pid in PORTS if accounts.key(pid) and target(pid)]
    options=list(PORTS) if user["id"]=="admin" else list(user["grants"])
    return dict(widgets=inbox.layout(DB,user["id"]),
                deskWidget=target("desk")+"/widget" if "desk" in user["grants"] and "desk" in connected else "",
                username=user["username"],owner=user["id"]=="admin",version=VERSION,
                apps=[dict(id=pid,account=user["grants"].get(pid,""),ready=pid in connected)
                      for pid in options],origin=accounts.origin())


PRESETS={"order":["flow"],"lead":["flow","forms","crm"],
         "service":["flow","forms","crm","docs","notify","portal"]}


@app.post("/api/automation/check/{preset}")
async def automation_check(preset:str,request:Request,user=Depends(principal)):
    if user["id"]!="admin" or request.headers.get("origin")!=accounts.origin():
        raise HTTPException(403,"Нужен владелец Hub")
    if preset not in PRESETS:
        raise HTTPException(404)
    ids=PRESETS[preset]
    connected=accounts.key("flow") and target("flow")
    result={"checks":{"flow":"assign" if connected else "sso"},"forms":[],"templates":[]}
    async with httpx.AsyncClient(timeout=7,trust_env=False,follow_redirects=False) as client:
        probes=asyncio.gather(*(limited(client,p) for p in ids))
        if connected and user["grants"].get("flow")=="admin":
            try:
                reply=await asyncio.wait_for(inbox.collect(client,"flow",user,target("flow"),"readiness",preset),8)
            except asyncio.TimeoutError:
                reply=None
            result["checks"]["flow"]="unavailable"
            if isinstance(reply,dict) and isinstance(reply.get("checks"),dict):
                result["checks"]["flow"]="ok"
                for pid in ids[1:]:
                    code=reply["checks"].get(pid)
                    result["checks"][pid]=code if isinstance(code,str) and code in {
                        "ok","missing","scope","name","tenant","status","denied","form","route",
                        "link","blocked","pin","template"} else "unavailable"
                for key,field,pattern in (("forms","id","[a-f0-9]{32}"),("templates","pin","[1-9][0-9]{0,8}:[1-9][0-9]{0,8}")):
                    rows=reply.get(key)
                    if isinstance(rows,list):
                        result[key]=[{field:r[field],"title":r["title"][:80]} for r in rows[:40]
                                     if isinstance(r,dict) and isinstance(r.get("title"),str)
                                     and isinstance(r.get(field),str) and re.fullmatch(pattern,r[field])]
        result["apps"]=[{k:row[k] for k in ("id","version","status")} for row in await probes]
    if await principal(request)!=user:
        raise HTTPException(409,"Права изменились")
    return result


@app.post("/api/automation")
async def automation(request:Request,user=Depends(principal)):
    if request.headers.get("origin")!=accounts.origin():
        raise HTTPException(403,"Откройте Hub по адресу "+accounts.origin())
    url=target("flow")
    if url==accounts.origin():
        raise HTTPException(409,"Укажите отдельный адрес Flow")
    return accounts.ticket(DB,user,"flow",url,editor=True)


@app.post("/api/sso/{pid}")
async def sso(pid:str,request:Request,user=Depends(principal)):
    if pid not in PORTS:
        raise HTTPException(404)
    if request.headers.get("origin")!=accounts.origin():
        raise HTTPException(403,"Откройте Hub по адресу "+accounts.origin())
    return accounts.ticket(DB,user,pid,target(pid))


@app.get("/api/users")
def users(key=Depends(admin)):
    return accounts.directory(DB)


@app.post("/api/users")
def add_user(member:accounts.Member,key=Depends(admin)):
    return accounts.save(DB,None,member,None)


@app.put("/api/users/{uid}")
def edit_user(uid:str,member:accounts.Member,revision:int=Query(ge=1,le=2147483647),key=Depends(admin)):
    return accounts.save(DB,uid,member,revision)


@app.delete("/api/users/{uid}")
def delete_user(uid:str,revision:int=Query(ge=1,le=2147483647),key=Depends(admin)):
    return accounts.remove(DB,uid,revision)


@app.put("/api/links/{pair}")
def configure(pair:str,enabled:bool,key=Depends(admin)):
    if pair not in PAIRS:
        raise HTTPException(404)
    with closing(sqlite3.connect(DB)) as db,db:
        db.execute("INSERT OR IGNORE INTO links VALUES(?)" if enabled else "DELETE FROM links WHERE pair=?",(pair,))
    return {}


class Diagnostic(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    delivery: bool=False
    confirm: str=Field(default="",max_length=32)


@app.post("/api/links/{pair}/diagnose")
async def diagnose(pair:str,body:Diagnostic,key=Depends(admin)):
    if pair not in PAIRS or pair.startswith("cms:"):
        raise HTTPException(404)
    if body.delivery and (pair not in {"forms:crm","desk:crm","forms:analytics"} or body.confirm!=pair):
        raise HTTPException(400,"Подтвердите тест для выбранной пары")
    if (await agent_request("status")).get("version")!=VERSION:
        raise HTTPException(409,"Нужен запущенный агент той же версии, что и Hub")
    result=await agent_request("diagnose",pair=pair,delivery=body.delivery)
    return dict(code=result["code"],receipt=result.get("receipt",""),at=int(time.time()))


@app.post("/api/refresh")
async def force(key=Depends(admin)):
    if not lock.locked():
        await refresh()
    return {}


@app.post("/api/alerts/read/{through}")
def mark_read(through:int,key=Depends(admin)):
    with closing(sqlite3.connect(DB)) as db,db:
        db.execute("UPDATE alerts SET seen=1 WHERE id<=?",(max(0,min(through,2**63-1)),))
    return {}


@app.get("/api/dashboard")
async def dashboard(tasks:BackgroundTasks,key=Depends(admin)):
    agent=await agent_request("status")
    reports=read_reports()
    with closing(sqlite3.connect(DB)) as db,db:
        messages=collect(db,agent,reports)
        db.row_factory=sqlite3.Row
        history=list(map(dict,db.execute("SELECT * FROM history ORDER BY rowid DESC LIMIT 50")))
        changes=list(map(dict,db.execute("SELECT * FROM link_history ORDER BY id DESC")))
        links=[row[0] for row in db.execute("SELECT pair FROM links")]
        alerts=list(map(dict,db.execute("SELECT * FROM alerts ORDER BY id DESC")))
    if messages and agent.get("desktop"):
        tasks.add_task(send_desktop,messages)
    return dict(**states,history=history,changes=changes,pairs=PAIRS,links=links,reports=reports,version=VERSION,
                agent=agent,alerts=alerts)


SESSION=ROOT/".agent"/"run"/"session.json"


async def agent_request(op,**kwargs):
    try:
        session=json.loads(SESSION.read_text())
        context=ssl.create_default_context(cadata=session["cert"])
        stream=asyncio.open_connection("127.0.0.1",session["port"],ssl=context,limit=524288)
        reader,writer=await asyncio.wait_for(stream,3)
        try:
            writer.write(json.dumps(dict(op=op,token=session["token"],**kwargs)).encode()+b"\n")
            await writer.drain()
            res=json.loads(await asyncio.wait_for(reader.readline(),40 if op=="hubcheck" else 27 if op in ("fleet","binding","metrics","logs","backups","diagnose","pairings","notify") else 3))
        finally:
            writer.close()
    except (OSError,ValueError,KeyError,TypeError,asyncio.TimeoutError):
        if op=="status":
            return dict(connected=False,jobs=[],projects={})
        raise HTTPException(503,"Агент недоступен. Запустите python3 bridge.py на хосте.")
    if op=="status" and ("error" in res or not isinstance(res.get("jobs"),list)):
        return dict(connected=False,jobs=[],projects={})
    if "error" in res:
        raise HTTPException(409,res["error"])
    return dict(connected=True,**res)



class NotifyChange(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    revision:str=Field(pattern="^[a-f0-9]{64}$")
    action:str=Field(pattern="^(rule|source|retry)$")
    id:int=Field(gt=0,lt=2**63)
    enabled:bool
    target:int=Field(default=0,ge=0,lt=2**63)
    event:str=Field(default="*",pattern="^([a-z0-9][a-z0-9._-]{0,62}|[*])$")
    confirm:bool


@app.get("/api/notify/overview")
async def route_summary(key=Depends(admin)):
    await require_pairing_agent()
    return await agent_request("notify",action="overview")


@app.get("/api/notify/routes/{pid}")
async def route_detail(pid:str,before:int=Query(0,ge=0,lt=2**63),failed:bool=False,key=Depends(admin)):
    if pid+":notify" not in PAIRS:
        raise HTTPException(404)
    await require_pairing_agent()
    return await agent_request("notify",action="review",product=pid,before=before,failed=failed)


@app.post("/api/notify/routes/{pid}")
async def route_change(pid:str,data:NotifyChange,request:Request,key=Depends(admin)):
    if pid+":notify" not in PAIRS:
        raise HTTPException(404)
    if not data.confirm or request.headers.get("origin")!=accounts.origin():
        raise HTTPException(403,"Подтвердите изменение в Hub")
    await require_pairing_agent()
    return await agent_request("notify",action="change",product=pid,change=data.model_dump())


class NotifyPlan(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    product:str=Field(pattern="^(desk|monitor|flow|crm)$")
    revision:str=Field(pattern="^[a-f0-9]{64}$")
    source:int=Field(default=0,ge=0,lt=2**63)
    targets:list[int]=Field(min_length=1,max_length=12)
    events:list[str]=Field(min_length=1,max_length=4)


class NotifyTest(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    target:int=Field(gt=0,lt=2**63)
    revision:str=Field(pattern="^[a-f0-9]{64}$")
    confirm:bool


@app.get("/api/notify")
async def notify_catalog(key=Depends(admin)):
    await require_pairing_agent()
    return await agent_request("notify",action="list")


@app.post("/api/notify")
async def notify_apply(data:NotifyPlan,request:Request,key=Depends(admin)):
    if request.headers.get("origin")!=accounts.origin():
        raise HTTPException(403,"Откройте Hub по адресу "+accounts.origin())
    await require_pairing_agent()
    return await agent_request("notify",action="apply",plan=data.model_dump())


@app.post("/api/notify/test")
async def notify_test(data:NotifyTest,request:Request,key=Depends(admin)):
    if not data.confirm or request.headers.get("origin")!=accounts.origin():
        raise HTTPException(403,"Подтвердите тест в Hub")
    await require_pairing_agent()
    return await agent_request("notify",action="test",targets=[data.target],revision=data.revision)


@app.get("/api/notify/test/{jid}")
async def notify_test_status(jid:int,key=Depends(admin)):
    return await agent_request("notify",action="status",job=jid)

class Pairing(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    products:list[str]=Field(min_length=1,max_length=9)
    enable:bool


async def require_pairing_agent():
    if (await agent_request("status")).get("version")!=VERSION:
        raise HTTPException(409,"Запустите локальный агент той же версии, что и Hub")


@app.get("/api/agent/pairings")
async def pairing_states(key=Depends(admin)):
    await require_pairing_agent()
    result=await agent_request("pairings")
    for pid,state in result["states"].items():
        if state=="off" and not target(pid):
            result["states"][pid]="address"
    return result


@app.post("/api/agent/pairings")
async def change_pairing(data:Pairing,request:Request,key=Depends(admin)):
    if request.headers.get("origin")!=accounts.origin():
        raise HTTPException(403,"Откройте Hub по адресу "+accounts.origin())
    if (len(set(data.products))!=len(data.products) or
            any(p not in PORTS or p=="cms" or data.enable and not target(p) for p in data.products)):
        raise HTTPException(400,"Проверьте список приложений и их адреса")
    await require_pairing_agent()
    return await agent_request("pair",**data.model_dump())


class BindingChange(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    revision:str=Field(pattern="^[a-f0-9]{64}$")
    change:str=Field(pattern="^(enable|disable|rotate)$")
    org:str=Field(default="",pattern="^([a-f0-9-]{36})?$")


@app.get("/api/agent/bindings/{route}")
@app.put("/api/agent/bindings/{route}")
async def binding(route:str,request:Request,data:BindingChange|None=None,key=Depends(admin)):
    if route not in ("crm:docs","flow:forms","flow:notify","flow:portal","flow:crm"):
        raise HTTPException(404)
    if request.method=="PUT":
        if request.headers.get("origin")!=accounts.origin():
            raise HTTPException(403,"Откройте Hub по адресу "+accounts.origin())
        if not data:
            raise HTTPException(422)
    await require_pairing_agent()
    if request.method=="GET":
        return await agent_request("binding",route=route)
    return await agent_request("rekey",route=route,**data.model_dump())


class SettingsChange(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    revision:str=Field(pattern="^[a-f0-9]{64}$")
    changes:dict[str,str]=Field(min_length=1,max_length=4)


@app.get("/api/agent/settings/{pid}")
async def app_settings(pid:str,key=Depends(admin)):
    if pid not in PORTS or pid=="cms":
        raise HTTPException(404)
    await require_pairing_agent()
    return await agent_request("settings",product=pid)


@app.put("/api/agent/settings/{pid}")
async def save_settings(pid:str,data:SettingsChange,request:Request,key=Depends(admin)):
    if pid not in PORTS or pid=="cms":
        raise HTTPException(404)
    if request.headers.get("origin")!=accounts.origin():
        raise HTTPException(403,"Откройте Hub по адресу "+accounts.origin())
    if any(len(k)>40 or len(v)>200 for k,v in data.changes.items()):
        raise HTTPException(400,"Проверьте значения полей")
    await require_pairing_agent()
    return await agent_request("configure",product=pid,**data.model_dump())


class TransferPlan(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    items:dict[str,list[str]]=Field(max_length=9)
    links:list[str]=Field(max_length=24)
    password:str=Field(min_length=12,max_length=128)
    key:str=Field(pattern="^([a-f0-9]{32})?$")


class TransferChunk(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    key:str=Field(pattern="^([a-f0-9]{32})?$")
    offset:int=Field(ge=0,le=268435456)
    data:str|None=Field(max_length=262144)


@app.post("/api/agent/transfer/chunk")
async def transfer_chunk(data:TransferChunk,request:Request,key=Depends(admin)):
    if request.headers.get("origin")!=accounts.origin():
        raise HTTPException(403,"Откройте Hub по адресу "+accounts.origin())
    return await agent_request("chunk",**data.model_dump())


@app.post("/api/agent/transfer")
async def transfer_plan(data:TransferPlan,request:Request,key=Depends(admin)):
    if request.headers.get("origin")!=accounts.origin():
        raise HTTPException(403,"Откройте Hub по адресу "+accounts.origin())
    if (bool(data.items)==bool(data.key) or any(
        p not in PORTS or p=="cms" or len(pair) not in (0,2) or any(len(v)>64 for v in pair)
        for p,pair in data.items.items()) or any(
        pair not in PAIRS or not set(pair.split(":"))<=data.items.keys() for pair in data.links)):
        raise HTTPException(400,"Проверьте набор и связи.")
    await require_pairing_agent()
    return await agent_request("transfer",**data.model_dump())


class CutoverPlan(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    confirmation:int=Field(gt=0)
    products:list[str]=Field(min_length=1,max_length=9)
    ack:str=Field(pattern="^REPLACE$")


@app.post("/api/agent/cutover")
async def cutover_plan(data:CutoverPlan,request:Request,key=Depends(admin)):
    if request.headers.get("origin")!=accounts.origin():
        raise HTTPException(403,"Откройте Hub по адресу "+accounts.origin())
    if any(p not in PORTS or p=="cms" for p in data.products):
        raise HTTPException(400,"Проверьте список приложений.")
    await require_pairing_agent()
    with closing(sqlite3.connect(DB)) as db:
        links=[p for p, in db.execute("SELECT pair FROM links") if p in PAIRS]
    return await agent_request("cutover",links=links,**data.model_dump())


class RecoveryPlan(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    items:dict[str,list[str]]=Field(max_length=9)
    confirmation:int=Field(ge=0)


@app.post("/api/agent/recovery")
async def recover_set(data:RecoveryPlan,request:Request,key=Depends(admin)):
    if request.headers.get("origin")!=accounts.origin():
        raise HTTPException(403,"Откройте Hub по адресу "+accounts.origin())
    if (bool(data.items)==bool(data.confirmation) or any(
        p not in PORTS or p=="cms" or len(pair)!=2 or any(len(v)>64 for v in pair)
        for p,pair in data.items.items())):
        raise HTTPException(400,"Проверьте набор копий.")
    await require_pairing_agent()
    return await agent_request("recovery",**data.model_dump())


class FleetPlan(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    mode:str=Field(pattern="^(start|stop|restart|check|update)$")
    items:dict[str,str]=Field(min_length=1,max_length=9)
    service:str=Field(default="",pattern="^[a-z]{0,16}$")


@app.get("/api/agent/fleet")
async def fleet_status(key=Depends(admin)):
    await require_pairing_agent()
    return await agent_request("fleet")


@app.post("/api/agent/fleet")
async def manage_apps(data:FleetPlan,request:Request,key=Depends(admin)):
    if request.headers.get("origin")!=accounts.origin():
        raise HTTPException(403,"Откройте Hub по адресу "+accounts.origin())
    if (any(pid not in PORTS or pid=="cms" or len(value)>81 for pid,value in data.items.items())
            or data.mode not in ("check","update") and len(data.items)!=1
            or data.service and data.mode!="restart"):
        raise HTTPException(400,"Проверьте выбор приложений.")
    await require_pairing_agent()
    return await agent_request("manage",plan=data.model_dump())


class HubUpgrade(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    approval:str=Field(default="",pattern="^([a-f0-9]{40}:[a-f0-9]{40})?$")


@app.post("/api/agent/hub-update")
async def hub_upgrade(data:HubUpgrade,request:Request,key=Depends(admin)):
    if request.headers.get("origin")!=accounts.origin():
        raise HTTPException(403,"Откройте Hub по адресу "+accounts.origin())
    await require_pairing_agent()
    if not data.approval:
        return await agent_request("hubcheck")
    return await agent_request("hubupdate",approval=data.approval)


class InstallPlan(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    install:list[str]=Field(max_length=9)
    links:list[str]=Field(max_length=10)
    verify:list[str]=Field(default_factory=list,max_length=9)
    follow:list[str]=Field(default_factory=list,max_length=9)
    desktop:list[str]=Field(default_factory=list,max_length=1)
    sso:list[str]=Field(max_length=9)


@app.post("/api/agent/wizard")
async def install_plan(data:InstallPlan,request:Request,key=Depends(admin)):
    if request.headers.get("origin")!=accounts.origin():
        raise HTTPException(403,"Откройте Hub по адресу "+accounts.origin())
    plan=data.model_dump()
    if (not any(plan.values()) or any(len(set(v))!=len(v) for v in plan.values())
        or any(p not in PORTS or p=="cms" for p in data.install+data.sso+data.verify)
        or any(v not in ("enable","disable") for v in data.desktop)
        or any(link not in {"crm:docs","flow:crm","portal:crm","desk:crm","forms:analytics",
            "flow:notify","desk:notify","monitor:notify","crm:notify"} or not set(link.split(":"))<=set(data.verify) for link in data.follow)
        or any(not target(p) for p in data.sso)
        or any(link not in {"portal:desk","portal:docs","docs:forms","docs:crm","forms:crm",
            "flow:forms","flow:portal","flow:notify","flow:desk","monitor:desk"} for link in data.links)):
        raise HTTPException(400,"Проверьте приложения и связи")
    await require_pairing_agent()
    return await agent_request("wizard",plan=plan)


class Operation(BaseModel):
    model_config=ConfigDict(extra="forbid")
    action: str = Field(pattern=r"^(install|backup|check|update|connect)$")
    product: str = Field(pattern=r"^(crm|docs|desk|forms|portal|analytics|monitor|flow|notify)$")
    target: str = Field(default="",max_length=16)
    secret: str = Field(default="",max_length=68)
    approval: str = Field(default="",max_length=129)


class Preference(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    enabled: bool


class Product(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    product: str = Field(pattern=r"^(crm|docs|desk|forms|portal|analytics|monitor|flow|notify)$")


class Schedule(Product,Preference):
    action: str = Field(pattern=r"^(backup|check)$")
    day: int = Field(ge=-1,le=6)
    clock: str = Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")


class Retention(Product,Preference):
    keep: int = Field(ge=2,le=365)
    days: int = Field(ge=1,le=3650)


class Pin(Product,Preference):
    name: str = Field(pattern=r"^[a-z]+-[0-9]{8}-[0-9]{6}-[a-f0-9]{8}(\.dump)?$",max_length=64)


class Archive(Product):
    action: str = Field(pattern=r"^(verify|restore|trial|clean)$")
    subject: str = Field(pattern=r"^[a-z0-9-]+(\.dump)?$",max_length=64)
    confirm: bool


class Reserve(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    reserve: int = Field(ge=1,le=1024)


@app.get("/api/agent/backups/{product}")
async def backups(product:str,offset:int=Query(default=0,ge=0,le=10000000),key=Depends(admin)):
    if product not in PORTS or product=="cms":
        raise HTTPException(404)
    return await agent_request("backups",product=product,offset=offset)


@app.put("/api/agent/retention")
async def retention(data:Retention,key=Depends(admin)):
    return await agent_request("retention",**data.model_dump())


@app.put("/api/agent/pin")
async def pin(data:Pin,key=Depends(admin)):
    return await agent_request("pin",**data.model_dump())


@app.put("/api/agent/reserve")
async def reserve(data:Reserve,key=Depends(admin)):
    return await agent_request("reserve",**data.model_dump())


@app.post("/api/agent/archive")
async def archive(data:Archive,key=Depends(admin)):
    if data.confirm!=(data.action!="verify"):
        raise HTTPException(400,"Проверьте подтверждение операции")
    return await agent_request("archive",**data.model_dump())


@app.put("/api/agent/schedule")
async def schedule(data:Schedule,key=Depends(admin)):
    return await agent_request("schedule",**data.model_dump())


@app.put("/api/agent/desktop")
async def desktop(data:Preference,key=Depends(admin)):
    return await agent_request("desktop",**data.model_dump())


@app.get("/api/agent")
async def agent_status(key=Depends(admin)):
    return await agent_request("status")


@app.post("/api/agent")
async def start(data:Operation,key=Depends(admin)):
    if data.action in ("update","connect") and (await agent_request("status")).get("version")!=VERSION:
        raise HTTPException(409,"Перезапустите агент той же версии, что и Hub")
    if data.action=="connect" and data.product+":"+data.target not in PAIRS:
        raise HTTPException(400,"Неизвестная связь")
    return await agent_request("start",**data.model_dump(exclude=set() if data.action=="update" else {"approval"}))


@app.get("/api/agent/metrics")
async def metrics(key=Depends(admin)):
    return await agent_request("metrics")


@app.get("/api/agent/logs/{product}/{service}")
async def logs(product:str,service:str,key=Depends(admin)):
    if product not in PORTS or not re.fullmatch("[a-z]{2,16}",service):
        raise HTTPException(404)
    return await agent_request("logs",product=product,service=service)


if __name__=="__main__":
    uvicorn.run(app,host="127.0.0.1",port=int(os.getenv("HUB_PORT","8140")),access_log=False)
