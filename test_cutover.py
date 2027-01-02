import io
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch, call, Mock

import cutover
import volume_switch


class CutoverTests(unittest.TestCase):
    def test_only_latest_verified_selection(self):
        step=dict(product="forms",name="forms-20260101-000000-01234567",revision="a"*64)
        job=dict(id=7,action="recovery",subject="verify",state="done",finished=time.time(),result=dict(steps=[step]))
        self.assertEqual(cutover.prepare(7,["forms"],[job])[0]["name"],step["name"])
        for confirmation,ids in [(7,["docs"]),(8,["forms"]),(7,[]),(0,["forms"])]:
            with self.assertRaises(ValueError):
                cutover.prepare(confirmation,ids,[job])

    @patch("cutover.agent.operation_lock")
    @patch("cutover.Switch")
    def test_trial_before_any_write(self,ctor,lock):
        jobs=[Mock(),Mock()]
        ctor.side_effect=jobs
        jobs[1].trial.side_effect=ValueError()
        rows=[dict(product=p) for p in ("forms","desk")]
        self.assertFalse(cutover.run(rows,Mock(),Mock(),[]))
        for job in jobs:
            job.activate.assert_not_called()
        self.assertEqual([r["state"] for r in rows],["skipped","error"])

    @patch("cutover.agent.operation_lock")
    @patch("cutover.Switch")
    def test_postchecks_no_delivery(self,ctor,lock):
        rows=[dict(product="forms")]
        ctor.return_value.row=rows[0]
        probe=Mock(return_value=dict(code="authorized"))
        self.assertTrue(cutover.run(rows,Mock(),probe,["forms:crm","flow:notify"]))
        probe.assert_called_once_with("forms:crm",False)
        self.assertEqual(rows[0]["checks"],{"forms:crm":"authorized"})

    @patch("cutover.routes.inspect_routes")
    @patch("cutover.agent.operation_lock")
    @patch("cutover.Switch")
    def test_notify_rules(self,ctor,lock,inspect):
        rows=[dict(product="desk")]
        ctor.return_value.row=rows[0]
        inspect.return_value={"routes":{"desk":{"enabled":1,"failed":0}}}
        self.assertTrue(cutover.run(rows,Mock(),Mock(),["desk:notify"]))
        self.assertEqual(rows[0]["checks"],{"desk:notify":"configured"})

    @patch("cutover.sql")
    @patch("cutover.redis")
    def test_crm_revert_after_health_failure(self,redis,sql):
        task=object.__new__(cutover.Switch)
        task.pid="crm"
        task.db="db"
        task.cache="cache"
        task.created=True
        task.previous="bz_previous_123"
        task.candidate="bz_candidate_123"
        task.redis_slot="15"
        task.row={}
        sql.return_value="1"
        redis.return_value="OK"
        task.rollback()
        self.assertEqual(sql.call_args_list[1],call("db","BEGIN; ALTER DATABASE crm RENAME TO bz_candidate_123; ALTER DATABASE bz_previous_123 RENAME TO crm; COMMIT;"))
        redis.assert_called_once_with("cache","SWAPDB","0","15")

    def test_volume_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/"db").write_bytes(b"old")
            (root/"old").mkdir()
            (root/"old"/"image").write_bytes(b"attachment")
            for mode in ("undo","commit"):
                stream=io.BytesIO()
                with tarfile.open(fileobj=stream,mode="w") as archive:
                    info=tarfile.TarInfo("db")
                    info.size=3
                    archive.addfile(info,io.BytesIO(b"new"))
                stream.seek(0)
                volume_switch.switch(root,"job","apply","db",stream)
                self.assertEqual((root/"db").read_bytes(),b"new")
                self.assertFalse((root/"old").exists())
                volume_switch.switch(root,"job",mode,"db")
                self.assertFalse(list(root.glob(".hub-switch-*")))
                if mode=="undo":
                    self.assertEqual((root/"db").read_bytes(),b"old")
                    self.assertEqual((root/"old"/"image").read_bytes(),b"attachment")
                else:
                    self.assertEqual((root/"db").read_bytes(),b"new")
