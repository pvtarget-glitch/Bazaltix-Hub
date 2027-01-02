"""Local Linux operator tool for trusted sibling Bazaltix checkouts. No network listener."""
import argparse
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
from contextlib import closing, contextmanager
from pathlib import Path
import compatibility
import rehearsal
import vault

ROOT=Path(__file__).resolve().parent
BACKUPS=Path.home()/"bazaltix-backups"
NAMES={n.lower():n for n in ("CRM","Forms","Docs","Desk","Portal","Analytics","Monitor","Flow","Notify")}
DBS=dict(forms="forms.db",docs="docs.sqlite",desk="desk.sqlite",portal="portal.sqlite",analytics="analytics.sqlite",monitor="monitor.sqlite",flow="flow.sqlite",notify="notify.sqlite")
TABLES=dict(forms="forms",docs="templates",desk="tickets",portal="clients",analytics="sites",monitor="monitors",flow="rules",notify="rules")


def storage():
    return vault.Vault(BACKUPS, ROOT/".agent", NAMES)


@contextmanager
def operation_lock():
    with (ROOT/".agent.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield


def call(folder,*args,capture=True):
    mask=0o022 if args[0]=="git" else 0o077
    result=subprocess.run(args,cwd=folder,check=True,text=True,umask=mask,
                          timeout=120 if args[:2]==("git","fetch") else None,
                          stdout=subprocess.PIPE if capture else None,
                          stderr=subprocess.DEVNULL if os.environ.get("BZ_HUB_SERVICE")=="1" else None)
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
    if folder.is_symlink() or (folder/"manifest.json").is_symlink():
        raise ValueError("Недопустимая ссылка")
    record=json.loads((folder/"manifest.json").read_text())
    if (not isinstance(record,dict) or record.get("product")!=pid or payload.is_symlink() or not (payload/".env").is_file()
            or record["files"]!=inventory(payload)):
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


def trial(pid,folder,revision,path):
    stamp,size=vault.inspect(path)
    storage().require_space(size)
    if pid=="crm":
        vault.check_dump(path)
    else:
        verify(pid,path)
    result=rehearsal.run(folder,revision,pid,path,DBS,TABLES)
    storage().register(pid,path.name,expected=stamp)
    return result


def archive(pid,action,subject,expected=None):
    """Browser jobs accept a validated basename or a cleanup preview token only."""
    store=storage()
    if action=="clean":
        return dict(removed=store.prune(pid,verify,subject))
    if action=="trial":
        path=store.path(pid,subject)
        folder=ROOT.parent/("Bazaltix-"+NAMES[pid])
        if (folder.is_symlink() or not (folder/".git").is_dir() or
                call(folder,"git","remote","get-url","origin").removesuffix(".git")!=
                "https://github.com/pvtarget-glitch/"+folder.name or
                call(folder,"git","branch","--show-current")!="main" or call(folder,"git","status","--porcelain")):
            raise ValueError("Нужна чистая установка main")
        return trial(pid,folder,call(folder,"git","rev-parse","HEAD"),path)
    if action not in ("verify","restore"):
        raise ValueError()
    path=store.path(pid,subject)
    stamp,size=vault.inspect(path)
    if expected is not None and stamp!=expected:
        raise ValueError("Копия изменилась")
    if action=="restore":
        store.require_space(size)
        with store.connection() as db:
            if not db.execute("SELECT 1 FROM copies WHERE name=? AND stamp=? AND verified>0",
                              (subject,stamp)).fetchone():
                raise ValueError("Сначала проверьте копию")
    result={}
    if pid=="crm":
        folder=ROOT.parent/"Bazaltix-CRM"
        script=folder/"scripts/backup.py"
        if (folder.is_symlink() or not script.is_file() or script.resolve()!=script
                or call(folder,"git","remote","get-url","origin").removesuffix(".git")!=
                "https://github.com/pvtarget-glitch/Bazaltix-CRM"):
            raise ValueError("Проверьте установку CRM")
        store.require_space()
        vault.check_dump(path)
        output=call(folder,sys.executable,"scripts/backup.py",action,str(path))
        if action=="restore":
            project=re.search(r"^Проект (crm-copy-[0-9a-f]{20})$",output,re.M)
            if not project:
                raise ValueError("Невозможно определить проект восстановления")
            result["project"]=project[1]
    elif action=="verify":
        verify(pid,path)
    else:
        destination=BACKUPS/("recovery-"+pid+"-"+secrets.token_hex(6))
        recover(pid,path,destination)
        result["directory"]=destination.name
    store.register(pid,subject,expected=stamp)
    return result


def backup(pid,folder,stopped=None,version=None):
    store=storage()
    store.require_space()
    BACKUPS.mkdir(mode=0o700,parents=True,exist_ok=True)
    if pid=="crm":
        path=Path(call(folder,sys.executable,"scripts/backup.py","backup","--dir",str(BACKUPS)))
        if path!=store.path(pid,path.name):
            raise ValueError("Неизвестный путь копии CRM")
        vault.check_dump(path)
        call(folder,sys.executable,"scripts/backup.py","verify",str(path),capture=False)
    else:
        path=BACKUPS/(pid+time.strftime("-%Y%m%d-%H%M%S-")+secrets.token_hex(4))
        payload=path/"payload"
        data=payload/"data"
        cid=stopped or call(folder,"docker","compose","ps","-q",pid)
        if not re.fullmatch("[a-f0-9]{12,64}",cid):
            raise ValueError("Ожидается один работающий контейнер "+pid)
        if not stopped:
            try:
                script="import ast;print(next(ast.literal_eval(n.value) for n in ast.parse(open('main.py').read()).body if isinstance(n,ast.Assign) and getattr(n.targets[0],'id',None)=='VERSION'))"
                candidate=call(folder,"docker","exec",cid,"python","-c",script)
                compatibility.version(candidate)
                version=candidate
            except (ValueError,OSError,subprocess.SubprocessError):
                pass
        if not (folder/".env").is_file():
            raise ValueError("Не найден .env")
        data.mkdir(parents=True)
        for name in (".env",".forms-network"):
            if (folder/name).is_file():
                shutil.copyfile(folder/name,payload/name)
        try:
            if not stopped:
                call(folder,"docker","stop",cid)
            call(folder,"docker","cp",cid+":/app/data/.",str(data))
        finally:
            if not stopped:
                call(folder,"docker","start",cid)
        manifest=dict(product=pid,commit=call(folder,"git","rev-parse","HEAD"),files=inventory(payload))
        if version:
            manifest["version"]=version
        (path/"manifest.json").write_text(json.dumps(manifest))
        verify(pid,path)
    store.register(pid,path.name,created=True)
    print("Копия проверена",path,flush=True)
    report(pid,backup=int(time.time()),name=path.name)
    return path


def check(pid,folder,url):
    if call(folder,"git","branch","--show-current")!="main" or call(folder,"git","status","--porcelain"):
        report(pid,checked=int(time.time()),head="",tip="",approval="",compatible=False,reason="git")
        raise ValueError("Для обновления нужна чистая ветка main")
    call(folder,"git","fetch","--no-tags",url,"refs/heads/main")
    head=call(folder,"git","rev-parse","HEAD")
    tip=call(folder,"git","rev-parse","FETCH_HEAD")
    call(folder,"git","merge-base","--is-ancestor",head,tip)
    audit=compatibility.inspect(pid,head,tip,lambda *args:call(folder,"git",*args))
    compatible=not audit["reason"]
    report(pid,checked=int(time.time()),head=head[:10],tip=tip[:10],compatible=compatible,
           approval=head+":"+tip,trial=None,**audit)
    if not compatible:
        raise ValueError("Проверьте совместимость перед обновлением · "+audit["reason"])
    print("Текущий",head,"main",tip)
    return head,tip


CONNECTIONS={"portal:docs","portal:desk","docs:forms","docs:crm","forms:analytics",
             "portal:crm","desk:crm","forms:crm"}
CRM_SCOPES={"portal":{"orders:status"},"desk":{"orders:create","orders:status"}}


def crm_key(pid):
    key=input() if os.environ.get("BZ_AGENT_PIPE")=="1" else getpass.getpass("Ключ CRM: ")
    if not re.fullmatch("bzk_[a-f0-9]{64}",key):
        raise ValueError("Неверный формат ключа CRM")
    crm=ROOT.parent/"Bazaltix-CRM"
    if (crm.is_symlink() or not (crm/".git").is_dir() or
        call(crm,"git","remote","get-url","origin").removesuffix(".git")!="https://github.com/pvtarget-glitch/Bazaltix-CRM"):
        raise ValueError("Проверьте установку CRM")
    digest=hashlib.sha256(key.encode()).hexdigest()
    sql=f"SELECT unnest(scopes) FROM integration_keys WHERE digest='{digest}'"
    scopes=set(call(crm,"docker","compose","exec","-T","db","psql","-XAt","-U","crm","-d","crm","-c",sql).splitlines())
    required=CRM_SCOPES[pid]
    allowed=required|({"orders:documents"} if pid=="portal" else set())
    if not required<=scopes<=allowed:
        raise ValueError("Проверьте права отдельного ключа CRM для "+NAMES[pid])
    return key


def connect(folder,pid,target):
    if pid+":"+target not in CONNECTIONS:
        raise ValueError("Эта связь настраивается в самом приложении")
    env=folder/".env"
    if env.is_symlink() or not (folder/f"compose.{target}.yaml").is_file():
        raise ValueError("Нужна стандартная установка с поддержкой этой связи")
    marker=folder/".forms-network"
    if pid=="forms" and target=="crm" and (marker.is_symlink() or marker.exists()):
        raise ValueError("Проверьте существующий файл .forms-network")
    original=env.read_text()
    prefix=target.upper()
    if re.search(r"(?m)^\s*(?:export\s+)?"+prefix+r"_(?:URL|NETWORK|KEY)[ \t]*=[ \t]*[^\s#]",original):
        raise ValueError("Подключение уже настроено. Проверьте .env вручную")
    network="bazaltix-"+target+"_default"
    call(folder,"docker","network","inspect",network)
    fields={prefix+"_NETWORK":network}
    if target=="crm" and pid in CRM_SCOPES:
        fields["CRM_KEY"]=crm_key(pid)
    if target=="analytics":
        secret=input() if os.environ.get("BZ_AGENT_PIPE")=="1" else getpass.getpass("Ключ Analytics для Forms: ")
        if not re.fullmatch("[a-f0-9]{64}",secret):
            raise ValueError("Ожидается ключ из 64 символов")
        fields.update(ANALYTICS_URL="http://analytics:8130",ANALYTICS_KEY=secret)
    backup(pid,folder)
    if env.is_symlink() or env.read_text()!=original:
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
    parser.add_argument("action",choices=["connect","install","check","backup","update","verify","restore","trial"])
    parser.add_argument("product",choices=NAMES)
    parser.add_argument("copy",nargs="?",type=Path,help="Путь к копии или целевой продукт для connect")
    args=parser.parse_args()
    action,pid=args.action,args.product
    slug="Bazaltix-"+NAMES[pid]
    folder=ROOT.parent/slug
    url="https://github.com/pvtarget-glitch/"+slug+".git"
    if folder.is_symlink():
        raise ValueError("Нужен обычный каталог проекта")
    if action=="trial":
        if not args.copy or args.copy.parent!=Path("."):
            parser.error("Укажите имя копии из хранилища Hub")
        print(json.dumps(archive(pid,action,args.copy.name)))
        return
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
            removed=storage().prune(pid,verify)
            if removed:
                print("Удалено старых копий",removed)
            return
        try:
            head,tip=check(pid,folder,url)
        except (OSError,subprocess.SubprocessError):
            report(pid,checked=int(time.time()),head="",tip="",approval="",compatible=False,reason="git")
            raise
        if action=="check":
            return
        if os.getenv("BZ_AGENT_PIPE")=="1" and os.getenv("BZ_APPROVAL")!=head+":"+tip:
            raise ValueError("Изменения обновились. Проверьте версию ещё раз")
        if head==tip:
            print("Локальная ветка актуальна. Для повторной сборки используйте ./setup.sh или docker compose up -d --build в каталоге приложения.")
            return
        path=backup(pid,folder)
        job=os.environ.get("BZ_TRIAL_JOB","")
        report(pid,trial={"state":"running","commit":tip[:10],"job":job})
        try:
            result=trial(pid,folder,tip,path)
        except Exception:
            report(pid,trial={"state":"error","commit":tip[:10],"job":job})
            raise
        report(pid,trial={"state":"done","job":job,**result})
        if (call(folder,"git","branch","--show-current")!="main" or
                call(folder,"git","rev-parse","HEAD")!=head or call(folder,"git","status","--porcelain")):
            raise ValueError("Локальная ветка изменилась во время копирования")
        call(folder,"git","merge","--ff-only",tip,capture=False)
    command=["docker","compose","up","-d","--build"] if pid=="crm" else ["./setup.sh"]
    call(folder,*command,capture=False)
    report(pid,head=call(folder,"git","rev-parse","HEAD")[:10],tip=call(folder,"git","rev-parse","HEAD")[:10],
           checked=int(time.time()),compatible=True)


if __name__=="__main__":
    try:
        os.umask(0o077)
        with operation_lock():
            main()
    except (ValueError,OSError,sqlite3.Error,subprocess.SubprocessError,KeyError) as error:
        sys.exit(str(error))
