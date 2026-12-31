import os
import sqlite3
import subprocess
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch, call

from fastapi.testclient import TestClient

import automation
import bridge
import main
import service


class Scheduler(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file=self.root/"state.sqlite"
        self.store=automation.Store(self.file)
        self.enterContext(patch.multiple(bridge,ROOT=self.root,STORE=self.store,JOBS=[],WORKER=None))
        self.now=int(datetime(2026,12,31,9,0).timestamp())

    def test_calendar(self):
        for day,clock,want in [(-1,"09:01",(2026,12,31,9,1)),(-1,"09:00",(2027,1,1,9)),
                               (3,"08:00",(2027,1,7,8)),(0,"01:00",(2027,1,4,1))]:
            self.assertEqual(datetime.fromtimestamp(automation.next_run(self.now,day,clock)),datetime(*want))

    def test_dst_fall_back_only_once(self):
        try:
            with patch.dict(os.environ,TZ="EST5EDT,M3.2.0,M11.1.0"):
                time.tzset()
                first=automation.next_run(datetime(2026,11,1).timestamp(),-1,"01:30")
                second=automation.next_run(first,-1,"01:30")
                self.assertEqual(second-first,25*3600)
        finally:
            time.tzset()

    def test_validation(self):
        request=dict(op="schedule",product="desk",action="check",enabled=True,day=-1,clock="08:30")
        with patch.object(bridge,"install_state",return_value="local"):
            for change in (dict(action="update"),dict(action="restore"),dict(product="cms"),
                           dict(day=True),dict(day=7),dict(day=-2),dict(clock="00:60"),
                           dict(clock="24:00"),dict(clock="1:00"),dict(enabled=1),dict(secret="abc")):
                with self.assertRaises(ValueError,msg=str(change)):
                    bridge.dispatch({**request,**change})
            self.assertEqual(len(bridge.dispatch(request)["schedules"]),1)
        self.assertIn("error",bridge.dispatch(request))
        self.assertEqual(bridge.dispatch({**request,"enabled":False})["schedules"],[])

    def test_sleep_restart_and_busy(self):
        for action in ("check","backup"):
            self.store.configure("forms",action,-1,"09:01",True,self.now)
        slot=self.store.schedules()[0]
        self.assertEqual(slot["action"],"backup")
        later=self.now+3600
        with patch("bridge.threading.Thread") as thread:
            bridge.tick(self.now)
            thread.assert_not_called()
            bridge.tick(later)
            self.assertEqual(bridge.JOBS[0]["state"],"missed")
            thread.assert_not_called()
            self.assertIsNone(self.store.begin("forms","backup","",later,slot))
            bridge.tick(later)
            thread.assert_called_once()
            self.assertEqual(bridge.JOBS[0]["action"],"check")
            self.assertIn("error",bridge.launch("docs","backup"))
            bridge.tick(later+86400)
            thread.assert_called_once()
        restarted=automation.Store(self.file)
        self.assertEqual([j["state"] for j in restarted.recent()],["interrupted","missed"])
        self.assertTrue(all(s["due"]>later for s in restarted.schedules()))

    def test_backup_within_grace_and_background_output(self):
        self.store.configure("desk","backup",-1,"09:01",True,self.now)
        with patch("bridge.threading.Thread"):
            bridge.tick(self.now+60+automation.GRACE)
        job=bridge.JOBS[0]
        with patch.object(bridge,"BACKGROUND",True),patch("bridge.sp.run") as process:
            process.return_value.returncode=0
            bridge.execute(job,"")
            self.assertEqual(process.call_args.kwargs["stdout"],subprocess.DEVNULL)
            self.assertEqual(process.call_args.kwargs["stderr"],subprocess.DEVNULL)
            self.assertEqual(process.call_args.args[0][-2:],["backup","desk"])
        self.assertEqual(self.store.recent()[0]["state"],"done")
        self.assertEqual(self.store.recent()[0]["scheduled"],self.now+60)

    def test_persistent_history_pruned(self):
        for i in range(23):
            job=self.store.begin("forms","check","",self.now+i)
            job.update(state="done",finished=self.now+i+1)
            self.store.finish(job)
        self.assertEqual(len(self.store.recent()),20)
        self.assertEqual(self.store.recent()[-1]["started"],self.now+3)

    def test_notifications_are_opt_in_and_fixed(self):
        with patch("bridge.sp.run") as process,patch("bridge.shutil.which",return_value="/bin/notify-send"):
            request=dict(op="incident",product="docs",kind="offline")
            bridge.dispatch(request)
            process.assert_not_called()
            process.side_effect=OSError()
            self.assertIn("error",bridge.dispatch(dict(op="desktop",enabled=True)))
            self.assertFalse(self.store.desktop())
            process.side_effect=None
            bridge.dispatch(dict(op="desktop",enabled=True))
            self.assertTrue(automation.Store(self.file).desktop())
            process.reset_mock()
            bridge.dispatch(request)
            self.assertEqual(process.call_args.args[0][0],"notify-send")
            with self.assertRaises(ValueError):
                bridge.dispatch({**request,"kind":"arbitrary message"})
            process.assert_called_once()


class HubAlerts(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        password="demo-test-password"
        self.enterContext(patch.multiple(main,DB=root/"hub.db",REPORTS=root/"reports",
                                         PASSWORD=password,SESSION=root/"missing"))
        self.enterContext(patch.object(main,"target",return_value=""))
        self.client=self.enterContext(TestClient(main.app))
        self.agent=dict(connected=True,projects={},jobs=[])
        self.enterContext(patch.object(main,"agent_request",return_value=self.agent))
        self.password=password

    def login(self):
        token=self.client.post("/api/login",json=dict(password=self.password)).json()["token"]
        self.client.headers["Authorization"]="Bearer "+token

    def test_authorization_and_strict_validation(self):
        data=dict(action="backup",product="desk",clock="01:05",enabled=True,day=-1)
        put=self.client.put
        path="/api/agent/schedule"
        self.assertEqual(put(path,json=data).status_code,401)
        self.assertEqual(put("/api/agent/desktop",json=dict(enabled=True)).status_code,401)
        self.assertEqual(self.client.post("/api/alerts/read/1").status_code,401)
        self.login()
        for change in (dict(action="update"),dict(enabled="true"),dict(day=True),dict(clock="24:00"),
                       dict(product="cms"),dict(target="forms")):
            self.assertEqual(put(path,json={**data,**change}).status_code,422)
        self.assertEqual(put(path,json=data).status_code,200)

    def test_alert_dedup_and_read_boundary(self):
        self.login()
        def alerts():
            return self.client.get("/api/dashboard").json()["alerts"]
        job=dict(id=1,product="docs",action="backup",started=12,finished=15,state="error")
        self.agent["jobs"].append(job)
        main.REPORTS.mkdir()
        (main.REPORTS/"docs.json").write_text('{"head":"1234567890","tip":"abcdef1234","checked":19,"compatible":true}')
        first=alerts()
        self.assertEqual([e["kind"] for e in first],["update","error"])
        self.assertEqual(first,alerts())
        self.agent["jobs"].insert(0,{**job,"id":2,"state":"missed"})
        self.assertEqual(len(alerts()),3)
        self.agent["jobs"].pop(0)  # A delayed concurrent poll must not replay old events.
        self.assertEqual(len(alerts()),3)
        self.agent["jobs"].insert(0,{**job,"id":2,"state":"missed"})
        self.assertEqual(len(alerts()),3)
        self.client.post("/api/alerts/read/"+str(first[0]["id"])).raise_for_status()
        self.assertEqual([e["seen"] for e in alerts()],[0,1,1])
        self.assertEqual(len(alerts()),3)

    def test_health_baseline_recovery_and_maintenance(self):
        with closing(sqlite3.connect(main.DB)) as db,db:
            def observe(t,status="offline",busy=False,url="http://localhost"):
                return main.observe(db,dict(id="forms",url=url,status=status),t,busy)
            for args in [(0,),(80,),(81,"ok"),(90,"offline",True),(160,),(179,)]:
                self.assertIsNone(observe(*args))
            self.assertEqual(observe(220,"warning"),"offline")
            self.assertIsNone(observe(300))
            self.assertEqual(observe(301,"ok"),"recovered")
            self.assertIsNone(observe(302,"ok"))
            self.assertIsNone(observe(310,url=""))
            self.assertIsNone(observe(400))
            self.assertIsNone(observe(500))

    def test_alert_limit(self):
        with closing(sqlite3.connect(main.DB)) as db,db:
            for t in range(112):
                main.alert(db,t,"docs","offline")
            self.assertEqual(db.execute("SELECT COUNT(*),MIN(at) FROM alerts").fetchone(),(100,12))


class UserService(unittest.TestCase):
    def test_install_uninstall(self):
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,XDG_CONFIG_HOME=folder), \
                patch("service.control") as ctl,patch.object(service,"ROOT",Path(folder)/"Hub 10% $x"):
            path=Path(folder)/"systemd/user"/service.UNIT
            service.manage("install")
            self.assertIn("Hub 10%% $$x/bridge.py",path.read_text())
            self.assertIn("KillMode=mixed",path.read_text())
            ctl.assert_has_calls([call("daemon-reload"),call("enable",service.UNIT),call("restart",service.UNIT)])
            service.manage("uninstall")
            self.assertFalse(path.exists())
            path.write_text("# existing custom unit")
            with self.assertRaises(SystemExit):
                service.manage("install")
            with self.assertRaises(SystemExit):
                service.manage("uninstall")
            self.assertEqual(path.read_text(),"# existing custom unit")
