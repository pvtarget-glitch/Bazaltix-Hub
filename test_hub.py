import asyncio
import json
import secrets
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import agent
import main


class Hub(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.password=secrets.token_hex(18)
        self.enterContext(patch.multiple(main,DB=self.root/"hub.db",REPORTS=self.root/"reports",PASSWORD=self.password))
        self.enterContext(patch.multiple(agent,ROOT=self.root,BACKUPS=self.root/"backups"))

    def test_isolation(self):
        with patch.object(main,"target",return_value=""),TestClient(main.app) as c:
            self.assertEqual(c.get("/api/dashboard").status_code,401)
            self.assertEqual(c.post("/api/refresh").status_code,401)
            token=c.post("/api/login",json=dict(password=self.password)).json()["token"]
            c.headers["Authorization"]="Bearer "+token
            c.post("/api/refresh").raise_for_status()
            c.put("/api/links/forms:analytics?enabled=true").raise_for_status()
            self.assertEqual(c.put("/api/links/other?enabled=true").status_code,404)
            data=c.get("/api/dashboard").json()
            self.assertEqual(data["links"],["forms:analytics"])
            self.assertEqual(len(data["history"]),len(main.PORTS))
            self.assertNotIn(self.password,str(data))
            c.post("/api/logout")
            self.assertEqual(c.get("/api/dashboard").status_code,401)

    def test_status(self):
        data=dict(id="forms",name="Bazaltix Forms",spec="1.0",version="0.4.0",api=["forms.submit.v1"],accepts=[],publishes=[])
        def handle(request):
            if request.url.path=="/api/health":
                return httpx.Response(200,json=dict(status="ok",version="0.4.0",db="ok"))
            return httpx.Response(200,json=data)
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                for pid,expected in [("forms","ok"),("desk","warning"),("crm","partial")]:
                    result=await main.probe(client,pid,"http://localhost")
                    self.assertEqual(result["status"],expected)
                data["version"]="0.3.0"
                self.assertEqual((await main.probe(client,"forms","http://localhost"))["status"],"warning")
        asyncio.run(run())

    def test_targets(self):
        for url in ["file:///etc","http://example.org","https://user:pass@localhost","https://a/b"]:
            with patch.dict("os.environ",{"CMS_URL":url}),self.assertRaises(ValueError):
                main.target("cms")

    def snapshot(self):
        folder=self.root/"test"
        folder.mkdir()
        (folder/".env").write_text("ADMIN_PASSWORD=test")
        def fake(folder,*args,**kwargs):
            if "ps" in args:
                return "a"*64
            if "cp" in args:
                db=sqlite3.connect(Path(args[-1])/"forms.db")
                db.execute("CREATE TABLE forms(id TEXT)")
                db.close()
            return "abc"
        with patch.object(agent,"call",side_effect=fake):
            agent.backup("forms",folder)
        return next(agent.BACKUPS.iterdir())

    def test_backup_restore(self):
        path=self.snapshot()
        out=self.root/"separate"
        agent.recover("forms",path,out)
        self.assertTrue((out/"payload/data/forms.db").exists())
        with self.assertRaises(FileExistsError):
            agent.recover("forms",path,out)
        with self.assertRaises(ValueError):
            agent.verify("docs",path)
        (path/"payload/.env").write_text("modified")
        with self.assertRaises(ValueError):
            agent.verify("forms",path)
        self.assertNotIn("ADMIN_PASSWORD",(self.root/"reports/forms.json").read_text())

    def test_restart_after_copy_failure(self):
        (self.root/".env").write_text("")
        with patch.object(agent,"call",side_effect=["b"*64,"",OSError(),None]) as run:
            with self.assertRaises(OSError):
                agent.backup("forms",self.root)
            self.assertEqual(run.call_args.args[1:3],("docker","start"))

    def test_connect(self):
        (self.root/"compose.docs.yaml").touch()
        env=self.root/".env"
        env.write_text("OTHER=1\nDOCS_URL=\nDESK_NETWORK=custom\n")
        with patch.object(agent,"backup"),patch.object(agent,"call") as call:
            call.side_effect=["",subprocess.CalledProcessError(1,"setup")]
            with self.assertRaises(subprocess.CalledProcessError):
                agent.connect(self.root,"portal","docs")
            self.assertEqual(env.read_text(),"OTHER=1\nDOCS_URL=\nDESK_NETWORK=custom\n")
            call.side_effect=None
            agent.connect(self.root,"portal","docs")
            self.assertIn("DOCS_NETWORK=bazaltix-docs_default",env.read_text())
            with self.assertRaises(ValueError):
                agent.connect(self.root,"portal","docs")

    def test_bad_upgrade_spec(self):
        for spec in ["1.0","2.0"]:
            source=f'''def manifest(): return dict(id="docs",version="0.1.0",spec="{spec}",api=[],accepts=[],publishes=[])
def initialize(): db.executescript("CREATE TABLE IF NOT EXISTS templates(id INTEGER);")'''
            with patch.object(agent,"call",side_effect=["main","","","abc","def","",source,source]):
                if spec=="1.0":
                    self.assertEqual(agent.check("docs",self.root,"url"),("abc","def"))
                else:
                    with self.assertRaises(ValueError):
                        agent.check("docs",self.root,"url")

    def test_redirect_not_followed(self):
        requests=[]
        def redirect(request):
            requests.append(request)
            return httpx.Response(302,headers={"Location":"http://other.invalid"})
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(redirect)) as client:
                self.assertEqual((await main.probe(client,"docs","http://localhost"))["status"],"warning")
                self.assertEqual(len(requests),1)
        asyncio.run(run())
