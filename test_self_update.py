"""Use temporary Git history and a local stand-in for the Docker CLI."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import agent
import self_update as upgrade


class Update(unittest.TestCase):
    def setUp(self):
        base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root=base/"Bazaltix-Hub"
        self.root.mkdir()
        self.enterContext(patch.object(agent,"ROOT",self.root))
        self.enterContext(patch("agent.storage"))
        self.enterContext(patch("pairing.runtime",return_value=([self.root/"compose.yaml"],{})))
        self.upstream=base/"upstream"
        self.upstream.mkdir()
        self.enterContext(patch.dict(os.environ,PATH=str(base)+":"+os.environ["PATH"],HOME=str(base)))
        cli=base/"docker"
        cli.write_text("""#!/bin/sh
set -eu
case "$*" in
  *"ps -q"*) echo id ;;
  *".Config.Image"*) echo bazaltix-hub-hub ;;
  *".Image"*) printf 'sha256:%064d\\n' 0 ;;
  *"copy.serialize"*) python3 -c 'import sqlite3,sys;db=sqlite3.connect(":memory:");db.execute("create table current(id)");sys.stdout.buffer.write(db.serialize())' ;;
  *"api/health"*) cat "$HOME/version" ;;
  "build "*) tar -tf - | grep -q main.py ;;
  "tag sha256:"*) echo 0.27.0 > "$HOME/version" ;;
  "tag "*) echo 0.28.0 > "$HOME/version" ;;
  *" up "*|"image rm "*) ;;
  *) exit 99 ;;
esac
""")
        cli.chmod(0o700)
        self.git("init","-b","main","-q")
        self.git("remote","add","origin",upgrade.ORIGIN+".git")
        self.commit("0.27.0")
        self.git("clone","-q",str(self.root),str(self.upstream))
        self.commit("0.28.0",True)
        (self.root/".env").write_text("ADMIN_PASSWORD=test\n")
        original=upgrade.command
        def local(*args,**kwargs):
            if args[:2]==("git","fetch"):
                self.assertEqual(args[3],upgrade.ORIGIN+".git")
                args=(*args[:3],str(self.upstream),*args[4:])
            return original(*args,**kwargs)
        self.enterContext(patch.object(upgrade,"command",side_effect=local))

    def git(self,*args,remote=False):
        subprocess.run(["git",*args],cwd=self.upstream if remote else self.root,check=True)

    def commit(self,v,remote=False):
        folder=self.upstream if remote else self.root
        (folder/"main.py").write_text('VERSION = "'+v+'"\n')
        (folder/".gitignore").write_text(".env\n.agent/\n")
        self.git("add",".",remote=remote)
        self.git("-c","user.name=Test","-c","user.email=test@example.invalid","commit","-qm",v,remote=remote)

    def test_confirmed(self):
        info=upgrade.check()
        self.assertEqual(upgrade.apply(1,info["approval"]),"verified")
        self.assertEqual(upgrade.clean(),info["tip"])
        self.assertEqual(upgrade.check()["approval"],"")
        backup=self.root/".agent/updates/1"
        self.assertTrue((backup/"hub.sqlite").stat().st_size)
        self.assertEqual((backup/".env").stat().st_mode & 0o777,0o600)

    def test_stale_and_failed_launch(self):
        old=upgrade.check()
        self.commit("0.29.0",True)
        self.assertEqual(upgrade.apply(1,old["approval"]),"changed")
        self.assertEqual(upgrade.apply(2,upgrade.check()["approval"]),"restored")
        self.assertEqual(upgrade.clean(),old["head"])

    def test_manual(self):
        (self.upstream/"compose.yaml").touch()
        self.commit("0.29.0",True)
        self.assertEqual(upgrade.check()["approval"],"")
        (self.root/"main.py").write_text("# local edit")
        with self.assertRaises(ValueError):
            upgrade.check()
