"""Personal, live inbox. Persist preferences and opaque receipts only."""
import asyncio
import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing

import httpx
import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import accounts

LEVELS = {
    "desk": {"ticket": 0, "urgent": 1},
    "forms": {"reply": 0},
    "monitor": {"down": 2, "up": 0, "tls": 1},
    "flow": {"failed": 2, "invalid": 1, "done": 0},
    "notify": {"failed": 2},
    "portal": {"file":0,"message":1,"news":0},
    "docs": {"document":0,"template":0},
    "analytics": {"goal":0,"drop":1,"surge":1},
    "crm": {"order":0,"assignment":1,"booking":1},
    "cms": {"request":1,"integrity":2,"lock":2,"unlock":1,"permissions":1,"modules":0},
}
TECH = {"offline": 2, "disk_low": 2, "error": 2, "interrupted": 2, "missed": 1, "update": 1}


def initialize(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS workspaces(uid TEXT PRIMARY KEY, widgets TEXT NOT NULL);
    CREATE TRIGGER IF NOT EXISTS remove_workspace AFTER DELETE ON members BEGIN
        DELETE FROM workspaces WHERE uid=OLD.id;
    END;
    CREATE TABLE IF NOT EXISTS receipts(uid TEXT, event TEXT, at INTEGER, PRIMARY KEY(uid,event));
    CREATE TABLE IF NOT EXISTS preferences(uid TEXT PRIMARY KEY, muted TEXT, minimum INTEGER);
    CREATE TRIGGER IF NOT EXISTS remove_preferences AFTER DELETE ON members BEGIN
        DELETE FROM receipts WHERE uid=OLD.id;
        DELETE FROM preferences WHERE uid=OLD.id;
    END;
    """)


def normalize(pid, account, item, now):
    if not isinstance(item, dict):
        return
    kind, at, obj, seq = (item.get(k) for k in ("kind","at","obj","id"))
    pattern = r"[a-f0-9]{32}\.[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}" if pid=="forms" else r"[1-9][0-9]{0,17}"
    pattern = {
        "crm":r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}",
        "cms":r"[a-f0-9]{16}" if kind=="request" else "audit",
        "portal":r"[1-9][0-9]{0,17}\.[1-9][0-9]{0,17}",
        "analytics":r"[a-f0-9]{24}",
    }.get(pid,pattern)
    if (type(at)!=int or not now-30*86400 <= at <= now+60 or type(seq)!=int or
            not isinstance(kind,str) or kind not in LEVELS[pid] or
            not isinstance(obj,str) or not re.fullmatch(pattern,obj)):
        return
    key = hashlib.sha256(json.dumps([pid,account,seq,at,obj,kind]).encode()).hexdigest()
    return dict(id=key,pid=pid,kind=kind,obj=obj,at=at,level=LEVELS[pid][kind])


WIDGETS = ["quick","today","tasks","recent","apps"]


class Layout(BaseModel):
    widgets: list[str] = Field(min_length=1,max_length=len(WIDGETS))


def layout(path,uid):
    with closing(sqlite3.connect(path)) as db:
        row=db.execute("SELECT widgets FROM workspaces WHERE uid=?",(uid,)).fetchone()
        return json.loads(row[0]) if row else WIDGETS


def work_item(pid,row):
    if not isinstance(row,dict):
        return
    obj,status,at=row.get("obj"),row.get("status"),row.get("at")
    if type(at)!=int or not 0<at<4102444800 or not isinstance(obj,str):
        return
    if pid=="desk":
        priority=row.get("priority")
        if (row.get("kind")=="task" and re.fullmatch(r"[1-9][0-9]{0,17}",obj)
                and status in ("new","active","waiting") and priority in ("normal","high","urgent")):
            return dict(pid=pid,kind="task",obj=obj,status=status,at=at,priority=priority)
    if pid=="crm" and re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}",obj):
        start,finish,kind=row.get("start"),row.get("finish"),row.get("kind")
        if (status in ("new","active") and kind in ("task","schedule")
                and (kind!="schedule" or start is not None)
                and all(v is None or type(v)==int and 0<v<4102444800 for v in (start,finish))):
            return dict(pid=pid,kind=kind,obj=obj,status=status,at=at,start=start,finish=finish,
                        booking=row.get("booking") is True)


UUID_PATTERN = r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
SEARCH = {
    "crm": (("client","order"),UUID_PATTERN),
    "desk": (("ticket",),r"[1-9][0-9]{0,17}"),
    "docs": (("document",),r"[1-9][0-9]{0,17}"),
    "forms": (("reply",),r"[a-f0-9]{32}\."+UUID_PATTERN),
    "cms": (("request",),r"[a-f0-9]{16}"),
}


class Search(BaseModel):
    query: str = Field(min_length=2,max_length=100)
    source: str = ""


def search_items(pid,rows,limit=12):
    kinds,pattern=SEARCH[pid]
    if not isinstance(rows,list) or len(rows)>limit:
        return None
    results=[]
    for row in rows:
        if not isinstance(row,dict):
            return None
        kind,obj,title=(row.get(k) for k in ("kind","obj","title"))
        if (kind not in kinds or not isinstance(obj,str) or not re.fullmatch(pattern,obj)
                or not isinstance(title,str)):
            return None
        results.append(dict(pid=pid,kind=kind,obj=obj,title=" ".join(title.split())[:120]))
    return results


async def collect(client, pid, user, url, scope="inbox",query=None):
    account = user["grants"][pid]
    now = int(time.time())
    claims = dict(iss=accounts.origin(),aud=f"bazaltix:{scope}:{pid}",sub=user["id"],
                  account=account,iat=now,exp=now+30,jti=secrets.token_hex(24))
    route = {"cms":"/admin?hub=inbox","crm":"/api/auth/hub/inbox"}.get(pid,"/api/hub/inbox")
    if scope=="workspace":
        route="/api/auth/hub/workspace" if pid=="crm" else "/api/hub/workspace"
    if scope=="search":
        route={"crm":"/api/auth/hub/search","cms":"/admin?hub=search"}.get(pid,"/api/hub/search")
    if scope=="client":
        route="/api/auth/hub/client" if pid=="crm" else "/api/hub/client"
    if scope=="readiness":
        route="/api/hub/readiness/"+query
    ticket = jwt.encode(claims,accounts.key(pid),algorithm="HS256")
    try:
        async with client.stream("POST" if scope in ("search","client") else "GET",url+route,
                json={"query":query} if scope=="search" else query if scope=="client" else None,headers={
                "Origin":accounts.origin(),"Authorization":"Bearer "+ticket,"Accept-Encoding":"identity"}) as response:
            if response.status_code!=200:
                return None
            raw=bytearray()
            async for chunk in response.aiter_bytes():
                raw.extend(chunk)
                if len(raw)>32768:
                    return None
        if scope in ("client","readiness"):
            return json.loads(raw)
        if scope=="search":
            return search_items(pid,json.loads(raw)["results"])
        rows=json.loads(raw)["events"]
        if scope=="workspace":
            if isinstance(rows,list) and len(rows)<=60:
                return [item for row in rows if (item:=work_item(pid,row))]
            return None
        if isinstance(rows,list) and len(rows)<=30:
            return [event for row in rows if (event:=normalize(pid,account,row,now))]
    except (httpx.HTTPError,ValueError,TypeError,KeyError,RecursionError):
        return None


class ClientPage(BaseModel):
    client: str = Field(pattern="^"+UUID_PATTERN+"$")
    offset: int = Field(default=0,ge=0,le=100000,multiple_of=10)


def read_card(data,expected):
    if not isinstance(data,dict) or not isinstance(data.get("client"),dict):
        return None
    org,orders,more=data.get("org"),data.get("orders"),data.get("more")
    client=data["client"]
    if (client.get("id")!=expected or not isinstance(client.get("name"),str)
            or not isinstance(org,str) or not re.fullmatch(UUID_PATTERN,org)
            or not isinstance(orders,list) or len(orders)>10 or type(more)!=bool):
        return None
    records={}
    for row in orders:
        if not isinstance(row,dict):
            return None
        oid,title,stage,at,cms=(row.get(k) for k in ("id","title","stage","at","cms"))
        if (not isinstance(oid,str) or not re.fullmatch(UUID_PATTERN,oid) or oid in records
                or not isinstance(title,str) or stage not in ("new","active","done","cancelled")
                or type(at)!=int or not 0<at<4102444800
                or cms is not None and (not isinstance(cms,str) or not re.fullmatch("[a-f0-9]{16}",cms))):
            return None
        records[oid]=dict(id=oid,title=title[:120],stage=stage,at=at,cms=cms,links=[])
    return org,client["name"][:120],records,more


async def related(client,pid,user,url,org,records):
    if pid=="cms":
        # Reuse the read-only request search and accept exact identifiers only.
        links=[]
        for oid,row in records.items():
            if row["cms"]:
                hits=await collect(client,pid,user,url,"search",row["cms"])
                if hits is None:
                    return None
                links.extend((oid,h) for h in hits if h["obj"]==row["cms"])
        return links,False
    body={"orders":list(records)}
    if pid=="docs":
        body["org"]=org
    data=await collect(client,pid,user,url,"client",body)
    if not isinstance(data,dict) or type(data.get("more"))!=bool:
        return None
    items=search_items(pid,data.get("results"),20)
    if items is None:
        return None
    links=[]
    for item,row in zip(items,data["results"]):
        oid=row.get("order")
        if not isinstance(oid,str) or oid not in records:
            return None
        links.append((oid,item))
    return links,data["more"]


class Receipts(BaseModel):
    ids: list[str] = Field(max_length=400)


class Preferences(BaseModel):
    muted: list[str] = Field(max_length=16)
    minimum: int = Field(ge=0,le=2)


def install(app, principal, path, target, products):
    def writable(request:Request):
        if request.headers.get("origin")!=accounts.origin():
            raise HTTPException(403,"Откройте Hub по адресу "+accounts.origin())

    @app.post("/api/workspace/layout",dependencies=[Depends(writable)])
    def customize(body:Layout,user=Depends(principal)):
        keys=set(body.widgets)
        if len(keys)!=len(body.widgets) or not keys.issubset(WIDGETS):
            raise HTTPException(400,"Проверьте список виджетов")
        with closing(sqlite3.connect(path())) as db,db:
            db.execute("BEGIN IMMEDIATE")
            accounts.identity(db,user["id"],user["revision"])
            db.execute("INSERT OR REPLACE INTO workspaces VALUES(?,?)",(user["id"],json.dumps(body.widgets)))
        return {}

    @app.post("/api/client",dependencies=[Depends(writable)])
    async def client_page(body:ClientPage,request:Request,user=Depends(principal)):
        sources={p:target(p) for p in SEARCH if p in user["grants"] and accounts.key(p) and target(p)}
        if "crm" not in sources:
            raise HTTPException(403,"Нужен доступ к CRM")
        async with httpx.AsyncClient(timeout=2,trust_env=False,follow_redirects=False) as client:
            try:
                raw=await asyncio.wait_for(collect(client,"crm",user,sources.pop("crm"),"client",
                                                   {"client":body.client,"offset":body.offset}),3)
            except asyncio.TimeoutError:
                raw=None
            card=read_card(raw,body.client)
            if not card:
                raise HTTPException(503,"Карточка недоступна. Проверьте доступ и версию CRM.")
            org,name,records,more=card
            if await principal(request)!=user:
                raise HTTPException(409,"Права изменились")
            results=await asyncio.gather(*(asyncio.wait_for(related(client,p,user,url,org,records),3)
                                           for p,url in sources.items()),return_exceptions=True) if records else []
        if await principal(request)!=user:
            raise HTTPException(409,"Права изменились")
        unavailable,limited=[],[]
        for pid,result in zip(sources,results):
            if not isinstance(result,tuple):
                unavailable.append(pid)
                continue
            links,extra=result
            if extra:
                limited.append(pid)
            for oid,item in links:
                records[oid]["links"].append(item)
        for row in records.values():
            del row["cms"]
        return dict(name=name,orders=list(records.values()),more=more,sources=list(sources),
                    unavailable=unavailable,limited=limited)

    @app.post("/api/search",dependencies=[Depends(writable)])
    async def search(body:Search,request:Request,user=Depends(principal)):
        query=body.query.strip()
        if len(query)<2 or any(ord(c)<32 for c in query):
            raise HTTPException(400,"Введите от 2 до 100 символов")
        sources=[p for p in SEARCH if p in user["grants"] and accounts.key(p) and target(p)]
        if body.source:
            if body.source not in sources:
                raise HTTPException(403,"Источник недоступен")
            sources=[body.source]
        async with httpx.AsyncClient(timeout=2,trust_env=False,follow_redirects=False) as client:
            results=await asyncio.gather(*(asyncio.wait_for(collect(client,p,user,target(p),"search",query),3)
                                           for p in sources),return_exceptions=True)
        if await principal(request)!=user:
            raise HTTPException(409,"Права изменились")
        return dict(sources=sources,results=[item for rows in results if isinstance(rows,list) for item in rows],
                    unavailable=[p for p,rows in zip(sources,results) if not isinstance(rows,list)])

    @app.get("/api/workspace")
    async def workspace(request:Request,user=Depends(principal)):
        sources=[p for p in ("crm","desk") if p in user["grants"] and accounts.key(p) and target(p)]
        async with httpx.AsyncClient(timeout=2,trust_env=False,follow_redirects=False) as client:
            results=await asyncio.gather(*(asyncio.wait_for(collect(client,p,user,target(p),"workspace"),3)
                                           for p in sources),return_exceptions=True)
        if await principal(request)!=user:
            raise HTTPException(409,"Права изменились")
        return dict(items=[item for rows in results if isinstance(rows,list) for item in rows],
                    unavailable=[p for p,rows in zip(sources,results) if not isinstance(rows,list)])

    @app.get("/api/inbox")
    async def feed(request:Request,user=Depends(principal)):
        uid=user["id"]
        sources=[p for p in LEVELS if p in user["grants"] and accounts.key(p) and target(p)]
        async with httpx.AsyncClient(timeout=2,trust_env=False,follow_redirects=False) as client:
            results=await asyncio.gather(*(asyncio.wait_for(collect(client,p,user,target(p)),3)
                                           for p in sources),return_exceptions=True)
        if await principal(request)!=user:
            raise HTTPException(409,"Права изменились")
        events=[]
        unavailable=[]
        for pid,rows in zip(sources,results):
            if isinstance(rows,list):
                events.extend(rows)
            else:
                unavailable.append(pid)
        with closing(sqlite3.connect(path())) as db:
            prefs=db.execute("SELECT muted,minimum FROM preferences WHERE uid=?",(uid,)).fetchone()
            seen={r[0] for r in db.execute("SELECT event FROM receipts WHERE uid=?",(uid,))}
            for event in events:
                event["seen"]=event["id"] in seen
            if uid=="admin":
                for i,at,pid,kind,read in db.execute("SELECT id,at,product,kind,seen FROM alerts ORDER BY id DESC LIMIT 100"):
                    events.append(dict(id=f"h:{i}",pid=pid,kind=kind,at=at,seen=bool(read),level=TECH.get(kind,0)))
        events.sort(key=lambda e:e["at"],reverse=True)
        return JSONResponse(dict(events=events,sources=sources,unavailable=unavailable,
            muted=json.loads(prefs[0]) if prefs else [],minimum=prefs[1] if prefs else 0),
            headers={"Cache-Control":"no-store"})

    @app.post("/api/inbox/read",dependencies=[Depends(writable)])
    def read(body:Receipts,user=Depends(principal)):
        now=int(time.time())
        uid=user["id"]
        with closing(sqlite3.connect(path())) as db,db:
            db.execute("DELETE FROM receipts WHERE at<?",(now-31*86400,))
            accounts.identity(db,uid,user["revision"])
            for i in set(body.ids):
                if uid=="admin" and re.fullmatch("h:[0-9]{1,18}",i):
                    db.execute("UPDATE alerts SET seen=1 WHERE id=?",(int(i[2:]),))
                elif re.fullmatch("[a-f0-9]{64}",i):
                    db.execute("INSERT OR IGNORE INTO receipts VALUES(?,?,?)",(uid,i,now))
                else:
                    raise HTTPException(400,"Некорректное событие")
        return {}

    @app.post("/api/inbox/preferences",dependencies=[Depends(writable)])
    def save(body:Preferences,user=Depends(principal)):
        if not set(body.muted)<=set(products):
            raise HTTPException(400,"Неизвестный продукт")
        with closing(sqlite3.connect(path())) as db,db:
            db.execute("BEGIN IMMEDIATE")
            accounts.identity(db,user["id"],user["revision"])
            db.execute("INSERT OR REPLACE INTO preferences VALUES(?,?,?)",
                       (user["id"],json.dumps(sorted(set(body.muted))),body.minimum))
        return {}
