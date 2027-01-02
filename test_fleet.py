import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, call

import fleet


class FleetTest(unittest.TestCase):
    def test_inventory(self):
        cid="a"*64
        line=f"{cid}|bazaltix-forms|{fleet.agent.ROOT.parent}/Bazaltix-Forms|forms|running|healthy"
        for lines,valid in [([line],True),([line,line],False),([line.replace("Forms","Other")],False),
                            ([line.replace("|forms|","|shell|")],False),([],False)]:
            with patch("fleet.docker",side_effect=[cid,"\n".join(lines)]):
                view=fleet.describe("forms",fleet.inventory()["forms"])
                self.assertEqual(view["ready"],valid)
                self.assertNotIn(cid,json.dumps(view))

    @patch("fleet.agent.operation_lock")
    @patch("fleet.settings.project")
    @patch("fleet.inventory")
    @patch("fleet.wait_for")
    @patch("fleet.docker")
    def test_control(self,docker,wait,inventory,*unused):
        rows={s:dict(cid=s,state="running",health="healthy") for s in fleet.ORDER["crm"]}
        inventory.return_value={"crm":rows}
        rev=fleet.describe("crm",rows)["revision"]
        self.assertEqual(fleet.control("crm","restart",rev,"api"),"done")
        docker.assert_called_once_with("restart","api")
        docker.reset_mock()
        fleet.control("crm","stop",rev,"")
        self.assertEqual(docker.call_args_list,[call("stop",s) for s in ("web","api","redis","db")])
        docker.reset_mock()
        for row in rows.values():
            row["state"]="exited"
        self.assertEqual(fleet.control("crm","start",rev,""),"changed")
        docker.assert_not_called()
        fleet.control("crm","start",fleet.describe("crm",rows)["revision"],"")
        self.assertEqual(docker.call_args_list,[call("start",s) for s in ("db","redis","api","web")])

    def test_approval(self):
        approval="a"*40+":"+"b"*40
        plan=dict(mode="update",items={"forms":approval},service="")
        with tempfile.TemporaryDirectory() as folder,patch("fleet.agent.ROOT",Path(folder)):
            reports=Path(folder)/"reports"
            reports.mkdir()
            (reports/"forms.json").write_text(json.dumps(dict(approval=approval,compatible=True,head="a",tip="b")))
            fleet.validate(plan)
            for bad in [dict(plan,items={"forms":approval[::-1]}),dict(plan,service="forms"),
                        dict(mode="check",items={"hub":""},service=""),
                        dict(mode="restart",items={"crm":"a"*64},service="init"),
                        dict(mode="stop",items={"crm":"a"*64,"docs":"b"*64},service="")]:
                with self.assertRaises(ValueError):
                    fleet.validate(bad)

    def test_batch(self):
        for mode,last in [("check","done"),("update","skipped")]:
            history=[]
            with patch("fleet.product",side_effect=["done",ValueError(),"done"]):
                plan=dict(mode=mode,items=dict.fromkeys(["forms","docs","desk"],""),service="")
                self.assertFalse(fleet.run(plan,7,lambda rows:history.append([s["state"] for s in rows])))
            self.assertEqual(history[0],["running","waiting","waiting"])
            self.assertEqual(history[-1],["done","error",last])
