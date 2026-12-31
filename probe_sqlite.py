"""Executed by python -c in the candidate image with an isolated writable layer."""
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
from contextlib import closing
from pathlib import Path


def snapshot(path, table):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
            raise ValueError("SQLite integrity")
        schema = dict(db.execute("SELECT name,sql FROM sqlite_master WHERE type='table'"))
        return db.execute('SELECT count(*) FROM "' + table + '"').fetchone()[0],schema


def main():
    filename,table,product = sys.argv[1:]
    path = Path("data")/filename
    path.parent.mkdir(exist_ok=True)
    with path.open("xb") as out:
        shutil.copyfileobj(sys.stdin.buffer,out)
    before,old = snapshot(path,table)
    server = subprocess.Popen([sys.executable,"-m","uvicorn","main:app","--host","127.0.0.1","--port","8077"],
                              env=dict(os.environ,ADMIN_PASSWORD=secrets.token_hex(24)),
                              stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        get = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        for _ in range(200):
            if server.poll() is not None:
                raise RuntimeError("API stopped")
            try:
                with get("http://127.0.0.1:8077/api/health",timeout=2) as res:
                    health = json.load(res)
                break
            except OSError:
                time.sleep(.2)
        else:
            raise TimeoutError("API not ready")
        with get("http://127.0.0.1:8077/.well-known/bazaltix.json",timeout=5) as res:
            manifest = json.load(res)
        if health["status"]!="ok" or manifest["id"]!=product or health["version"]!=manifest["version"]:
            raise ValueError("Unexpected product or version")
    finally:
        server.terminate()
        server.wait(timeout=12)
    after,new = snapshot(path,table)
    if before!=after or not old.keys()<=new.keys():
        raise ValueError("Missing tables or changed record count")
    with closing(sqlite3.connect(path)) as db:
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Foreign key violation")
    print(json.dumps(dict(version=health["version"],changes=sum(old.get(k)!=v for k,v in new.items()))))


if __name__=="__main__":
    main()
