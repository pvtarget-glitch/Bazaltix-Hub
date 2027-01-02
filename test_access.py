import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import jwt
from fastapi.testclient import TestClient

import agent
import main
import pair


class Access(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))/"Bazaltix-Hub"
        self.root.mkdir()
        self.enterContext(patch.object(agent,"ROOT",self.root))

    def test_isolation_and_revocation(self):
        pw = secrets.token_hex(18)
        origin = "http://127.0.0.1:8140"
        secret = secrets.token_hex(32)
        self.enterContext(patch.multiple(main, DB=self.root/"db",PASSWORD=pw))
        self.enterContext(patch.dict(os.environ,HUB_ORIGIN=origin,SSO_DESK_KEY=secret))
        self.enterContext(patch.object(main,"target",return_value="http://127.0.0.1:8110"))
        self.enterContext(patch.object(main,"refresh"))
        c = self.enterContext(TestClient(main.app))

        def auth(name,password):
            result = c.post("/api/login",json=dict(username=name,password=password)).raise_for_status()
            return {"Authorization":"Bearer "+result.json()["token"],"Origin":origin}
        owner = auth("admin",pw)
        user = dict(username="tester",password=secrets.token_hex(16),grants={"desk":"staff"})
        uid = c.post("/api/users",headers=owner,json=user).raise_for_status().json()["id"]
        member = auth("tester",user["password"])
        for path in ["users","dashboard","agent","agent/backups/desk","agent/pairings"]:
            response = c.get("/api/"+path,headers=member)
            self.assertEqual(response.status_code,403)
        route="/api/agent/bindings/crm:docs"
        change=dict(revision="a"*64,change="enable")
        self.assertEqual(c.get(route,headers=member).status_code,403)
        self.assertEqual(c.put(route,headers=member,json=change).status_code,403)
        self.assertEqual(c.put(route,headers={**owner,"Origin":"null"},json=change).status_code,403)
        self.assertEqual(c.put(route,headers=owner,json={**change,"secret":"no"}).status_code,422)
        update=dict(revision="a"*64,changes={"RESPONSE_HOURS":"8"})
        self.assertEqual(c.get("/api/agent/settings/desk",headers=member).status_code,403)
        self.assertEqual(c.put("/api/agent/settings/desk",headers=member,json=update).status_code,403)
        self.assertEqual(c.put("/api/agent/settings/desk",headers={**owner,"Origin":"null"},json=update).status_code,403)
        export="/api/agent/transfer"
        request=dict(items={"forms":[]},links=[],password="test-archive-password",key="")
        self.assertEqual(c.post(export,headers=member,json=request).status_code,403)
        self.assertEqual(c.post(export,headers={**owner,"Origin":"null"},json=request).status_code,403)
        self.assertEqual(c.post(export,headers=owner,json=dict(request,links=["forms:crm"])).status_code,400)
        self.assertEqual(c.post(export+"/chunk",headers=member,json=dict(key="",offset=0,data="YQ==")).status_code,403)
        switch="/api/agent/cutover"
        action=dict(confirmation=1,products=["forms"],ack="REPLACE")
        self.assertEqual(c.post(switch,headers=member,json=action).status_code,403)
        self.assertEqual(c.post(switch,headers={**owner,"Origin":"null"},json=action).status_code,403)
        self.assertEqual(c.post(switch,headers=owner,json=dict(action,ack="")).status_code,422)
        self.assertEqual(c.post(switch,headers=owner,json=dict(action,products=["cms"])).status_code,400)
        recovery="/api/agent/recovery"
        confirm=dict(items={},confirmation=1)
        self.assertEqual(c.post(recovery,headers=member,json=confirm).status_code,403)
        self.assertEqual(c.post(recovery,headers={**owner,"Origin":"null"},json=confirm).status_code,403)
        self.assertEqual(c.post(recovery,headers=owner,json=dict(items={},confirmation=0)).status_code,400)
        self.assertEqual(c.post(recovery,headers=owner,json=dict(items={"forms":["x","y"]},confirmation=1)).status_code,400)
        fleet="/api/agent/fleet"
        check=dict(mode="check",items={"forms":""})
        self.assertEqual(c.get(fleet,headers=member).status_code,403)
        self.assertEqual(c.post(fleet,headers=member,json=check).status_code,403)
        self.assertEqual(c.post(fleet,headers={**owner,"Origin":"null"},json=check).status_code,403)
        self.assertEqual(c.post(fleet,headers=owner,json=dict(check,items={"cms":""})).status_code,400)
        endpoint="/api/agent/hub-update"
        self.assertEqual(c.post(endpoint,headers=member,json={}).status_code,403)
        self.assertEqual(c.post(endpoint,headers={**owner,"Origin":"null"},json={}).status_code,403)
        self.assertEqual(c.post(endpoint,headers=owner,json={"approval":"other"}).status_code,422)
        plan=dict(install=["docs"],links=[],sso=[])
        self.assertEqual(c.post("/api/agent/wizard",headers=member,json=plan).status_code,403)
        self.assertEqual(c.post("/api/agent/wizard",headers={**owner,"Origin":"null"},json=plan).status_code,403)
        self.assertEqual(c.post("/api/agent/wizard",headers=owner,json={**plan,"install":["cms"]}).status_code,400)
        change=dict(products=["desk"],enable=True)
        self.assertEqual(c.post("/api/agent/pairings",headers=member,json=change).status_code,403)
        self.assertEqual(c.post("/api/agent/pairings",headers={**owner,"Origin":"null"},json=change).status_code,403)
        for ids in [["cms"],["desk","desk"],["../desk"]]:
            self.assertEqual(c.post("/api/agent/pairings",headers=owner,json=dict(products=ids,enable=True)).status_code,400)
        self.assertEqual(c.post("/api/users",headers=member,json=user).status_code,403)
        self.assertEqual(c.post("/api/sso/forms",headers=member).status_code,403)
        self.assertEqual(c.post("/api/sso/desk",headers={**member,"Origin":"null"}).status_code,403)
        ticket = c.post("/api/sso/desk",headers=member).raise_for_status().json()["ticket"]
        claims = jwt.decode(ticket,secret,algorithms=["HS256"],issuer=origin,audience="bazaltix:desk")
        self.assertEqual((claims["account"],claims["exp"]-claims["iat"]),("staff",30))
        self.assertNotIn(user["password"],c.get("/api/users",headers=owner).text)
        path = "/api/users/"+uid+"?revision=1"
        user.update(enabled=False,password="")
        c.put(path,headers=owner,json=user).raise_for_status()
        self.assertEqual(c.put(path,headers=owner,json=user).status_code,409)
        self.assertEqual(c.get("/api/me",headers=member).status_code,401)
        self.assertEqual(c.delete("/api/users/admin?revision=1",headers=owner).status_code,400)
        c.delete("/api/users/"+uid+"?revision=2",headers=owner).raise_for_status()

    def test_pairing(self):
        env = self.root/".env"
        env.write_text("HUB_PORT=8181\n")
        for app in ("Docs","Desk"):
            folder = self.root.parent/("Bazaltix-"+app)
            folder.mkdir()
            (folder/"compose.yaml").write_text("BAZALTIX_HUB_KEY")
            (folder/"setup.sh").touch()
            (folder/".env").write_text("KEEP=value\n")
        pair.configure("enable",["all"])
        before = env.read_text()
        self.assertNotEqual(pair.get(before,"SSO_DOCS_KEY"),pair.get(before,"SSO_DESK_KEY"))
        self.assertEqual(env.stat().st_mode & 0o777,0o600)
        desk = self.root.parent/"Bazaltix-Desk"/".env"
        self.assertIn("http://127.0.0.1:8181",desk.read_text())
        pair.configure("enable",["all"])
        self.assertEqual(env.read_text(),before)
        pair.configure("disable",["desk"])
        self.assertEqual(desk.read_text(),"KEEP=value\n")
        desk.write_text("BAZALTIX_HUB_KEY=conflict\n")
        with self.assertRaises(ValueError):
            pair.configure("enable",["all"])
