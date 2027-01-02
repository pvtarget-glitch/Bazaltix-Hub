import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import agent
import automation
import bridge
import pairing
import settings


class SettingsTests(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.hub=root/"Bazaltix-Hub"
        self.desk=root/"Bazaltix-Desk"
        self.enterContext(patch.dict(os.environ,{},clear=True))
        self.enterContext(patch.object(agent,"ROOT",self.hub))
        self.enterContext(patch.multiple(bridge,STORE=automation.Store(root/"jobs"),JOBS=[]))
        for folder in (self.hub,self.desk):
            folder.mkdir()
            (folder/".git").mkdir()
            (folder/".env").write_text("ADMIN_PASSWORD=private-value\n# keep\n")
        self.path=self.desk/".env"
        def command(folder,*args,**kw):
            if "remote" in args:
                return "https://github.com/pvtarget-glitch/"+folder.name+".git"
            if "port" in args:
                return "127.0.0.1:"+settings.read("desk")[0]["values"]["DESK_PORT"]
            return ""
        self.enterContext(patch.object(pairing,"command",side_effect=command))
        def runtime(folder,service):
            text=(folder/".env").read_text()
            values=dict(x.split("=",1) for x in text.splitlines() if "=" in x)
            return [folder/"compose.yaml"],{"RESPONSE_HOURS":"4",**values}
        self.enterContext(patch.object(pairing,"runtime",side_effect=runtime))
        self.restart=self.enterContext(patch.object(pairing,"restart"))

    def change(self,**changes):
        return dict(op="configure",product="desk",revision=settings.read("desk")[0]["revision"],changes=changes)

    def test_owner_view_and_journal(self):
        view=bridge.dispatch(dict(op="settings",product="desk"))
        self.assertNotIn("private-value",str(view))
        self.assertEqual(view["values"]["RESPONSE_HOURS"],"4")
        req=self.change(RESPONSE_HOURS="24",WIDGET_ORIGIN="https://company.example")
        with patch("bridge.threading.Thread"):
            bridge.dispatch(req)
        bridge.execute(bridge.JOBS[0],req)
        log=bridge.STORE.recent()
        self.assertEqual(log[0]["state"],"done")
        for value in ("private-value","company.example",view["revision"]):
            self.assertNotIn(value,str(log))
        self.assertIn("RESPONSE_HOURS=24",self.path.read_text())
        self.assertIn("ADMIN_PASSWORD=private-value\n# keep\n",self.path.read_text())
        self.assertEqual(self.restart.call_count,1)
        backup=next((self.hub/".agent/settings").glob("*/Bazaltix-Desk.env"))
        self.assertEqual(backup.stat().st_mode & 0o777,0o600)

    def test_reject_unknown_fields_and_invalid_values(self):
        for pid,key,v in [("desk","ADMIN_PASSWORD","test"),("desk","DESK_PORT","22"),
                          ("desk","WIDGET_ORIGIN","https://user:pw@example.org"),
                          ("desk","RESPONSE_HOURS","4\nOTHER=1"),("desk","RESPONSE_HOURS","721"),
                          ("crm","FLOW_DOCS_TEMPLATE","1:0"),("crm","TZ","../UTC"),("docs","CRM_DOCS_TEMPLATES","1,0"),
                          ("crm","ALLOW_REGISTRATION","on"),("cms","CMS_PORT","8080")]:
            with self.assertRaises(ValueError):
                settings.validate(pid,{key:v})
        for pid in agent.NAMES:
            settings.validate(pid,settings.defaults(pid))

    def test_occupied_and_stale(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            req=self.change(DESK_PORT=str(sock.getsockname()[1]))
            self.assertEqual(settings.apply("desk",req,1),"occupied")
        self.path.write_text("OTHER=1\n")
        self.assertEqual(settings.apply("desk",req,1),"changed")
        self.restart.assert_not_called()

    def test_port_sync_and_rollback(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=str(sock.getsockname()[1])
        req=self.change(DESK_PORT=port)
        self.restart.side_effect=[None,OSError(),None,None]
        self.assertEqual(settings.apply("desk",req,2),"restored")
        self.assertNotIn("DESK_PORT",self.path.read_text())
        self.assertNotIn("DESK_URL",(self.hub/".env").read_text())
        self.restart.side_effect=None
        self.assertEqual(settings.apply("desk",req,3),"verified")
        self.assertIn("DESK_URL=http://127.0.0.1:"+port,(self.hub/".env").read_text())

    def test_custom_url_preserved(self):
        (self.hub/".env").write_text("DESK_URL=https://desk.example\n")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=str(sock.getsockname()[1])
        self.assertEqual(settings.apply("desk",self.change(DESK_PORT=port),4),"verified")
        self.assertEqual((self.hub/".env").read_text(),"DESK_URL=https://desk.example\n")
        self.restart.assert_called_once()

    def test_monitor_pair(self):
        monitor=self.hub.parent/"Bazaltix-Monitor"
        monitor.mkdir()
        (monitor/".git").mkdir()
        (monitor/".env").write_text("ADMIN_PASSWORD=secret\n")
        (self.desk/"compose.yaml").write_text("MONITOR_KEY")
        with patch.object(settings,"desk_probe",return_value=False):
            self.assertEqual(settings.connect_incidents(7),"restored")
        self.assertNotIn("DESK_KEY",(monitor/".env").read_text())
        with patch.object(settings,"desk_probe",return_value=True):
            self.assertEqual(settings.connect_incidents(8),"verified")
        key=settings.pair.get(self.path.read_text(),"MONITOR_KEY")
        self.assertEqual(len(key),64)
        self.assertEqual(key,settings.pair.get((monitor/".env").read_text(),"DESK_KEY"))
        self.assertEqual(settings.connect_incidents(9),"changed")

    def test_flow_pair_with_existing_monitor_and_custom_port(self):
        flow=self.hub.parent/"Bazaltix-Flow"
        flow.mkdir()
        (flow/".git").mkdir()
        initial="ADMIN_PASSWORD=secret\nDESK_URL=http://127.0.0.1:8110\nFLOW_KEY=\n"
        (flow/".env").write_text(initial)
        (self.desk/"compose.yaml").write_text("FLOW_KEY MONITOR_KEY")
        self.path.write_text("MONITOR_KEY=existing\nDESK_PORT=9110\nFLOW_KEY=\n")
        with patch.object(settings,"desk_probe",return_value=False) as probe:
            self.assertEqual(settings.connect_incidents(10,"flow"),"restored")
            probe.assert_called_once_with("flow")
        self.assertEqual((flow/".env").read_text(),initial)
        with patch.object(settings,"desk_probe",return_value=True):
            self.assertEqual(settings.connect_incidents(11,"flow"),"verified")
        key=settings.pair.get(self.path.read_text(),"FLOW_KEY")
        self.assertEqual(len(key),64)
        self.assertEqual(key,settings.pair.get((flow/".env").read_text(),"FLOW_KEY"))
        self.assertIn("MONITOR_KEY=existing",self.path.read_text())
        self.assertIn("DESK_URL=http://127.0.0.1:9110",(flow/".env").read_text())
        self.assertEqual(settings.connect_incidents(12,"flow"),"changed")
        self.assertNotIn(key,str(settings.read("flow")[0]))

    def test_full_install_plan(self):
        import main
        ids=list(agent.NAMES)
        self.assertIn("flow",ids)
        main.Pairing(products=ids,enable=True)
        main.InstallPlan(install=ids,sso=ids,links=[])

    def test_flow_writer_preserves_read_key(self):
        flow=self.hub.parent/"Bazaltix-Flow"
        flow.mkdir()
        (flow/".git").mkdir()
        (self.desk/"compose.yaml").write_text("FLOW_KEY FLOW_WRITE_KEY")
        values="FLOW_KEY="+"b"*64+"\n"
        self.path.write_text(values)
        (flow/".env").write_text(values)
        with patch.object(settings,"desk_probe",return_value=True),patch.object(settings,"flow_probe",return_value=True):
            self.assertEqual(settings.connect_flow(31,"desk","write"),"verified")
        self.assertIn(values,self.path.read_text())
        key=settings.pair.get(self.path.read_text(),"FLOW_WRITE_KEY")
        self.assertEqual(len(key),64)
        self.assertNotEqual(key,"b"*64)
        self.assertEqual(key,settings.pair.get((flow/".env").read_text(),"FLOW_WRITE_KEY"))

    def test_flow_pair_forms_and_crm(self):
        for name in ("Forms","Flow","CRM","Notify","Portal"):
            folder=self.hub.parent/("Bazaltix-"+name)
            folder.mkdir()
            (folder/".git").mkdir()
            (folder/".env").write_text("ADMIN_PASSWORD=test\n")
            (folder/"compose.yaml").write_text("FORMS_FLOW_KEY NOTIFY_FLOW_KEY PORTAL_FLOW_KEY")
        flow=self.hub.parent/"Bazaltix-Flow"/".env"
        original=pairing.command
        def command(folder,*args,**kwargs):
            if "port" in args:
                return "127.0.0.1:"+("8120" if folder.name.endswith("Portal") else "8170" if folder.name.endswith("Notify") else "8090" if folder.name.endswith("Forms") else "8080")
            return original(folder,*args,**kwargs)
        with patch.object(pairing,"command",side_effect=command),patch.object(settings,"flow_probe",return_value=True):
            portal=self.hub.parent/"Bazaltix-Portal"/".env"
            before=(flow.read_text(),portal.read_text())
            with patch.object(settings,"flow_probe",return_value=False):
                self.assertEqual(settings.connect_flow(38,"portal",""),"restored")
            self.assertEqual(before,(flow.read_text(),portal.read_text()))
            self.assertEqual(settings.connect_flow(39,"portal",""),"verified")
            self.assertIn("PORTAL_URL=http://127.0.0.1:8120",flow.read_text())
            pk=settings.pair.get(flow.read_text(),"PORTAL_FLOW_KEY")
            self.assertEqual(len(pk),64)
            self.assertEqual(pk,settings.pair.get(portal.read_text(),"PORTAL_FLOW_KEY"))
            self.assertEqual(settings.connect_flow(40,"notify",""),"verified")
            self.assertIn("NOTIFY_URL=http://127.0.0.1:8170",flow.read_text())
            nk=settings.pair.get(flow.read_text(),"NOTIFY_FLOW_KEY")
            self.assertEqual(len(nk),64)
            self.assertEqual(nk,settings.pair.get((self.hub.parent/"Bazaltix-Notify"/".env").read_text(),"NOTIFY_FLOW_KEY"))
            self.assertEqual(settings.connect_flow(41,"forms",""),"verified")
            self.assertIn("FORMS_URL=http://127.0.0.1:8090",flow.read_text())
            self.assertEqual(settings.pair.get(flow.read_text(),"FORMS_FLOW_KEY"),
                             settings.pair.get((self.hub.parent/"Bazaltix-Forms"/".env").read_text(),"FORMS_FLOW_KEY"))
            with patch("http.client.HTTPConnection") as conn:
                response=conn.return_value.getresponse.return_value
                response.status=200
                response.read.return_value=b'{"service":"crm","scopes":["orders:status"]}'
                key="bzk_"+"b"*64
                self.assertEqual(settings.connect_flow(42,"crm",key),"preflight")
                self.assertNotIn(key,flow.read_text())
                response.read.return_value=b'{"service":"crm","scopes":["orders:create"]}'
                self.assertEqual(settings.connect_flow(43,"crm",key),"verified")
                self.assertEqual(settings.pair.get(flow.read_text(),"CRM_KEY"),key)

    def test_notify_agent(self):
        import routes
        folder=self.hub.parent/"Bazaltix-Notify"
        folder.mkdir()
        (folder/".git").mkdir()
        (folder/".env").write_text("NOTIFY_PORT=8170\n")
        overlay=self.desk/"compose.notify.yaml"
        overlay.touch()
        files=[self.desk/"compose.yaml"]
        def runtime(directory,name):
            raw=(directory/".env").read_text()
            if "NOTIFY_NETWORK=" in raw:
                return files+[overlay],dict(NOTIFY_KEY=settings.pair.get(raw,"NOTIFY_KEY"),NOTIFY_URL="http://notify:8170")
            return files,{}
        def talk(op,**kw):
            return {"code":{"create":"created","apply":"verified","remove":"removed"}[op]}
        req=dict(product="desk",source=0,events=["ticket.created"],targets=[1],revision="a"*64)
        original=self.path.read_text()
        with patch.object(pairing,"runtime",side_effect=runtime),patch.object(routes,"talk",side_effect=talk) as cli,patch.object(routes,"probe",return_value=False) as probe:
            self.assertEqual(routes.configure(1,req)["code"],"restored")
            self.assertEqual(self.path.read_text(),original)
            self.assertEqual(self.restart.call_args.args[-1],files)
            self.assertEqual(cli.call_args.args[0],"remove")
            probe.return_value=True
            with patch("bridge.threading.Thread"):
                bridge.dispatch(dict(op="notify",action="apply",plan=req))
            bridge.execute(bridge.JOBS[0],req)
            self.assertEqual(bridge.JOBS[0]["state"],"done")
            self.assertEqual(self.restart.call_args.args[-1],files+[overlay])
            key=settings.pair.get(self.path.read_text(),"NOTIFY_KEY")
            self.assertEqual(len(key),64)
            self.assertNotIn(key,str(bridge.STORE.recent()))
            self.assertNotIn(key,str(cli.call_args_list))
            self.restart.reset_mock()
            self.assertEqual(routes.configure(2,req)["code"],"verified")
            self.restart.assert_not_called()
        for bad in [dict(events=["service.down"]),dict(targets=[]),dict(product="cms"),dict(targets=[False])]:
            with self.assertRaises(ValueError):
                routes.validate({**req,**bad})

    def test_monitor_notify_connection(self):
        import routes
        for pid in ("Monitor","Notify"):
            folder=self.hub.parent/("Bazaltix-"+pid)
            folder.mkdir()
            (folder/".git").mkdir()
            (folder/".env").write_text("ADMIN_PASSWORD=test\n")
        original=pairing.command
        def command(folder,*args,**kw):
            if "port" in args:
                return "127.0.0.1:8170"
            return original(folder,*args,**kw)
        def talk(op,**kw):
            return {"code":"created" if op=="create" else "verified"}
        req=dict(product="monitor",source=0,events=["service.up"],targets=[2],revision="a"*64)
        with patch.object(pairing,"command",side_effect=command),patch.object(routes,"talk",side_effect=talk),patch.object(routes,"probe",return_value=True):
            self.assertEqual(routes.configure(1,req)["code"],"verified")
            self.assertEqual(routes.configure(2,req)["code"],"verified")
            self.assertEqual(self.restart.call_count,1)
            change=dict(changes=dict(NOTIFY_PORT="9200"),revision=settings.read("notify")[0]["revision"])
            self.assertEqual(settings.apply("notify",change,3),"linked")
