"""Owner-confirmed activation. One product at a time, no arbitrary host paths."""
import json
import re
import secrets
import subprocess as sp
import tarfile
import tempfile

import agent
import bindings
import compatibility
import fleet
import pair
import recovery
import rehearsal
import routes
import settings
import vault

ROUTES=agent.CONNECTIONS|{"crm:notify","monitor:notify","desk:notify","desk:forms","flow:forms","flow:notify","flow:crm","flow:portal","monitor:desk","flow:desk"}


def prepare(confirmation,products,jobs):
    rows=recovery.prepare({},confirmation,jobs)
    if not isinstance(products,list) or products!=[r["product"] for r in rows]:
        raise ValueError()
    return rows


def sql(cid,query):
    return rehearsal.docker("exec",cid,"psql","-XAt","-v","ON_ERROR_STOP=1","-U","crm","-d","postgres","-c",query).decode().strip()


def rename(cid,source,target):
    # Connect to postgres so neither database is in use by this session.
    sql(cid,f"BEGIN; ALTER DATABASE crm RENAME TO {target}; ALTER DATABASE {source} RENAME TO crm; COMMIT;")


def redis(cid,*args):
    return rehearsal.docker("exec",cid,"redis-cli","-e",*args).decode().strip()


class Switch:
    def __init__(self,row):
        self.row=row
        self.pid=pid=row["product"]
        self.folder=settings.project(pid)
        self.path=agent.storage().path(pid,row["name"])
        self.rows=fleet.inventory()[pid]
        view=fleet.describe(pid,self.rows)
        if not view["ready"]:
            raise ValueError()
        self.revision=view["revision"]
        self.services=["api","web"] if pid=="crm" else [pid]
        self.cid=self.rows[self.services[0]]["cid"]
        self.image=fleet.docker("inspect","--format","{{.Image}}",self.cid)
        if not re.fullmatch("sha256:[a-f0-9]{64}",self.image):
            raise ValueError()
        self.token=secrets.token_hex(10)
        self.pending=False
        self.redis_slot=None
        self.created=False
        if pid=="crm":
            self.db=self.rows["db"]["cid"]
            self.cache=self.rows["redis"]["cid"]
            self.previous="bz_previous_"+self.token
            self.candidate="bz_candidate_"+self.token
        else:
            mounts=json.loads(fleet.docker("inspect","--format","{{json .Mounts}}",self.cid))
            mount,=[m for m in mounts if m["Destination"]=="/app/data"]
            self.volume=mount["Name"]
            if (mount["Type"]!="volume" or not mount["RW"] or
                    not re.fullmatch("bazaltix-"+pid+"_[a-z_]+",self.volume)):
                raise ValueError()
            if fleet.docker("ps","-aq","--no-trunc","--filter","volume="+self.volume)!=self.cid:
                raise ValueError()

    def version(self):
        service=settings.service(self.folder,self.services[0])
        value=bindings.current(service,self.pid,pair.read(self.folder/".env") or "")
        compatibility.version(value)
        return value

    def validate(self):
        stamp,size=vault.inspect(self.path)
        if stamp!=self.row["revision"]:
            raise ValueError()
        agent.storage().require_space(size)
        if self.pid=="crm":
            vault.check_dump(self.path)
        else:
            agent.verify(self.pid,self.path)

    def trial(self):
        self.validate()
        version=self.version()
        info=rehearsal.probe(self.image,self.image[7:],self.pid,self.path,agent.DBS,agent.TABLES)
        if info["version"]!=version:
            raise ValueError()
        if self.pid!="crm":
            source=json.loads((self.path/"manifest.json").read_text()).get("version")
            if source and compatibility.version(source)>compatibility.version(version):
                raise ValueError()
        self.row.update(version=version,changes=info["changes"])

    def stop(self):
        for name in reversed(self.services):
            cid=self.rows[name]["cid"]
            if fleet.docker("inspect","--format","{{.State.Status}}",cid)=="running":
                fleet.docker("stop",cid)
            fleet.wait_for(cid,True)

    def start(self):
        for name in self.services:
            cid=self.rows[name]["cid"]
            fleet.docker("start",cid)
            fleet.wait_for(cid)
        if self.version()!=self.row["version"]:
            raise ValueError()

    def volume_action(self,mode,stream=sp.DEVNULL):
        script=(agent.ROOT/"volume_switch.py").read_text()
        rehearsal.docker("run","--rm","-i","--network=none","--read-only","--cap-drop=ALL",
            "--security-opt=no-new-privileges","--user","10001","--mount",
            "type=volume,source="+self.volume+",target=/live,volume-nocopy",
            self.image,"python","-I","-B","-c",script,self.token,mode,agent.DBS[self.pid],
            stdin=stream,timeout=900)

    def apply(self):
        if self.pid!="crm":
            with tempfile.TemporaryFile(dir=agent.BACKUPS) as stream:
                with tarfile.open(fileobj=stream,mode="w") as archive:
                    for child in (self.path/"payload/data").iterdir():
                        archive.add(child,arcname=child.name)
                self.validate()
                stream.seek(0)
                self.pending=True
                self.volume_action("apply",stream)
            return
        sql(self.db,f"CREATE DATABASE {self.candidate} TEMPLATE template0")
        self.created=True
        with self.path.open("rb") as stream:
            rehearsal.docker("exec","-i",self.db,"pg_restore","-U","crm","-d",self.candidate,
                             "--single-transaction","--no-owner","--no-privileges",stdin=stream,timeout=900)
        self.validate()
        if redis(self.cache,"DBSIZE")!="0":
            slot=next((str(i) for i in range(15,0,-1) if redis(self.cache,"-n",str(i),"DBSIZE")=="0"),None)
            if not slot or redis(self.cache,"SWAPDB","0",slot)!="OK":
                raise ValueError()
            self.redis_slot=slot
            self.row["redis"]=slot
        rename(self.db,self.candidate,self.previous)
        self.row["previous"]=self.previous

    def rollback(self):
        if self.pid!="crm":
            if self.pending:
                self.volume_action("undo")
            return
        if self.created:
            # Resolve a lost response after COMMIT using the database names.
            if sql(self.db,f"SELECT 1 FROM pg_database WHERE datname='{self.previous}'")=="1":
                rename(self.db,self.previous,self.candidate)
                self.row.pop("previous",None)
            sql(self.db,f"DROP DATABASE {self.candidate}")
        if self.redis_slot:
            if redis(self.cache,"SWAPDB","0",self.redis_slot)!="OK":
                raise ValueError()
            self.row.pop("redis",None)

    def activate(self,publish):
        self.row["phase"]="check"
        view=fleet.describe(self.pid,fleet.inventory()[self.pid])
        if view["revision"]!=self.revision:
            raise ValueError()
        self.validate()
        self.row.update(phase="backup",token=self.token)
        publish()
        try:
            self.stop()
            copy=agent.backup(self.pid,self.folder,stopped=self.cid,version=self.row["version"])
            self.row["backup"]=copy.name
            agent.storage().pin(self.pid,copy.name,True)
            self.row["phase"]="switch"
            publish()
            self.validate()
            self.apply()
            self.row["phase"]="health"
            publish()
            self.start()
        except Exception:
            self.row["rollback"]="failed"
            if self.pending or self.created:
                self.stop()
                self.rollback()
            self.start()
            self.row["rollback"]="done"
            raise
        if self.pending:
            try:
                self.volume_action("commit")
            except Exception:
                self.row["cleanup"]=True


def run(rows,publish,probe,links):
    def save():
        publish(rows)
    current=rows[0]
    current["phase"]="check"
    try:
        with agent.operation_lock():
            jobs=[]
            for current in rows:
                current.update(state="running",phase="trial")
                save()
                task=Switch(current)
                task.trial()
                jobs.append(task)
                current.update(state="waiting",phase="ready")
                save()
            for task in jobs:
                current=task.row
                current.update(state="running",phase="check")
                task.activate(save)
                current.update(state="done",phase="online")
                save()
    except Exception:
        current["state"]="error"
        for row in rows:
            if row["state"]=="waiting":
                row["state"]="skipped"
        save()
        return False
    for route in sorted(set(links)&ROUTES):
        owner=next((r for r in rows if r["product"] in route.split(":")),None)
        if owner:
            try:
                if route in ("crm:notify","monitor:notify","desk:notify"):
                    entry=routes.inspect_routes({"action":"overview"})["routes"][route.split(":")[0]]
                    code="configured" if entry["enabled"] and not entry["failed"] else "missing"
                else:
                    code=probe(route,False).get("code","unavailable")
            except Exception:
                code="unavailable"
            owner["checks"]={**owner.get("checks",{}),route:code}
    save()
    return True
