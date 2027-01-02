"""Run inside the stopped product's data volume as its unprivileged user."""
import os
import shutil
import sys
import tarfile
from pathlib import Path


def move_all(source,target,skip=None):
    moved=[]
    try:
        for path in list(source.iterdir()):
            if path==skip:
                continue
            dest=target/path.name
            if os.path.lexists(dest):
                raise FileExistsError()
            path.rename(dest)
            moved.append(path)
    except Exception:
        for path in reversed(moved):
            (target/path.name).rename(path)
        raise


def switch(root,token,mode,database,stream=None):
    work=root/(".hub-switch-"+token)
    old=work/"old"
    if mode=="commit":
        if not (work/"active").is_file():
            raise ValueError()
        shutil.rmtree(work)
        return
    if mode=="undo":
        if not work.exists():
            return
        if not (work/"active").is_file():
            raise ValueError()
        failed=work/"failed"
        failed.mkdir()
        move_all(root,failed,work)
        move_all(old,root)
        shutil.rmtree(work)
        return
    if mode!="apply" or any(root.glob(".hub-switch-*")):
        raise ValueError()
    work.mkdir(mode=0o700)
    new=work/"new"
    old.mkdir()
    new.mkdir()
    try:
        with tarfile.open(fileobj=stream,mode="r|") as archive:
            for entry in archive:
                parts=entry.name.split("/")
                if any(p in ("",".","..") for p in parts) or parts[0].startswith(".hub-switch-"):
                    raise ValueError()
                dest=new/entry.name
                if entry.isdir():
                    dest.mkdir(parents=True,exist_ok=True)
                elif entry.isreg():
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    with archive.extractfile(entry) as src,dest.open("xb") as out:
                        shutil.copyfileobj(src,out)
                else:
                    raise ValueError()
        if not (new/database).is_file():
            raise ValueError()
    except Exception:
        shutil.rmtree(work)
        raise
    move_all(root,old,work)
    try:
        (work/"active").touch()
        move_all(new,root)
    except Exception:
        move_all(old,root)
        shutil.rmtree(work)
        raise


if __name__=="__main__":
    os.umask(0o077)
    switch(Path("/live"),sys.argv[1],sys.argv[2],sys.argv[3],sys.stdin.buffer)
