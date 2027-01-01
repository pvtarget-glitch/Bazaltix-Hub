import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import bridge
import main


class AgentTest(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(bridge.agent,ROOT=self.root,BACKUPS=self.root/"backup"))
        self.enterContext(patch.multiple(bridge,ROOT=self.root,JOBS=[],STORE=bridge.automation.Store(self.root/"jobs.db")))
        self.start=dict(op="start",action="install",product="desk",target="",secret="")

    def test_only_known_operations(self):
        for change in ({"action":"exec"},{"action":"restore"},{"product":"cms"},
                       {"target":"../file"},{"args":"ls"},{"product":[]},{"secret":"foo"},
                       {"action":"connect","target":"portal"},{"op":"read"}):
            with self.assertRaises(ValueError):
                bridge.dispatch({**self.start,**change})

    def test_busy_and_error(self):
        with patch("bridge.threading.Thread") as thread:
            bridge.dispatch(self.start)
            self.assertIn("error",bridge.dispatch(self.start))
            thread.assert_called_once()
        job=bridge.JOBS[0]
        with patch("bridge.sp.run",side_effect=OSError()):
            bridge.execute(job,"")
        self.assertEqual(job["state"],"error")

    def test_secret_does_not_enter_job_or_command(self):
        key="a"*64
        with patch.object(bridge,"install_state",return_value="local"),patch("bridge.threading.Thread"):
            bridge.dispatch(dict(op="start",action="connect",product="forms",target="analytics",secret=key))
        with patch("bridge.sp.run",return_value=subprocess.CompletedProcess([],0)) as run:
            bridge.execute(bridge.JOBS[0],key)
            self.assertNotIn(key,str(run.call_args.args))
            self.assertNotIn(key,str(run.call_args.kwargs["env"]))
            self.assertEqual(run.call_args.kwargs["input"],key+"\n")
        self.assertNotIn(key,str(bridge.dispatch({"op":"status"})))

    def test_crm_key_restricted_to_expected_pairs(self):
        key="bzk_"+"b"*64
        body=dict(op="start",action="connect",product="portal",target="crm",secret=key)
        with patch.object(bridge,"install_state",return_value="local"),patch("bridge.threading.Thread"):
            for change in (dict(secret=""),dict(secret="a"*64),dict(product="forms"),dict(product="docs")):
                with self.assertRaises(ValueError):
                    bridge.dispatch({**body,**change})
            response=bridge.dispatch(body)
            self.assertIn("job",response)
            self.assertNotIn(key,str(response))
            self.assertNotIn(key,str(bridge.dispatch({"op":"status"})))

    def test_docker_metrics(self):
        rows="a1234567bcde|bazaltix-crm|db|running|42kB (virtual 395MB)\n"
        rows+="0123456789ab|other|web|running|1GB\n"
        rows+="0123456789aa|bazaltix-forms|other|running|2GB\n"
        with patch.object(bridge,"docker",side_effect=[rows,"a1234567bcde|2.4%|3MiB / 4GiB"]) as run:
            result=bridge.metrics()
            self.assertEqual(result["items"],[dict(id="crm",service="db",state="running",size="42kB",cpu="2.4%",ram="3MiB")])
            self.assertEqual(run.call_args.args[-1],"a1234567bcde")

    def test_logs(self):
        with patch.object(bridge,"docker",return_value="") as run:
            with self.assertRaises(ValueError):
                bridge.logs("forms","--help")
            run.assert_not_called()
        rows="123456789abc|bazaltix-docs|docs|running|13kB"
        with patch.object(bridge,"docker",side_effect=[rows,"good\nsecret=abc\nBearer yyy\n"+"c"*64]):
            lines=bridge.logs("docs","docs")["lines"]
            self.assertIn("good",lines)
            self.assertNotIn("abc",lines)
            self.assertNotIn("yyy",lines)
            self.assertNotIn("c"*64,lines)

    def test_offline_and_authorization(self):
        password="demo-password-test"
        with patch.multiple(main,DB=self.root/"test.db",PASSWORD=password,SESSION=self.root/"missing"), \
                patch.object(main,"target",return_value=""),TestClient(main.app) as c:
            for path in ["agent","agent/metrics","agent/logs/docs/docs"]:
                self.assertEqual(c.get("/api/"+path).status_code,401)
            self.assertEqual(c.post("/api/agent",json=dict(action="install",product="docs")).status_code,401)
            token=c.post("/api/login",json=dict(password=password)).json()["token"]
            c.headers["Authorization"]="Bearer "+token
            self.assertFalse(c.get("/api/agent").json()["connected"])
            self.assertEqual(c.get("/api/dashboard").status_code,200)
            self.assertEqual(c.get("/api/agent/metrics").status_code,503)
            self.assertEqual(c.post("/api/agent",json=dict(action="install",product="docs")).status_code,503)
            self.assertEqual(c.post("/api/agent",json=dict(action="install",product="docs",args=["exec"])).status_code,422)
