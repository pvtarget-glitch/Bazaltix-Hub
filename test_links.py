import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

import agent
import bridge
import main


class Links(unittest.TestCase):
    def setUp(self):
        base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder=base/"Bazaltix-Portal"
        self.folder.mkdir()
        (self.folder/"compose.crm.yaml").touch()
        (base/"Bazaltix-CRM"/".git").mkdir(parents=True)
        self.env=self.folder/".env"
        self.env.write_text("OTHER=1\nCRM_KEY=\n")
        self.enterContext(patch.object(agent,"ROOT",base/"hub"))
        self.key="bzk_"+"a"*64
        self.enterContext(patch.dict(os.environ,BZ_AGENT_PIPE="1"))
        self.enterContext(patch("builtins.input",return_value=self.key))
        self.backup=self.enterContext(patch.object(agent,"backup"))

    def test_scoped_key(self):
        def call(folder,*args,**kwargs):
            self.assertNotIn(self.key,str(args))
            if args[0]=="git":
                return "https://github.com/pvtarget-glitch/Bazaltix-CRM.git"
            if "psql" in args:
                return "orders:status\norders:documents"
        with patch.object(agent,"call",side_effect=call):
            with self.assertRaises(ValueError):
                agent.connect(self.folder,"desk","crm")
            self.backup.assert_not_called()
            agent.connect(self.folder,"portal","crm")
            self.assertEqual(self.env.stat().st_mode&0o777,0o600)
            self.assertIn("CRM_KEY="+self.key,self.env.read_text())
            self.assertIn("CRM_NETWORK=bazaltix-crm_default",self.env.read_text())
            with self.assertRaises(ValueError):
                agent.connect(self.folder,"portal","crm")
        self.backup.assert_called_once()

    def test_existing_forms_network(self):
        (self.folder/".forms-network").write_text("custom")
        with self.assertRaises(ValueError):
            agent.connect(self.folder,"forms","crm")
        self.backup.assert_not_called()

    def test_docker_networks(self):
        with patch.object(bridge.sp,"run") as run:
            run.return_value.stdout="""bazaltix-crm|db|red
bazaltix-crm|api|blue
bazaltix-portal|portal|red,blue
bazaltix-forms|forms|red
bazaltix-desk|desk|red
bazaltix-desk|desk|blue
unrelated|api|private"""
            result=bridge.dispatch({"op":"networks"})["networks"]
            self.assertEqual(result,{"portal:crm":"shared","forms:crm":"separate"})
            run.side_effect=OSError()
            self.assertEqual(bridge.dispatch({"op":"networks"})["networks"],{})

    def test_changes_dedup_maintenance_limit(self):
        with patch.multiple(main,DB=self.folder/"hub.sqlite",PASSWORD="test-password-for-hub"), \
                patch.object(main,"target",return_value=""),TestClient(main.app),sqlite3.connect(main.DB) as db:
            db.execute("INSERT INTO links VALUES ('forms:crm')")
            rows=[dict(id=i,version="1",status="ok") for i in ("forms","crm")]
            for at in range(25):
                rows[0]["version"]=str(at)
                for _ in range(2):
                    main.observe_links(db,rows,{},at,set())
            main.observe_links(db,rows,{"forms:crm":"shared"},25,{"crm"})
            self.assertEqual(db.execute("SELECT COUNT(*),MIN(at),MAX(at) FROM link_history").fetchone(),(20,5,24))
            main.observe_links(db,rows,{"forms:crm":"shared"},26,set())
            self.assertEqual(db.execute("SELECT network FROM link_history ORDER BY id DESC LIMIT 1").fetchone(),("shared",))
