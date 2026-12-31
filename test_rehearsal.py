import json
import subprocess as sp
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import rehearsal


class RehearsalTest(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.ops=[]
        self.enterContext(patch.object(rehearsal,"docker",side_effect=self.docker))
        self.enterContext(patch.object(sp,"run"))

    def docker(self,*args,**kwargs):
        self.ops.append(args)
        if args[0]=="run":
            cid=str(len(self.ops)).zfill(64)
            Path(args[2]).write_text(cid)
            self.assertIn("--security-opt=no-new-privileges",args)
            self.assertFalse({"--publish","--privileged","--volume","-v","-p","--env-file"} & set(args))
            if "-d" in args:
                return cid.encode()
            if "python" in args:
                self.assertEqual(kwargs["stdin"].read(),b"db")
                raise sp.TimeoutExpired("docker",180)
            return json.dumps(dict(version="1.1.0-beta.3",changes=1)).encode()
        return b""

    def test_crm_only_shares_postgres_loopback(self):
        dump=self.home/"backup.dump"
        dump.touch()
        result=rehearsal.run(self.home,"a"*40,"crm",dump,{}, {})
        self.assertEqual(result["changes"],1)
        self.assertIn("--target",self.ops[0])
        self.assertIn("--network=none",self.ops[1])
        self.assertIn("pg_restore",self.ops[3])
        self.assertIn("--network=container:"+str(2).zfill(64),self.ops[4])
        self.assertEqual(self.ops[5:7],[("rm","-fv",str(i).zfill(64)) for i in (5,2)])
        self.assertEqual(self.ops[-1][:2],("image","rm"))

    def test_sqlite_cleanup_on_timeout(self):
        data=self.home/"payload"/"data"
        data.mkdir(parents=True)
        (data/"forms.db").write_bytes(b"db")
        with self.assertRaises(sp.TimeoutExpired):
            rehearsal.run(self.home,"b"*40,"forms",self.home,{"forms":"forms.db"},{"forms":"forms"})
        self.assertIn("--network=none",self.ops[1])
        self.assertEqual(self.ops[2],("rm","-fv",str(2).zfill(64)))
        self.assertEqual(self.ops[3][:2],("image","rm"))
