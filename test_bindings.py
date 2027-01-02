import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import agent
import automation
import bindings
import bridge
import pair
import pairing
import settings


class Bindings(unittest.TestCase):
    def setUp(self):
        base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,{},clear=True))
        self.enterContext(patch.object(agent,"ROOT",base/"Bazaltix-Hub"))
        agent.ROOT.mkdir()
        self.enterContext(patch.multiple(bridge,STORE=automation.Store(base/"jobs"),JOBS=[]))
        self.org=str(uuid4())
        self.enterContext(patch.object(bindings,"organizations",return_value=[dict(name="Team",id=self.org)]))
        self.impact=self.enterContext(patch.object(bindings,"impact",return_value=dict(active=0,pending=0,total=0,rules=[])))
        self.probe=self.enterContext(patch.object(bindings,"docs_probe",return_value=True))
        self.enterContext(patch.object(settings,"flow_probe",return_value=True))
        self.versions=bindings.MIN.copy()
        self.enterContext(patch.object(bindings,"current",side_effect=lambda service,pid,raw:self.versions[pid]))
        self.folders={}
        for pid in bindings.MIN:
            folder=base/("Bazaltix-"+agent.NAMES[pid])
            self.folders[pid]=folder
            folder.mkdir()
            (folder/".git").mkdir()
            (folder/"compose.yaml").touch()
            if pid!="crm":
                (folder/".env").write_text("ADMIN_PASSWORD=sensitive\n")
        (self.folders["docs"]/"compose.crm.yaml").touch()
        def command(folder,*args,**kw):
            if "remote" in args:
                return "https://github.com/pvtarget-glitch/"+folder.name+".git"
            if "port" in args:
                return "127.0.0.1:"+str(settings.PORTS[folder.name.split("-")[-1].lower()])
            return ""
        self.enterContext(patch.object(pairing,"command",side_effect=command))
        def runtime(folder,service):
            raw=pair.read(folder/".env") or ""
            files=[folder/"compose.yaml"]
            if service=="docs" and pair.get(raw,"CRM_NETWORK"):
                files.append(folder/"compose.crm.yaml")
            return files,dict(s.split("=",1) for s in raw.splitlines() if "=" in s)
        self.enterContext(patch.object(pairing,"runtime",side_effect=runtime))
        self.restart=self.enterContext(patch.object(pairing,"restart"))

    def msg(self,action,route="crm:docs"):
        view=bridge.dispatch(dict(op="binding",route=route))
        self.assertNotIn("sensitive",str(view))
        return dict(op="rekey",route=route,change=action,org=self.org if action=="enable" and route=="crm:docs" else "",revision=view["revision"])

    def value(self,pid,key):
        return pair.get((self.folders[pid]/".env").read_text(),key)

    def test_docs_lifecycle(self):
        req=self.msg("enable")
        with patch("bridge.threading.Thread"):
            bridge.dispatch(req)
        bridge.execute(bridge.JOBS[0],req)
        log=bridge.STORE.recent()
        self.assertEqual(log[0]["state"],"done")
        first=self.value("docs","CRM_DOCS_KEY")
        self.assertEqual(len(first),64)
        self.assertNotIn(first,str(log))
        self.assertEqual(self.value("crm","CRM_DOCS_KEY"),first)
        self.assertEqual(self.value("crm","CRM_DOCS_ORG"),self.org)
        self.assertEqual(bindings.apply(2,req),"changed")
        self.assertEqual(bindings.apply(3,self.msg("rotate")),"verified")
        self.assertNotEqual(first,self.value("docs","CRM_DOCS_KEY"))
        self.assertEqual(self.value("docs","CRM_DOCS_KEY"),self.value("crm","CRM_DOCS_KEY"))
        with (self.folders["crm"]/".env").open("a") as f:
            f.write("FLOW_DOCS_TEMPLATE=1:1\n")
        for blocked in (dict(active=1),dict(pending=1),dict(unknown=True)):
            self.impact.return_value=blocked
            self.assertEqual(bindings.apply(4,self.msg("disable")),"dependent")
        self.impact.return_value=None
        self.assertEqual(bindings.apply(5,self.msg("disable")),"verified")
        self.assertEqual(self.value("docs","CRM_NETWORK"),bindings.NETWORK)
        self.assertFalse(self.value("docs","CRM_DOCS_KEY"))
        self.assertFalse(self.value("crm","FLOW_DOCS_TEMPLATE"))

    def test_rollback_and_org(self):
        self.assertEqual(bindings.apply(5,{**self.msg("enable"),"org":str(uuid4())}),"changed")
        self.restart.assert_not_called()
        self.probe.return_value=False
        self.assertEqual(bindings.apply(6,self.msg("enable")),"restored")
        self.assertFalse((self.folders["crm"]/".env").exists())
        self.assertEqual((self.folders["docs"]/".env").read_text(),"ADMIN_PASSWORD=sensitive\n")
        self.assertEqual(len(self.restart.call_args_list[3].args[2]),1)

    def test_flow_lifecycle(self):
        for pid in ("portal","forms","notify"):
            route="flow:"+pid
            key=bindings.KEYS[route]
            for action in ("enable","rotate","disable"):
                self.assertEqual(bindings.apply(7,self.msg(action,route)),"verified")
                self.assertEqual(self.value("flow",key),self.value(pid,key))
                self.assertEqual(bool(self.value(pid,key)),action!="disable")
        with (self.folders["flow"]/".env").open("a") as f:
            f.write("CRM_KEY=bzk_"+"a"*64+"\nCRM_URL=http://127.0.0.1:8080\n")
        self.assertEqual(bindings.apply(9,self.msg("disable","flow:crm")),"verified")
        self.assertFalse(self.value("flow","CRM_KEY"))

    def test_version_and_conflict(self):
        self.versions["crm"]="1.1.0-beta.9"
        self.assertEqual(bindings.apply(8,self.msg("enable")),"changed")
        self.versions["crm"]=bindings.MIN["crm"]
        key="f"*64
        with (self.folders["docs"]/".env").open("a") as f:
            f.write("CRM_DOCS_KEY="+key+"\n")
        view=bindings.inspect("crm:docs")[0]
        self.assertTrue(view["errors"])
        self.assertNotIn(key,str(view))
        self.assertEqual(bindings.apply(9,self.msg("enable")),"changed")
        self.restart.assert_not_called()
