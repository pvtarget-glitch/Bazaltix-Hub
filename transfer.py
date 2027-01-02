"""Private, bounded transfer of trusted Bazaltix vault snapshots."""
import base64
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

import agent
import settings
import vault

LIMIT=256*1024*1024
BLOCK=192*1024


def spool():
    agent.storage().location()
    root=agent.BACKUPS/".transfer"
    if root.is_symlink():
        raise ValueError()
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    for path in root.iterdir():
        if re.fullmatch(r"[a-f0-9]{32}\.(in|out)",path.name) and path.lstat().st_mtime<time.time()-86400:
            path.unlink(missing_ok=True)
    return root


def file(key,suffix):
    if not isinstance(key,str) or not re.fullmatch("[a-f0-9]{32}",key):
        raise ValueError()
    path=spool()/(key+suffix)
    vault.regular(path)
    return path


def chunk(key,offset,data):
    if type(offset) is not int or not 0<=offset<=LIMIT:
        raise ValueError()
    if data is None:
        with file(key,".out").open("rb") as stream:
            stream.seek(offset)
            return dict(data=base64.b64encode(stream.read(BLOCK)).decode())
    raw=base64.b64decode(data,validate=True)
    if not 0<len(raw)<=BLOCK or offset+len(raw)>LIMIT:
        raise ValueError()
    agent.storage().require_space(len(raw))
    if not key and offset==0:
        key=secrets.token_hex(16)
        path=spool()/(key+".in")
        path.touch(mode=0o600,exist_ok=False)
    path=file(key,".in")
    if path.stat().st_size!=offset:
        raise ValueError()
    with path.open("ab") as stream:
        stream.write(raw)
    return dict(key=key)


def crypt(source,target,password,decrypt=False):
    if not 12<=len(password)<=128 or any(c in password for c in "\n\r\0"):
        raise ValueError()
    with tempfile.TemporaryDirectory() as home:
        args=["gpg","--no-options","--homedir",home,"--batch","--no-tty","--pinentry-mode","loopback",
              "--passphrase-fd","0","--no-symkey-cache","--status-fd","1","--output",str(target)]
        if decrypt:
            args+=["--max-output",str(min(LIMIT,source.stat().st_size)),"--decrypt"]
        else:
            args+=["--symmetric","--cipher-algo","AES256","--compress-algo","none","--force-mdc",
                   "--s2k-mode","3","--s2k-digest-algo","SHA256","--s2k-count","65011712"]
        status=subprocess.run(args+[str(source)],input=password.encode()+b"\n",stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,timeout=300,check=True).stdout.splitlines()
        if decrypt and b"[GNUPG:] GOODMDC" not in status:
            raise ValueError()
        if target.stat().st_size>LIMIT:
            raise ValueError()


def check_links(products,links):
    if (not isinstance(links,list) or len(links)>24 or any(not isinstance(p,str)
            or p.count(":")!=1 or not set(p.split(":"))<=set(products) for p in links)):
        raise ValueError()


def export(items,links,password):
    store=agent.storage()
    if not isinstance(items,dict) or not 1<=len(items)<=len(agent.NAMES) or not items.keys()<=agent.NAMES.keys():
        raise ValueError()
    check_links(items,links)
    root=spool()
    key=secrets.token_hex(16)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        plain=Path(tmp)/"set.zip"
        names={}
        with zipfile.ZipFile(plain,"x") as z:
            for pid,pair in items.items():
                if pair==[]:
                    path=agent.backup(pid,settings.project(pid))
                else:
                    name,revision=pair
                    path=store.path(pid,name)
                    if vault.inspect(path)[0]!=revision:
                        raise ValueError()
                stamp,size=vault.inspect(path)
                if size+z.fp.tell()>LIMIT-4096:
                    raise ValueError()
                store.require_space(size*2+z.fp.tell()+4096)
                names[pid]=path.name
                if pid=="crm":
                    vault.check_dump(path)
                    files=[path,path.with_suffix(".sha256")]
                else:
                    agent.verify(pid,path)
                    files=path.rglob("*")
                for f in files:
                    if f.is_symlink() or len(z.filelist)>=20000:
                        raise ValueError()
                    if f.is_file() or f.is_dir():
                        z.write(f,f.relative_to(agent.BACKUPS))
                if vault.inspect(path)[0]!=stamp:
                    raise ValueError()
            z.writestr("bundle.json",json.dumps(dict(format=1,copies=names,links=links)))
        if plain.stat().st_size>LIMIT-1024:
            raise ValueError()
        store.require_space(plain.stat().st_size+1024)
        encrypted=Path(tmp)/"set.gpg"
        crypt(plain,encrypted,password)
        size=encrypted.stat().st_size
        encrypted.rename(root/(key+".out"))
    return dict(key=key,size=size,products=list(items),links=links)


def unpack(plain,stage):
    with zipfile.ZipFile(plain) as z:
        if len(z.filelist)>20001 or z.getinfo("bundle.json").file_size>4096:
            raise ValueError()
        if sum(f.file_size for f in z.filelist)>LIMIT:
            raise ValueError()
        if any(f.compress_type!=zipfile.ZIP_STORED or f.file_size!=f.compress_size for f in z.filelist):
            raise ValueError()
        meta=json.loads(z.read("bundle.json"))
        names=meta["copies"]
        if (meta["format"]!=1 or not isinstance(names,dict) or not names or
                any(p not in agent.NAMES or not vault.matches(p,n) for p,n in names.items())):
            raise ValueError()
        check_links(names,meta["links"])
        seen=set()
        for entry in z.filelist:
            filename=entry.filename.rstrip("/")
            parts=filename.split("/")
            if (filename in seen or any(p in ("",".","..") for p in parts)
                    or "\\" in filename or len(parts)>64 or filename!=entry.orig_filename.rstrip("/")):
                raise ValueError()
            seen.add(filename)
            if filename=="bundle.json":
                continue
            if parts[0] not in names.values() and not ("crm" in names and filename==names["crm"][:-5]+".sha256"):
                raise ValueError()
            dest=stage/filename
            if entry.is_dir():
                dest.mkdir(parents=True,exist_ok=True)
            else:
                dest.parent.mkdir(parents=True,exist_ok=True)
                with z.open(entry) as src,dest.open("xb") as out:
                    shutil.copyfileobj(src,out)
        for pid,name in names.items():
            path=stage/name
            vault.inspect(path)
            if pid=="crm":
                vault.check_dump(path)
            else:
                agent.verify(pid,path)
    return names,meta["links"]


def receive(key,password):
    source=file(key,".in")
    agent.storage().require_space(source.stat().st_size*2+4096)
    with tempfile.TemporaryDirectory(dir=source.parent) as tmp:
        plain=Path(tmp)/"set.zip"
        crypt(source,plain,password,True)
        stage=Path(tmp)/"copies"
        stage.mkdir()
        agent.storage().require_space(plain.stat().st_size)
        names,links=unpack(plain,stage)
        copies={}
        for pid,name in names.items():
            src=stage/name
            dest=agent.BACKUPS/(pid+time.strftime("-%Y%m%d-%H%M%S-")+secrets.token_hex(4)+(".dump" if pid=="crm" else ""))
            if os.path.lexists(dest) or os.path.lexists(dest.with_suffix(".sha256")):
                raise ValueError()
            if pid=="crm":
                digest=src.with_suffix(".sha256").read_text().split()[0]
                with dest.with_suffix(".sha256").open("x") as out:
                    out.write(digest+"  "+dest.name+"\n")
            src.rename(dest)
            revision,size=vault.inspect(dest)
            copies[pid]=dict(name=dest.name,size=size,revision=revision,source=name)
        source.unlink()
        return dict(copies=copies,links=links)
