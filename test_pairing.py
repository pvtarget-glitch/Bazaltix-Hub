import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import agent
import bridge
import pair
import pairing


class PairingTests(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.hub=root/"Bazaltix-Hub"
        self.apps=[root/"Bazaltix-Docs",root/"Bazaltix-Desk"]
        self.ids=["docs","desk"]
        self.enterContext(patch.object(agent,"ROOT",self.hub))
        for folder in [self.hub,*self.apps]:
            folder.mkdir()
            (folder/".git").mkdir()
            (folder/"compose.yaml").write_text("BAZALTIX_HUB_KEY BAZALTIX_HUB_ORIGIN")
            (folder/"setup.sh").touch()
            (folder/".env").write_text("OTHER=keep\n")
        def command(folder,*args,**kwargs):
            if "remote" in args:
                return "https://github.com/pvtarget-glitch/"+folder.name+".git"
            return ""
        self.enterContext(patch.object(pairing,"command",side_effect=command))
        def runtime(folder,service):
            text=(folder/".env").read_text()
            return [folder/"compose.yaml"],dict(x.split("=",1) for x in text.splitlines())
        self.enterContext(patch.object(pairing,"runtime",side_effect=runtime))
        self.restart=self.enterContext(patch.object(pairing,"restart"))

    def test_batch_and_secret_isolation(self):
        self.assertEqual(pairing.transact(self.ids,True,1),"verified")
        self.assertEqual(self.restart.call_count,3)
        text=(self.hub/".env").read_text()
        self.assertNotEqual(pair.get(text,"SSO_DOCS_KEY"),pair.get(text,"SSO_DESK_KEY"))
        view=bridge.dispatch({"op":"pairings"})
        for pid in self.ids:
            self.assertEqual(view["states"][pid],"on")
            self.assertNotIn(pair.get(text,"SSO_"+pid.upper()+"_KEY"),str(view))
        self.assertEqual(pairing.transact(self.ids,True,2),"changed")
        self.assertEqual(pairing.transact(["docs"],False,3),"verified")
        self.assertEqual((self.apps[0]/".env").read_text(),"OTHER=keep\n")
        self.assertEqual(pairing.inventory()["desk"],"on")
        backup=next((self.hub/".agent/pairing").glob("3-*/Bazaltix-Hub.env"))
        self.assertEqual(backup.read_text(),text)
        self.assertEqual(backup.stat().st_mode & 0o777,0o600)

    def test_rollback_after_hub_failure(self):
        self.restart.side_effect=[None,None,OSError(),None,None,None]
        self.assertEqual(pairing.transact(self.ids,True,4),"restored")
        self.assertEqual(self.restart.call_count,6)
        for folder in [self.hub,*self.apps]:
            self.assertEqual((folder/".env").read_text(),"OTHER=keep\n")

    def test_failed_rollback(self):
        self.restart.side_effect=OSError()
        self.assertEqual(pairing.transact(self.ids,True,5),"manual")

    def test_conflict_blocks_whole_batch(self):
        (self.apps[1]/".env").write_text("BAZALTIX_HUB_KEY=invalid\n")
        self.assertEqual(pairing.transact(self.ids,True,6),"changed")
        self.restart.assert_not_called()

    def test_reject_unsafe_request(self):
        for ids in [[],["all"],["docs","docs"],["../other"],[[]]]:
            with self.assertRaises(ValueError):
                bridge.dispatch(dict(op="pair",products=ids,enable=True))
