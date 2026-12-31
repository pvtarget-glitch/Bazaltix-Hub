"""Loopback-only Bazaltix status panel. No Docker or shell access."""
import asyncio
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
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

VERSION = "0.2.0"
ROOT = Path(__file__).parent
DB = ROOT / "data/hub.sqlite"
REPORTS = ROOT / "reports"
PRODUCTS = json.loads((ROOT/"static/products.json").read_text())
PORTS = dict(crm=8080, cms=None, forms=8090, docs=8100, desk=8110, portal=8120, analytics=8130)
PAIRS = ["forms:analytics","forms:crm","portal:desk","portal:docs","portal:crm",
         "desk:forms","desk:crm","docs:forms","docs:crm","cms:forms","cms:analytics"]
PASSWORD = os.getenv("ADMIN_PASSWORD","")
states = {}
sessions = {}
attempts = deque()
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


async def refresh():
    async with lock:
        async with httpx.AsyncClient(timeout=2,trust_env=False,follow_redirects=False) as client:
            results = await asyncio.gather(*(limited(client,p) for p in PORTS))
        now = int(time.time())
        with closing(sqlite3.connect(DB)) as db, db:
            for row in results:
                pid = row["id"]
                old = db.execute("SELECT status,version,url FROM current WHERE id=?",(pid,)).fetchone()
                new = (row["status"],row["version"],row["url"])
                if old!=new:
                    db.execute("INSERT INTO history VALUES(?,?,?,?,?)",(now,pid,*new))
                    db.execute("INSERT OR REPLACE INTO current VALUES(?,?,?,?)",(pid,*new))
            db.execute("DELETE FROM history WHERE rowid NOT IN (SELECT rowid FROM history ORDER BY rowid DESC LIMIT 500)")
        states.update(time=now,items=results)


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
    with closing(sqlite3.connect(DB)) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS current(id TEXT PRIMARY KEY,status TEXT,version TEXT,url TEXT);
        CREATE TABLE IF NOT EXISTS history(at INTEGER,id TEXT,status TEXT,version TEXT,url TEXT);
        CREATE TABLE IF NOT EXISTS links(pair TEXT PRIMARY KEY);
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


@app.middleware("http")
async def protect(req,call_next):
    res=await call_next(req)
    res.headers["Cache-Control"]="no-store"
    res.headers["Content-Security-Policy"]="default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
    res.headers["Referrer-Policy"]="no-referrer"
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


class Login(BaseModel):
    password: str


@app.post("/api/login")
async def login(data:Login):
    now=time.monotonic()
    while attempts and attempts[0]<now-60:
        attempts.popleft()
    if len(attempts)>=12:
        raise HTTPException(429)
    if not secrets.compare_digest(data.password.encode(),PASSWORD.encode()):
        attempts.append(now)
        raise HTTPException(401)
    for k in list(sessions):
        if sessions[k]<now:
            del sessions[k]
    token=secrets.token_urlsafe(32)
    sessions["Bearer "+token]=now+43200
    return dict(token=token)


async def admin(request:Request):
    key=request.headers.get("authorization")
    if sessions.get(key,0)<=time.monotonic():
        raise HTTPException(401)
    return key


@app.post("/api/logout")
async def logout(key=Depends(admin)):
    sessions.pop(key,None)
    return {}


@app.put("/api/links/{pair}")
def configure(pair:str,enabled:bool,key=Depends(admin)):
    if pair not in PAIRS:
        raise HTTPException(404)
    with closing(sqlite3.connect(DB)) as db,db:
        db.execute("INSERT OR IGNORE INTO links VALUES(?)" if enabled else "DELETE FROM links WHERE pair=?",(pair,))
    return {}


@app.post("/api/refresh")
async def force(key=Depends(admin)):
    if not lock.locked():
        await refresh()
    return {}


@app.get("/api/dashboard")
def dashboard(key=Depends(admin)):
    with closing(sqlite3.connect(DB)) as db:
        db.row_factory=sqlite3.Row
        history=list(map(dict,db.execute("SELECT * FROM history ORDER BY rowid DESC LIMIT 50")))
        links=[row[0] for row in db.execute("SELECT pair FROM links")]
    reports={}
    for pid in PORTS:
        try:
            data=json.loads((REPORTS/(pid+".json")).read_text())
            if isinstance(data,dict):
                reports[pid]=data
        except (ValueError,OSError):
            pass
    return dict(**states,history=history,pairs=PAIRS,links=links,reports=reports,version=VERSION)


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
            res=json.loads(await asyncio.wait_for(reader.readline(),27 if op in ("metrics","logs") else 3))
        finally:
            writer.close()
    except (OSError,ValueError,KeyError,TypeError,asyncio.TimeoutError):
        if op=="status":
            return dict(connected=False,jobs=[],projects={})
        raise HTTPException(503,"Агент недоступен. Запустите python3 bridge.py на хосте.")
    if "error" in res:
        raise HTTPException(409,res["error"])
    return dict(connected=True,**res)


class Operation(BaseModel):
    model_config=ConfigDict(extra="forbid")
    action: str = Field(pattern=r"^(install|backup|check|update|connect)$")
    product: str = Field(pattern=r"^(crm|docs|desk|forms|portal|analytics)$")
    target: str = Field(default="",max_length=16)
    secret: str = Field(default="",max_length=64)


@app.get("/api/agent")
async def agent_status(key=Depends(admin)):
    return await agent_request("status")


@app.post("/api/agent")
async def start(data:Operation,key=Depends(admin)):
    if data.action=="connect" and data.product+":"+data.target not in PAIRS:
        raise HTTPException(400,"Неизвестная связь")
    return await agent_request("start",**data.model_dump())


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
