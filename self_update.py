"""Approved fast-forward upgrades from the official main branch."""
import ast
import os
import re
import sqlite3
import subprocess
import tempfile
from contextlib import closing

import agent
import compatibility
import pair
import pairing

ORIGIN="https://github.com/pvtarget-glitch/Bazaltix-Hub"
COMPOSE=("docker","compose","-f","compose.yaml")


def command(*args,timeout=12):
    env={k:v for k,v in os.environ.items() if not k.startswith("COMPOSE_")}
    return pairing.command(agent.ROOT,*args,env=dict(env,GIT_TERMINAL_PROMPT="0"),timeout=timeout)


def clean():
    if (command("git","remote","get-url","origin").removesuffix(".git")!=ORIGIN
            or command("git","branch","--show-current")!="main"
            or command("git","status","--porcelain")):
        raise ValueError()
    return command("git","rev-parse","HEAD")


def version(ref):
    tree=ast.parse(command("git","show",ref+":main.py"))
    return compatibility.literal(tree,"VERSION")


def check():
    head=clean()
    command("git","fetch","--no-tags",ORIGIN+".git","refs/heads/main",timeout=20)
    tip=command("git","rev-parse","FETCH_HEAD")
    command("git","merge-base","--is-ancestor",head,tip)
    old,new=version(head),version(tip)
    if compatibility.version(new)<compatibility.version(old):
        raise ValueError()
    manual=bool(command("git","diff","--name-only",head,tip,"--","compose*.yaml","service.py","setup.sh"))
    return dict(current=old,candidate=new,head=head,tip=tip,manual=manual,
                approval="" if manual or head==tip else head+":"+tip)


def snapshot(job):
    parent=agent.ROOT/".agent"/"updates"
    parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if parent.is_symlink() or parent.stat().st_uid!=os.getuid():
        raise ValueError()
    folder=parent/str(job)
    folder.mkdir(mode=0o700)
    raw=pair.read(agent.ROOT/".env")
    if not raw:
        raise ValueError()
    pair.write(folder/".env",raw)
    script="""import sqlite3,sys
source=sqlite3.connect('file:/app/data/hub.sqlite?mode=ro',uri=True)
copy=sqlite3.connect(':memory:')
source.backup(copy)
sys.stdout.buffer.write(copy.serialize())"""
    db=folder/"hub.sqlite"
    with db.open("xb") as out:
        subprocess.run([*COMPOSE,"exec","-T","hub","python","-c",script],cwd=agent.ROOT,
            check=True,stdout=out,stderr=subprocess.DEVNULL,timeout=60)
    if not db.stat().st_size:
        raise ValueError()
    with closing(sqlite3.connect(db)) as conn:
        if conn.execute("PRAGMA quick_check").fetchall()!=[("ok",)] or not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='current'").fetchone():
            raise ValueError()


def build(tip):
    tag="bazaltix-hub-candidate:"+tip
    with tempfile.TemporaryFile() as archive:
        subprocess.run(["git","archive",tip],cwd=agent.ROOT,stdout=archive,check=True,timeout=60)
        archive.seek(0)
        subprocess.run(["docker","build","-t",tag,"-"],cwd=agent.ROOT,stdin=archive,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=1200)
    return tag


def activate(image, tag, expected):
    command("docker","tag",image,tag)
    command(*COMPOSE,"up","-d","--no-build","--force-recreate","--wait","--wait-timeout","120","hub",timeout=150)
    script="""import json,os,urllib.request
url='http://127.0.0.1:'+os.getenv('HUB_PORT','8140')+'/api/health'
print(json.load(urllib.request.urlopen(url,timeout=4))['version'])"""
    if command(*COMPOSE,"exec","-T","hub","python","-c",script)!=expected:
        raise ValueError()


def apply(job, approval):
    info=check()
    if not approval or info["approval"]!=approval:
        return "changed"
    agent.storage().require_space()
    files,_=pairing.runtime(agent.ROOT,"hub")
    if files!=[agent.ROOT/"compose.yaml"] or any(k.startswith("COMPOSE_") for k in os.environ):
        return "manual"
    cid=command(*COMPOSE,"ps","-q","hub")
    old=command("docker","inspect","--format","{{.Image}}",cid)
    tag=command("docker","inspect","--format","{{.Config.Image}}",cid)
    if not re.fullmatch("sha256:[a-f0-9]{64}",old) or tag not in (agent.ROOT.name.lower()+"-hub",agent.ROOT.name.lower()+"-hub:latest"):
        return "manual"
    candidate=build(info["tip"])
    try:
        if clean()!=info["head"]:
            return "changed"
        snapshot(job)
        try:
            activate(candidate,tag,info["candidate"])
            if clean()!=info["head"]:
                raise ValueError()
            command("git","merge","--ff-only",info["tip"],timeout=60)
        except pairing.ERRORS:
            try:
                activate(old,tag,info["current"])
                return "restored" if clean()==info["head"] else "manual"
            except pairing.ERRORS:
                return "manual"
        return "verified"
    finally:
        try:
            command("docker","image","rm",candidate)
        except pairing.ERRORS:
            pass
