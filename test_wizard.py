import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import agent
import automation
import bridge
import wizard


class WizardTests(unittest.TestCase):
    def setUp(self):
        path=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store=automation.Store(path/"log.sqlite")
        self.enterContext(patch.multiple(bridge,STORE=self.store,JOBS=[],ROOT=path))
        self.enterContext(patch.multiple(agent,ROOT=path,BACKUPS=path/"backup"))
        self.enterContext(patch("bridge.threading.Thread"))
        self.enterContext(patch("agent.storage"))
        self.plan=dict(install=["docs","forms"],links=["docs:forms"],sso=["forms","docs"])

    def submit(self):
        return bridge.dispatch(dict(op="wizard",plan=self.plan))

    def test_strict_scope(self):
        for edit in [dict(install=["docs","docs"]),dict(install=["cms"]),dict(sso=["all"]),
                     dict(links=["forms:analytics"]),dict(secret="no"),dict(install=[{}]),
                     dict(install=[],links=[],sso=[])]:
            with self.assertRaises(ValueError):
                wizard.validate({**self.plan,**edit})
        with patch.object(bridge,"install_state",return_value="local"):
            self.assertIn("error",self.submit())
        self.assertFalse(self.store.recent())

    def test_progress_and_exclusion(self):
        self.submit()
        self.assertIn("error",self.submit())
        states=[]
        def run(step,jid):
            states.append([x["state"] for x in self.store.recent()[0]["result"]["steps"]])
            return "verified"
        with patch.object(wizard,"apply",side_effect=run):
            bridge.execute(bridge.JOBS[0],"")
        self.assertEqual(len(states),4)
        self.assertEqual(states[2],["done","done","running","waiting"])
        job=self.store.recent()[0]
        self.assertEqual(job["state"],"done")
        self.assertEqual(job["result"]["steps"][-1]["subject"],"forms,docs")

    def test_stop_after_health_failure(self):
        self.submit()
        with patch.object(wizard,"apply",side_effect=["verified",TimeoutError()]) as run:
            bridge.execute(bridge.JOBS[0],"")
        job=self.store.recent()[0]
        self.assertEqual(run.call_count,2)
        self.assertEqual(job["state"],"error")
        self.assertEqual([x["state"] for x in job["result"]["steps"]],["done","error","skipped","skipped"])
        self.assertEqual(job["result"]["steps"][1]["code"],"health")

    def test_only_selected_networks(self):
        with patch.object(wizard.subprocess,"run") as call,patch.object(wizard,"wait_healthy") as health:
            wizard.apply(wizard.steps(self.plan)[2],1)
        self.assertEqual(call.call_args.args[0][-3:],["connect","docs","forms"])
        health.assert_called_once_with("docs")

    def test_finish_checks_all_selected(self):
        self.plan.update(verify=["forms","docs"],desktop=["disable"])
        self.submit()
        with patch.object(wizard,"apply",side_effect=["verified"]*4+["failed","verified"]):
            bridge.execute(bridge.JOBS[0],"")
        job=self.store.recent()[0]
        self.assertEqual(job["state"],"error")
        self.assertEqual([s["state"] for s in job["result"]["steps"]][-3:],["done","error","done"])
        self.assertFalse(self.store.desktop())

    def test_shared_key(self):
        plan=dict(install=["flow","portal"],links=["flow:portal"],sso=[],verify=["flow","portal"])
        step=wizard.steps(plan)[2]
        with patch.object(wizard.bindings,"inspect",return_value=({"enabled":False,"errors":[],"revision":"abc"},)), \
                patch.object(wizard.bindings,"apply",return_value="verified") as apply:
            self.assertEqual(wizard.apply(step,5),"verified")
            apply.assert_called_once_with(5,dict(route="flow:portal",change="enable",revision="abc",org=""))
        with self.assertRaises(ValueError):
            wizard.steps({**plan,"follow":["flow:notify"]})
