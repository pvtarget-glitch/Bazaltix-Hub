import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import uuid

from fastapi.testclient import TestClient
import bridge
import diagnostics as diag
import main


class RouteProbe(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings=self.base/"settings.json"
        self.enterContext(patch.object(diag,"SETTINGS",self.settings))
        self.key="bzk_"+"a"*64
        self.enterContext(patch.dict(os.environ,CRM_URL="http://api:3000",CRM_KEY=self.key))
        self.sample=uuid.uuid4().hex

    def test_scopes_and_receipt(self):
        def request(target,path,key="",event=None):
            if path=="/api/health":
                self.assertFalse(key)
                return dict(status="ok",db="ok")
            self.assertEqual(key,self.key)
            if path=="/api/v1/events/check":
                return dict(service="crm",scopes=["orders:create"])
            self.assertEqual(path,"/api/v1/events/test")
            self.assertEqual(uuid.UUID(event["id"]).version,4)
            self.assertEqual(event["data"]["phone"],"0000000000")
            return dict(service="crm",stored=False,receipt=event["id"])
        with patch.object(diag,"request",side_effect=request) as req:
            self.assertEqual(diag.run("desk:crm",""),"scope")
            self.assertEqual(diag.run("forms:crm",""),"authorized")
            self.assertEqual(req.call_count,4)
            self.assertEqual(diag.run("forms:crm",self.sample),"receipt")

    def test_settings_override_and_external_skip(self):
        with patch.object(diag,"request") as req:
            self.settings.write_text(json.dumps(dict(crm=False)))
            self.assertEqual(diag.run("forms:crm",""),"missing")
            self.settings.write_text(json.dumps(dict(crm=True,url="https://crm.example.org",key=self.key)))
            self.assertEqual(diag.run("forms:crm",""),"external")
            req.assert_not_called()

    def test_fixed_endpoint_and_no_redirects(self):
        with patch.object(diag.http.client,"HTTPConnection") as conn:
            reply=conn.return_value.getresponse.return_value
            for status,expected in [(302,"http"),(401,"unauthorized"),(403,"forbidden"),(429,"limited")]:
                reply.status=status
                self.assertEqual(diag.run("portal:crm",""),expected)
            self.assertEqual(conn.call_count,4)
            conn.assert_called_with("api",3000,timeout=3)
            for err,expected in [(socket.gaierror(),"dns"),(ConnectionRefusedError(),"refused"),(TimeoutError(),"timeout")]:
                conn.side_effect=err
                self.assertEqual(diag.run("docs:crm",""),expected)

    def test_wrong_receipt(self):
        answers=[dict(status="ok",db="ok"),dict(service="crm",scopes=["orders:create"]),
                 dict(service="crm",stored=False,receipt="wrong")]
        with patch.object(diag,"request",side_effect=answers):
            self.assertEqual(diag.run("forms:crm",self.sample),"mismatch")

    def test_agent_allowlist_and_redaction(self):
        with patch.object(bridge,"docker",return_value="a"*12),patch.object(bridge.sp,"run") as run:
            for pair in ("portal:crm","portal:desk","cms:forms","desk:../crm"):
                with self.assertRaises(ValueError):
                    bridge.check_route(pair,True)
            run.assert_not_called()
            run.return_value=subprocess.CompletedProcess([],0,self.key)
            self.assertEqual(bridge.check_route("desk:crm",False),dict(code="invalid"))
            self.assertNotIn(self.key,str(run.call_args))
            run.return_value=subprocess.CompletedProcess([],0,"receipt")
            result=bridge.check_route("forms:crm",True)
            self.assertEqual(uuid.UUID(result["receipt"]).version,4)

    def test_admin_confirmation(self):
        with patch.multiple(main,DB=self.base/"hub.db",PASSWORD="test-password-for-hub"), \
                patch.object(main,"target",return_value=""),TestClient(main.app) as c:
            url="/api/links/forms:crm/diagnose"
            self.assertEqual(c.post(url,json={}).status_code,401)
            token=c.post("/api/login",json=dict(password=main.PASSWORD)).json()["token"]
            c.headers["Authorization"]="Bearer "+token
            with patch.object(main,"agent_request",return_value=dict(version=main.VERSION,code="authorized")) as req:
                self.assertEqual(c.post(url,json={"delivery":True}).status_code,400)
                self.assertEqual(c.post(url,json={"delivery":True,"confirm":"desk:crm"}).status_code,400)
                self.assertEqual(c.post(url,json={"url":"http://localhost"}).status_code,422)
                req.assert_not_called()
                c.post(url,json={}).raise_for_status()
                req.assert_awaited_with("diagnose",pair="forms:crm",delivery=False)
                c.post(url,json={"delivery":True,"confirm":"forms:crm"}).raise_for_status()
                req.assert_awaited_with("diagnose",pair="forms:crm",delivery=True)
