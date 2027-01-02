import hashlib
import json
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import agent
import automation
import bridge
import compatibility
import main
import vault
import recovery
import transfer
import subprocess
import base64


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.base=self.home/"copies"
        self.base.mkdir()
        root=self.home/"Bazaltix-Hub"
        root.mkdir()
        self.enterContext(patch.multiple(agent,ROOT=root,BACKUPS=self.base))
        self.store=agent.storage()
        self.enterContext(patch.multiple(bridge,ROOT=root,JOBS=[],STORE=automation.Store(root/".agent"/"jobs.db")))
        self.enterContext(patch.object(vault.shutil,"disk_usage",return_value=type("Disk",(),{"total":32*vault.GIB,"free":6*vault.GIB})()))

    def make(self, i, age=60, tracked=True, pid="forms"):
        path=self.base/f"{pid}-20260402-113210-{i:08x}"
        payload=path/"payload"
        (payload/"data").mkdir(parents=True)
        (payload/".env").write_text("PRIVATE_PASSWORD=hidden-value")
        with closing(sqlite3.connect(payload/"data"/agent.DBS[pid])) as db:
            db.execute("CREATE TABLE "+agent.TABLES[pid]+"(id INTEGER)")
        (path/"manifest.json").write_text(json.dumps({"product":pid,"files":agent.inventory(payload)}))
        if tracked:
            with patch("vault.time.time",return_value=time.time()-age*86400+i):
                self.store.register(pid,path.name,created=True)
        return path

    def dump(self,i):
        path=self.base/f"crm-20260402-110030-{i:08x}.dump"
        path.write_bytes(b"PGDMP"+str(i).encode())
        path.with_suffix(".sha256").write_text(hashlib.sha256(path.read_bytes()).hexdigest()+"  "+path.name+"\n")
        with patch("vault.time.time",return_value=time.time()-60*86400+i):
            self.store.register("crm",path.name,created=True)
        return path

    def test_age_count_pins_old_formats_and_automatic_cleanup(self):
        paths=[self.make(i) for i in range(6)]
        recent=[self.make(i,age=1) for i in range(6,9)]
        legacy=self.make(9,tracked=False)
        agent.archive("forms","verify",legacy.name)
        other=self.make(10,pid="docs")
        self.store.pin("forms",paths[1].name,True)
        (paths[2]/"payload"/".env").write_text("changed")
        self.store.configure("forms",False,2,7)
        self.assertEqual(self.store.prune("forms",agent.verify),0)
        data=self.store.page("forms",0)
        self.assertEqual(data["preview"]["count"],4)
        self.assertNotIn("hidden-value",str(data))
        self.assertNotIn("stamp",data["items"][0])
        self.store.configure("forms",True,2,7)
        self.assertEqual(self.store.prune("forms",agent.verify),4)
        for path in [legacy,other,paths[1],paths[2],*recent]:
            self.assertTrue(path.exists())
        self.assertFalse(paths[0].exists())
        self.assertEqual(self.store.prune("forms",agent.verify),0)

    def test_manual_snapshot_and_keep_floor(self):
        paths=[self.make(i) for i in range(5)]
        self.store.configure("forms",False,2,10)
        before=self.store.page("forms",0)["preview"]
        self.assertEqual(before["count"],3)
        self.store.pin("forms",paths[0].name,True)
        with self.assertRaises(ValueError):
            agent.archive("forms","clean",before["token"])
        self.assertTrue(all(p.exists() for p in paths))
        after=self.store.page("forms",0)["preview"]
        self.assertEqual(agent.archive("forms","clean",after["token"]),{"removed":2})
        self.assertEqual([p.exists() for p in paths],[True,False,False,True,True])

    def test_fails_closed_when_retained_copy_cannot_be_verified(self):
        paths=[self.make(i) for i in range(5)]
        self.store.configure("forms",True,2,1)
        def fail(pid,path):
            if path==paths[3]:
                raise ValueError()
            agent.verify(pid,path)
        with self.assertRaises(ValueError):
            self.store.prune("forms",fail)
        self.assertTrue(all(p.exists() for p in paths))

    def test_recovery_and_mutation(self):
        path=self.make(1,tracked=False)
        with self.assertRaises(ValueError):
            agent.archive("forms","restore",path.name)
        agent.archive("forms","verify",path.name)
        result=agent.archive("forms","restore",path.name)
        dest=self.base/result["directory"]
        agent.verify("forms",dest)
        self.assertNotEqual(path,dest)
        self.assertEqual(self.store.page("forms",0)["count"],1)
        (path/"payload"/".env").write_text("changed")
        for action in ("verify","restore"):
            with self.assertRaises(ValueError):
                agent.archive("forms",action,path.name)
        agent.verify("forms",dest)

    def selection(self):
        return {p:[path.name,vault.inspect(path)[0]] for p,path in
                (("forms",self.make(10)),("desk",self.make(11,pid="desk")))}

    def test_recover_set(self):
        items=self.selection()
        def submit(items,confirmation):
            job=bridge.dispatch(dict(op="recovery",items=items,confirmation=confirmation))["job"]
            bridge.WORKER.join(5)
            self.assertEqual(bridge.JOBS[0]["state"],"done")
            return job["id"]
        checked=submit(items,0)
        self.assertFalse(list(self.base.glob("recovery-*")))
        submit({},checked)
        for step in bridge.JOBS[0]["result"]["steps"]:
            agent.verify(step["product"],self.base/step["directory"])
        self.assertEqual(len(list(self.base.glob("recovery-*"))),2)
        self.assertNotIn("hidden-value",json.dumps(bridge.JOBS))
        self.assertIn("error",bridge.dispatch(dict(op="recovery",items={},confirmation=checked)))

    def test_recovery_preflight(self):
        items=self.selection()
        rows=recovery.prepare(items,0,[])
        self.assertTrue(recovery.run(rows,"verify",lambda _:None))
        job=dict(id=8,state="done",action="recovery",subject="verify",result=dict(steps=rows),finished=time.time())
        for data,key,jobs in [(items,8,[job]),({},7,[job]),({},8,[dict(job,finished=time.time()-1900)]),
                              ({},8,[dict(job,state="error")]),({"forms":items["desk"]},0,[])]:
            with self.assertRaises(ValueError):
                recovery.prepare(data,key,jobs)
        plan=recovery.prepare({},8,[job])
        (self.base/items["desk"][0]/"payload"/".env").write_text("changed")
        self.assertFalse(recovery.run(plan,"restore",lambda _:None))
        self.assertEqual(plan[1]["problem"],"changed")
        self.assertEqual(plan[0]["state"],"skipped")
        self.assertFalse(list(self.base.glob("recovery-*")))

    def test_recovery_space_and_failure(self):
        items=self.selection()
        rows=recovery.prepare(items,0,[])
        with patch.object(vault.Vault,"require_space",side_effect=ValueError()) as check:
            self.assertFalse(recovery.run(rows,"verify",lambda _:None))
            check.assert_called_once_with(sum(row["size"] for row in rows))
        self.assertEqual(rows[0]["problem"],"space")
        rows=recovery.prepare(items,0,[])
        with patch.object(agent,"archive",side_effect=OSError()) as run:
            self.assertFalse(recovery.run(rows,"restore",lambda _:None))
            self.assertEqual(run.call_count,1)
        self.assertEqual([s["state"] for s in rows],["error","skipped"])

    def test_transfer_roundtrip(self):
        items=self.selection()
        crm=self.dump(977)
        items["crm"]=[crm.name,vault.inspect(crm)[0]]
        phrase="temporary-test-phrase"
        bundle=transfer.export(items,["desk:forms"],phrase)
        raw=transfer.file(bundle["key"],".out").read_bytes()
        self.assertNotIn(b"hidden-value",raw)
        self.assertNotIn(phrase.encode(),raw)
        first=transfer.chunk("",0,base64.b64encode(raw[:150]))["key"]
        transfer.chunk(first,150,base64.b64encode(raw[150:]))
        with self.assertRaises(subprocess.CalledProcessError):
            transfer.receive(first,phrase+"-wrong")
        before=set(self.base.iterdir())
        broken=transfer.chunk("",0,base64.b64encode(raw[:-10]))["key"]
        with self.assertRaises((ValueError,subprocess.CalledProcessError)):
            transfer.receive(broken,phrase)
        self.assertEqual(before,set(self.base.iterdir()))
        imported=transfer.receive(first,phrase)
        self.assertEqual(imported["links"],["desk:forms"])
        self.assertEqual(items.keys(),imported["copies"].keys())
        for pid,copy in imported["copies"].items():
            self.assertNotEqual(copy["name"],items[pid][0])
            self.assertTrue((self.base/items[pid][0]).exists())
            dest=self.base/copy["name"]
            self.assertEqual(copy["revision"],vault.inspect(dest)[0])
            if pid=="crm":
                vault.check_dump(dest)
            else:
                agent.verify(pid,dest)
        self.assertFalse(transfer.file(bundle["key"],".out").is_symlink())

    def test_transfer_bounds(self):
        with self.assertRaises(ValueError):
            transfer.chunk("",transfer.LIMIT,"YQ==")
        with self.assertRaises(ValueError):
            transfer.chunk("../",0,None)
        with self.assertRaises(ValueError):
            transfer.export(self.selection(),["forms:analytics"],"temporary-test-phrase")
        with self.assertRaises(ValueError):
            transfer.export({"forms":["bad",""]},[],"temporary-test-phrase")

    def test_links_invalid_names_and_foreign_paths(self):
        path=self.make(1)
        target=self.home/"unchanged"
        target.write_text("unchanged")
        for name in ("/tmp/file","../"+path.name,path.name+"/payload",path.name.replace("forms","docs"),
                     path.name+".dump","",None):
            with self.assertRaises(ValueError):
                self.store.path("forms",name)
        (self.base/"forms-20260202-120000-ffeeffff").symlink_to(path)
        (path/"payload"/"other").symlink_to(target)
        data=self.store.page("forms",0)
        self.assertEqual(data["count"],1)
        self.assertIsNone(data["items"][0]["size"])
        with self.assertRaises(ValueError):
            agent.archive("forms","verify",path.name)
        (path/"payload"/"other").unlink()
        os.link(target,path/"payload"/"other")
        with self.assertRaises(ValueError):
            vault.inspect(path)
        self.assertEqual(target.read_text(),"unchanged")

    def test_crm_pair_cleanup_and_integrity(self):
        dumps=[self.dump(i) for i in range(4)]
        self.store.configure("crm",True,2,10)
        self.assertEqual(self.store.prune("crm",agent.verify),2)
        for i,path in enumerate(dumps):
            self.assertEqual(path.exists(),i>=2)
            self.assertEqual(path.with_suffix(".sha256").exists(),i>=2)
        dumps[-1].write_bytes(b"PGDMPchanged")
        with self.assertRaises(ValueError):
            vault.check_dump(dumps[-1])
        dumps[-2].with_suffix(".sha256").unlink()
        self.assertEqual(self.store.page("crm",0)["preview"]["count"],0)

    def test_trial_rechecks_snapshot_before_and_after(self):
        path=self.make(1)
        file=path/"payload"/".env"
        with patch("rehearsal.run",side_effect=lambda *a:file.write_text("changed")) as run:
            with self.assertRaisesRegex(ValueError,"изменилась"):
                agent.trial("forms",self.home,"b"*40,path)
            with self.assertRaisesRegex(ValueError,"контрольная сумма"):
                agent.trial("forms",self.home,"b"*40,path)
            run.assert_called_once()

    def test_failed_trial_never_merges_or_restarts(self):
        path=self.make(2)
        origin="https://github.com/pvtarget-glitch/Bazaltix-Forms.git"
        with patch("sys.argv",["agent.py","update","forms"]), patch.dict(os.environ,BZ_AGENT_PIPE="0"), \
                patch.object(agent,"call",return_value=origin) as git, \
                patch.object(agent,"check",return_value=("a"*40,"b"*40)), \
                patch.object(agent,"backup",return_value=path), \
                patch("rehearsal.run",side_effect=TimeoutError) as run, self.assertRaises(TimeoutError):
            agent.main()
        git.assert_called_once_with(self.home/"Bazaltix-Forms","git","remote","get-url","origin")
        self.assertEqual(run.call_args.args[1],"b"*40)
        self.assertEqual(json.loads((agent.ROOT/"reports/forms.json").read_text())["trial"]["state"],"error")
        agent.verify("forms",path)

    def test_crm_wizard_uses_isolated_project(self):
        path=self.dump(1)
        folder=self.home/"Bazaltix-CRM"/"scripts"
        folder.mkdir(parents=True)
        (folder/"backup.py").touch()
        origin="https://github.com/pvtarget-glitch/Bazaltix-CRM.git"
        output="Проект crm-copy-0123456789abcdef0123\nprivate details"
        with patch.object(agent,"call",side_effect=[origin,output]) as run:
            result=agent.archive("crm","restore",path.name)
        self.assertEqual(result,dict(project="crm-copy-0123456789abcdef0123"))
        self.assertEqual(run.call_args.args[-2:],("restore",str(path)))
        self.assertNotIn("private",str(result))

    def test_reserve_before_stop(self):
        for value in (0,-1,True,1025):
            with self.assertRaises(ValueError):
                self.store.set_reserve(value)
        self.store.set_reserve(7)
        with patch.object(agent,"call") as command,self.assertRaises(ValueError):
            agent.backup("forms",self.home)
        command.assert_not_called()
        self.assertTrue(self.store.space()["low"])

    def test_legacy_jobs_migration(self):
        dbfile=self.home/"legacy.db"
        with closing(sqlite3.connect(dbfile)) as db:
            db.executescript("""CREATE TABLE jobs(id INTEGER PRIMARY KEY AUTOINCREMENT, product TEXT,
                action TEXT, target TEXT, scheduled INTEGER, started INTEGER, state TEXT, finished INTEGER);
                INSERT INTO jobs VALUES(3,'desk','check','',0,1,'done',2);""")
        store=automation.Store(dbfile)
        self.assertEqual(store.recent()[0]["subject"],"")
        self.assertEqual(store.recent()[0]["result"],{})
        job=store.begin("desk","restore","",100,subject="test")
        job.update(result={"directory":"recovery-desk-test"},state="done",finished=102)
        store.finish(job)
        self.assertEqual(automation.Store(dbfile).recent()[0],job)

    def test_storage_dispatch(self):
        for change in (dict(keep=1),dict(days=0),dict(enabled="true"),dict(product="cms"),dict(path="foo")):
            with self.assertRaises(ValueError):
                bridge.dispatch(dict(dict(op="retention",product="desk",enabled=True,keep=5,days=10),**change))
        for action in ("clean","restore","trial","update","install"):
            with self.assertRaises(ValueError):
                bridge.dispatch(dict(op="archive",action=action,subject="../",product="forms",confirm=False))
        with agent.operation_lock():
            self.assertIn("error",bridge.dispatch(dict(op="reserve",reserve=2)))
        self.assertIn("error",bridge.dispatch(dict(op="archive",action="restore",subject="../",product="forms",confirm=True)))

    def test_authorization_and_limits(self):
        password="demo-password-test"
        with patch.multiple(main,DB=self.home/"test.db",PASSWORD=password,SESSION=self.home/"missing",REPORTS=self.home/"reports"), \
                patch.object(main,"target",return_value=""),TestClient(main.app) as c:
            urls=["/api/agent/"+v for v in ("backups/forms","retention","pin","reserve","archive")]
            for method,url in zip((c.get,c.put,c.put,c.put,c.post),urls):
                self.assertEqual(method(url).status_code,401)
            token=c.post("/api/login",json=dict(password=password)).json()["token"]
            c.headers["Authorization"]="Bearer "+token
            self.assertEqual(c.put(urls[3],json={"reserve":True}).status_code,422)
            self.assertEqual(c.get(urls[0]+"?offset=-1").status_code,422)
            self.assertEqual(c.post(urls[4],json=dict(subject="../",action="restore",product="docs",confirm=True)).status_code,422)
            self.assertEqual(c.post(urls[4],json=dict(subject="invalid",action="clean",product="docs",confirm=False)).status_code,400)
            status=dict(connected=True,projects={},jobs=[],space={"low":True})
            with patch.object(main,"agent_request",return_value=status):
                for _ in range(2):
                    alerts=c.get("/api/dashboard").json()["alerts"]
                    self.assertEqual([a["kind"] for a in alerts],["disk_low"])
                status["space"]["low"]=False
                self.assertEqual(c.get("/api/dashboard").json()["alerts"][0]["kind"],"disk_ok")


class UpgradeTest(unittest.TestCase):
    def test_manifest_and_table_regressions(self):
        src='''VERSION="0.4.0"
def manifest():
    return dict(id="forms",spec="1.0",version=VERSION,api=["forms.v1"],accepts=[],publishes=[])
def initialize():
    db.executescript("CREATE TABLE IF NOT EXISTS forms(id INTEGER);")
'''
        for changed,reason in [(src,""),(src.replace("0.4","0.3"),"version"),
                               (src.replace("0.4","1.4"),"version"),(src.replace("forms.v1","forms.v2"),"api"),
                               (src.replace("INTEGER","TEXT"),"schema"),(src.replace('id="forms"','id="docs"'),"metadata")]:
            result=compatibility.inspect("forms","old","new",lambda _,key:src if key.startswith("old:") else changed)
            self.assertEqual(result["reason"],reason)

    def test_crm_migrations(self):
        def migration(n):
            return "100644 blob "+"a"*40+"\tapps/api/src/database/migrations/"+str(n)+"-Step.ts"
        old=migration(1798000000000)
        for candidate,reason in [(old+"\n"+migration(1799000000000),""),
                                 (old+"\n"+migration(1797000000000),"migrations"),
                                 (old.replace("aaaa","bbbb"),"migrations"),("","migrations")]:
            def git(*args):
                if args[0]=="show":
                    return '{"name":"bazaltix-crm","version":"1.1.0-beta.2"}'
                return old if args[2]=="old" else candidate
            self.assertEqual(compatibility.inspect("crm","old","new",git)["reason"],reason)

    def test_new_commit_requires_review(self):
        with patch("sys.argv",["agent.py","update","forms"]), \
                patch.dict(os.environ,BZ_AGENT_PIPE="1",BZ_APPROVAL="old:previous"), \
                patch.object(agent,"call",return_value="https://github.com/pvtarget-glitch/Bazaltix-Forms.git"), \
                patch.object(agent,"check",return_value=("old","new")),patch.object(agent,"backup") as backup, \
                self.assertRaises(ValueError):
            agent.main()
        backup.assert_not_called()
