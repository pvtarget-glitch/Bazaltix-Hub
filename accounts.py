"""Local Hub members and explicitly assigned application identities."""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing

import jwt
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr

SINGLE = {"forms", "analytics", "docs", "monitor", "flow", "notify"}
ACCOUNTS = dict(desk=r"[a-z0-9_.-]{1,40}", portal=r"[a-z0-9._@+-]{2,100}",
                crm=r"[^\s@]+@[^\s@]+", cms=r"[a-z0-9_.-]{1,32}")


class Login(BaseModel):
    username: str = Field(default="admin", max_length=40)
    password: SecretStr = Field(max_length=1024)


class Member(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    username: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,39}$")
    password: SecretStr = Field(default=SecretStr(""), max_length=256)
    enabled: bool = True
    grants: dict[str, str] = Field(default_factory=dict, max_length=10)


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS members(
        id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, salt BLOB, verifier BLOB,
        enabled INTEGER NOT NULL, grants TEXT NOT NULL, revision INTEGER NOT NULL)""")
    db.execute("INSERT OR IGNORE INTO members VALUES('admin','admin',NULL,NULL,1,'{}',1)")
    db.execute("""CREATE TABLE IF NOT EXISTS access_events(
        at INTEGER, actor TEXT, event TEXT, target TEXT)""")


def record(db, actor, event, target):
    db.execute("INSERT INTO access_events VALUES(?,?,?,?)",(int(time.time()),actor,event,target))
    db.execute("DELETE FROM access_events WHERE rowid <= last_insert_rowid()-200")


def derive(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=3, maxmem=67108864)


def authenticate(path, data, password):
    name = data.username.strip().lower()
    raw = data.password.get_secret_value()
    with closing(sqlite3.connect(path)) as db:
        row = db.execute("SELECT id,salt,verifier,enabled,revision FROM members WHERE username=?", (name,)).fetchone()
    if name == "admin":
        valid = secrets.compare_digest(raw.encode(),password.encode())
    else:
        expected = row[2] if row else bytes(64)
        valid = secrets.compare_digest(derive(raw,row[1] if row else bytes(16)),expected)
    if not valid or not row or not row[3]:
        return None
    return row[0], row[4]


def public(row):
    return dict(id=row[0],username=row[1],enabled=bool(row[2]),grants=json.loads(row[3]),revision=row[4])


def identity(db, uid, revision):
    row = db.execute("""SELECT id,username,enabled,grants,revision FROM members
                       WHERE id=? AND enabled=1 AND revision=?""",(uid,revision)).fetchone()
    if not row:
        raise HTTPException(401)
    return public(row)


def directory(path):
    with closing(sqlite3.connect(path)) as db:
        users = db.execute("SELECT id,username,enabled,grants,revision FROM members ORDER BY id!='admin',username")
        history = db.execute("SELECT at,actor,event,target FROM access_events ORDER BY rowid DESC LIMIT 25")
        return dict(users=[public(row) for row in users],
                    history=[dict(at=t,actor=a,event=e,target=p) for t,a,e,p in history])


def save(path, uid, member, revision):
    password = member.password.get_secret_value()
    if uid == "admin":
        if member.username!="admin" or not member.enabled or password:
            raise HTTPException(400,"Владелец управляется через .env")
    elif member.username=="admin":
        raise HTTPException(400,"Имя admin зарезервировано")
    if (uid is None or password) and len(password)<12:
        raise HTTPException(400,"Нужно не менее 12 символов в пароле")
    for pid, account in member.grants.items():
        valid = ((pid in SINGLE and account=="admin") or
                 (pid in ACCOUNTS and len(account)<=254 and re.fullmatch(ACCOUNTS[pid],account)))
        if not valid:
            raise HTTPException(400,"Проверьте локальный логин приложения")
    grants = json.dumps(member.grants)
    salt = secrets.token_bytes(16)
    verifier = derive(password,salt) if password else None
    try:
        with closing(sqlite3.connect(path)) as db,db:
            if uid is None:
                uid=secrets.token_hex(16)
                db.execute("INSERT INTO members VALUES(?,?,?,?,?,?,1)",
                           (uid,member.username,salt,verifier,member.enabled,grants))
                event="create"
            else:
                changed=db.execute("""UPDATE members SET username=?, enabled=?, grants=?,
                    revision=revision+1 WHERE id=? AND revision=?""",
                    (member.username,member.enabled,grants,uid,revision))
                if not changed.rowcount:
                    raise HTTPException(409,"Запись изменилась. Обновите список пользователей")
                if verifier:
                    db.execute("UPDATE members SET salt=?,verifier=? WHERE id=?",(salt,verifier,uid))
                event="edit" if member.enabled else "disable"
            record(db,"admin",event,member.username)
    except sqlite3.IntegrityError:
        raise HTTPException(409,"Этот логин уже занят")
    return dict(id=uid)


def remove(path, uid, revision):
    if uid=="admin":
        raise HTTPException(400,"Удаление владельца запрещено")
    with closing(sqlite3.connect(path)) as db,db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT username FROM members WHERE id=? AND revision=?",(uid,revision)).fetchone()
        if not row:
            raise HTTPException(409,"Обновите список пользователей")
        db.execute("DELETE FROM members WHERE id=?",(uid,))
        record(db,"admin","delete",row[0])
    return {}


def origin():
    return os.getenv("HUB_ORIGIN","http://127.0.0.1:"+os.getenv("HUB_PORT","8140")).rstrip("/")


def key(pid):
    value=os.getenv("SSO_"+pid.upper()+"_KEY","")
    return value if re.fullmatch("[a-f0-9]{64}",value) else ""


def ticket(path,user,pid,url,*,editor=False):
    secret=key(pid)
    if pid not in user["grants"] or not url or not secret:
        raise HTTPException(403,"Нет доступа или приложение не подключено")
    now=int(time.time())
    payload=dict(iss=origin(),aud="bazaltix:"+("editor:" if editor else "")+pid,sub=user["id"],account=user["grants"][pid],
                 iat=now,exp=now+30,jti=secrets.token_hex(24))
    with closing(sqlite3.connect(path)) as db,db:
        record(db,user["username"],"ticket",pid)
    route="/admin?hub=1" if pid=="cms" else "/api/auth/hub"
    if editor:
        route="/api/hub/editor"
    return dict(url=url+route,ticket=jwt.encode(payload,secret,algorithm="HS256"))
