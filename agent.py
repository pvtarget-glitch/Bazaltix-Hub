"""Local Linux operator tool for trusted sibling Bazaltix checkouts. No network listener."""
import argparse
import ast
import fcntl
import hashlib
import getpass
import tempfile
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

ROOT=Path(__file__).resolve().parent
BACKUPS=Path.home()/"bazaltix-backups"
NAMES={n.lower():n for n in ("CRM","Forms","Docs","Desk","Portal","Analytics")}
DBS=dict(forms="forms.db",docs="docs.sqlite",desk="desk.sqlite",portal="portal.sqlite",analytics="analytics.sqlite")
TABLES=dict(forms="forms",docs="templates",desk="tickets",portal="clients",analytics="sites")


def call(folder,*args,capture=True):
    mask=0o022 if args[0]=="git" else 0o077
    result=subprocess.run(args,cwd=folder,check=True,text=True,umask=mask,
                          timeout=120 if args[:2]==("git","fetch") else None,
                          stdout=subprocess.PIPE if capture else None)
    if capture:
        return result.stdout.strip()


def report(pid,**fields):
    folder=ROOT/"reports"
    folder.mkdir(exist_ok=True)
    folder.chmod(0o755)
    target=folder/(pid+".json")
    data=json.loads(target.read_text()) if target.exists() else {}
    tmp=target.with_suffix(".tmp")
    tmp.write_text(json.dumps({**data,**fields}))
    tmp.chmod(0o644)
    tmp.replace(target)


def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()


def inventory(folder):
    files={}
    for path in folder.rglob("*"):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError("Недопустимый объект в копии")
        if path.is_file():
            files[str(path.relative_to(folder))]=digest(path)
    return files


def verify(pid,folder):
    payload=folder/"payload"
    record=json.loads((folder/"manifest.json").read_text())
    if record["product"]!=pid or payload.is_symlink() or record["files"]!=inventory(payload):
        raise ValueError("Состав или контрольная сумма копии не совпадает")
    path=payload/"data"/DBS[pid]
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(TABLES[pid],)).fetchone():
            raise ValueError("Копия SQLite повреждена или принадлежит другому приложению")
    if Path(str(path)+"-wal").exists() and Path(str(path)+"-wal").stat().st_size:
        raise ValueError("Есть необработанный WAL, обновление остановлено")


def recover(pid,folder,destination):
    verify(pid,folder)
    shutil.copytree(folder,destination,symlinks=True)
    verify(pid,destination)


def backup(pid,folder):
    BACKUPS.mkdir(mode=0o700,parents=True,exist_ok=True)
    if pid=="crm":
        path=Path(call(folder,sys.executable,"scripts/backup.py","backup","--dir",str(BACKUPS)))
        call(folder,sys.executable,"scripts/backup.py","verify",str(path),capture=False)
    else:
        path=BACKUPS/(pid+time.strftime("-%Y%m%d-%H%M%S-")+secrets.token_hex(4))
        payload=path/"payload"
        data=payload/"data"
        data.mkdir(parents=True)
        cid=call(folder,"docker","compose","ps","-q",pid)
        if not re.fullmatch("[a-f0-9]{12,64}",cid):
            raise ValueError("Ожидается один работающий контейнер "+pid)
        if not (folder/".env").is_file():
            raise ValueError("Не найден .env")
        for name in (".env",".forms-network"):
            if (folder/name).is_file():
                shutil.copyfile(folder/name,payload/name)
        try:
            call(folder,"docker","stop",cid)
            call(folder,"docker","cp",cid+":/app/data/.",str(data))
        finally:
            call(folder,"docker","start",cid)
        manifest=dict(product=pid,commit=call(folder,"git","rev-parse","HEAD"),files=inventory(payload))
        (path/"manifest.json").write_text(json.dumps(manifest))
        verify(pid,path)
    print("Копия проверена",path,flush=True)
    report(pid,backup=int(time.time()),name=path.name)


def check(pid,folder,url):
    if call(folder,"git","branch","--show-current")!="main" or call(folder,"git","status","--porcelain"):
        raise ValueError("Для обновления нужна чистая ветка main")
    call(folder,"git","fetch","--no-tags",url,"refs/heads/main")
    head=call(folder,"git","rev-parse","HEAD")
    tip=call(folder,"git","rev-parse","FETCH_HEAD")
    call(folder,"git","merge-base","--is-ancestor",head,tip)
    compatible=True
    if pid!="crm":
        source=call(folder,"git","show",tip+":main.py")
        tree=ast.parse(source)
        compatible=False
        for fn in tree.body:
            if isinstance(fn,ast.FunctionDef) and fn.name=="manifest":
                for node in ast.walk(fn):
                    if isinstance(node,ast.keyword) and node.arg=="spec":
                        compatible=ast.literal_eval(node.value)=="1.0"
                    if isinstance(node,ast.Dict):
                        for k,v in zip(node.keys,node.values):
                            if isinstance(k,ast.Constant) and k.value=="spec":
                                compatible=ast.literal_eval(v)=="1.0"
    report(pid,checked=int(time.time()),head=head[:10],tip=tip[:10],compatible=compatible)
    if not compatible:
        raise ValueError("Формат манифеста не подтверждён")
    print("Текущий",head,"main",tip)
    return head,tip


CONNECTIONS={"portal:docs","portal:desk","docs:forms","docs:crm","forms:analytics"}


def connect(folder,pid,target):
    if pid+":"+target not in CONNECTIONS:
        raise ValueError("Эта связь настраивается в самом приложении")
    env=folder/".env"
    if env.is_symlink() or not (folder/f"compose.{target}.yaml").is_file():
        raise ValueError("Нужна стандартная установка с поддержкой этой связи")
    original=env.read_text()
    prefix=target.upper()
    if re.search(r"(?m)^\s*(?:export\s+)?"+prefix+r"_(?:URL|NETWORK|KEY)[ \t]*=[ \t]*[^\s#]",original):
        raise ValueError("Подключение уже настроено. Проверьте .env вручную")
    network="bazaltix-"+target+"_default"
    call(folder,"docker","network","inspect",network)
    fields={prefix+"_NETWORK":network}
    if target=="analytics":
        secret=input() if os.environ.get("BZ_AGENT_PIPE")=="1" else getpass.getpass("Ключ Analytics для Forms: ")
        if not re.fullmatch("[a-f0-9]{64}",secret):
            raise ValueError("Ожидается ключ из 64 символов")
        fields.update(ANALYTICS_URL="http://analytics:8130",ANALYTICS_KEY=secret)
    backup(pid,folder)
    if env.read_text()!=original:
        raise ValueError("Файл .env изменился во время копирования")
    lines=[line for line in original.splitlines() if line.partition("=")[0].strip() not in fields]
    lines.extend(k+"="+v for k,v in fields.items())
    def write(value):
        with tempfile.NamedTemporaryFile(mode="w",dir=folder,delete=False) as tmp:
            tmp.write(value)
        os.replace(tmp.name,env)
    write("\n".join(lines)+"\n")
    try:
        call(folder,"./setup.sh",capture=False)
    except (OSError,subprocess.CalledProcessError,KeyboardInterrupt):
        write(original)
        print("Возвращён прежний .env. Запустите ./setup.sh в каталоге продукта.")
        raise


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["connect","install","check","backup","update","verify","restore"])
    parser.add_argument("product",choices=NAMES)
    parser.add_argument("copy",nargs="?",type=Path,help="Путь к копии или целевой продукт для connect")
    args=parser.parse_args()
    action,pid=args.action,args.product
    slug="Bazaltix-"+NAMES[pid]
    folder=ROOT.parent/slug
    url="https://github.com/pvtarget-glitch/"+slug+".git"
    if folder.is_symlink():
        raise ValueError("Нужен обычный каталог проекта")
    if action in ("verify","restore"):
        if not args.copy:
            parser.error("Укажите путь к доверенной копии")
        path=args.copy.resolve()
        if pid=="crm":
            call(folder,sys.executable,"scripts/backup.py",action,str(path),capture=False)
        elif action=="verify":
            verify(pid,path)
            print("Копия проверена")
        else:
            dest=BACKUPS/("recovery-"+pid+"-"+secrets.token_hex(6))
            recover(pid,path,dest)
            print("Изолированная копия без запуска",dest)
        return
    if args.copy and action!="connect":
        parser.error("Лишний аргумент")
    if action=="install":
        if folder.exists():
            raise ValueError("Папка существует. Для обновления используйте update")
        call(ROOT.parent,"git","clone","--branch","main",url,str(folder),capture=False)
    else:
        origin=call(folder,"git","remote","get-url","origin")
        if origin.removesuffix(".git")!=url.removesuffix(".git"):
            raise ValueError("Проверьте HTTPS origin проекта")
        if action=="connect":
            connect(folder,pid,str(args.copy))
            return
        if action=="backup":
            backup(pid,folder)
            return
        head,tip=check(pid,folder,url)
        if action=="check":
            return
        if head==tip:
            print("Локальная ветка актуальна. Для повторной сборки используйте ./setup.sh или docker compose up -d --build в каталоге приложения.")
            return
        backup(pid,folder)
        call(folder,"git","merge","--ff-only",tip,capture=False)
    command=["docker","compose","up","-d","--build"] if pid=="crm" else ["./setup.sh"]
    call(folder,*command,capture=False)
    report(pid,head=call(folder,"git","rev-parse","HEAD")[:10],tip=call(folder,"git","rev-parse","HEAD")[:10],
           checked=int(time.time()),compatible=True)


if __name__=="__main__":
    try:
        os.umask(0o077)
        with (ROOT/".agent.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            main()
    except (ValueError,OSError,sqlite3.Error,subprocess.SubprocessError,KeyError) as error:
        sys.exit(str(error))
