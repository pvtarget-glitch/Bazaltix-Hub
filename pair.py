"""Configure optional, per-product SSO for trusted sibling Compose projects."""
import argparse
import os
import re
import secrets
import subprocess
import tempfile
from urllib.parse import urlsplit

import agent


def read(path):
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError(f"Недопустимая ссылка {path}")
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_uid != os.getuid():
        raise ValueError(f"Проверьте владельца {path}")
    return path.read_text()


def get(text, key, default=""):
    lines = [line.strip() for line in text.splitlines()
             if re.match(r"^\s*(?:export\s+)?" + key + r"\b", line)]
    if not lines:
        return default
    if len(lines) != 1 or not lines[0].startswith(key+"="):
        raise ValueError(f"Используйте одну запись {key}=значение")
    return lines[0].split("=",1)[1]


def update(text, key, value):
    get(text, key)
    lines = [line for line in text.splitlines(keepends=True) if not line.lstrip().startswith(key+"=")]
    text = "".join(lines)
    if value:
        text += ("" if not text or text.endswith("\n") else "\n")+key+"="+value+"\n"
    return text


def write(path, text):
    if text is None:
        path.unlink()
        return
    with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,delete=False) as out:
        try:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
            os.replace(out.name,path)
        finally:
            if os.path.exists(out.name):
                os.unlink(out.name)


def plan(action, ids):
    root = agent.ROOT
    env = root/".env"
    hub = read(env)
    if not hub:
        raise ValueError("Сначала запустите ./setup.sh в Hub")
    origin = get(hub,"HUB_ORIGIN","http://127.0.0.1:"+get(hub,"HUB_PORT","8140")).rstrip("/")
    url = urlsplit(origin)
    if (not re.fullmatch(r"https?://[a-z0-9.-]+(:[0-9]{1,5})?",origin) or url.port==0 or
            (url.scheme=="http" and url.hostname not in ("localhost","127.0.0.1"))):
        raise ValueError("Проверьте HUB_ORIGIN")
    before = {env:hub}
    after = {}
    projects = []
    for pid,name in agent.NAMES.items():
        folder = root.parent/("Bazaltix-"+name)
        if pid not in ids and ("all" not in ids or not folder.exists()):
            continue
        path = folder/".env"
        before[path] = read(path)
        text = before[path] or ""
        var = "SSO_"+pid.upper()+"_KEY"
        secret = get(hub,var)
        other = get(text,"BAZALTIX_HUB_KEY")
        issuer = get(text,"BAZALTIX_HUB_ORIGIN")
        valid = bool(secret and secret==other and issuer==origin and re.fullmatch("[0-9a-f]{64}",secret))
        if action=="status":
            print(name, "настроено" if valid else "проверьте .env" if secret or other or issuer else "отключено")
            continue
        compose = folder/"compose.yaml"
        if (not compose.is_file() or compose.is_symlink() or "BAZALTIX_HUB_KEY" not in compose.read_text()
                or (pid!="crm" and (not text or (folder/"setup.sh").is_symlink() or not (folder/"setup.sh").is_file()))):
            raise ValueError(f"Сначала обновите и установите {name}")
        if (other or secret or issuer) and not valid:
            raise ValueError(f"{name} · ключи или адрес Hub не совпадают. Проверьте .env")
        if action=="enable":
            secret = secret or secrets.token_hex(32)
        else:
            secret = ""
        hub = update(hub,var,secret)
        text = update(text,"BAZALTIX_HUB_KEY",secret)
        after[path] = update(text,"BAZALTIX_HUB_ORIGIN",origin if secret else "")
        projects.append((pid,folder))
    if action=="status":
        return
    if not projects:
        raise ValueError("Не найдены приложения")
    after[env] = hub
    return before,after,projects


def configure(action, ids, apply=False):
    prepared=plan(action,ids)
    if not prepared:
        return
    before,after,projects=prepared
    root=agent.ROOT
    done = []
    try:
        for path,text in after.items():
            if read(path)!=before[path]:
                raise ValueError(f"Файл изменён {path}")
            if text!=(before[path] or ""):
                write(path,text)
                done.append(path)
    except Exception:
        for path in reversed(done):
            write(path,before[path])
        raise
    print("Настройки сохранены. Для пересборки повторите с --apply." if not apply else "Настройки сохранены. Пересборка…",flush=True)
    if apply:
        build = ["docker","compose","up","-d","--build"]
        for pid,folder in projects:
            subprocess.run(build if pid=="crm" else ["./setup.sh"],cwd=folder,check=True)
        subprocess.run(build,cwd=root,check=True)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["enable","disable","status"])
    parser.add_argument("products",nargs="+",choices=[*agent.NAMES,"all"])
    parser.add_argument("--apply",action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        with agent.operation_lock():
            configure(args.action,args.products,args.apply)
    except BlockingIOError:
        parser.error("Дождитесь завершения операции агента")
    except subprocess.CalledProcessError:
        parser.error("Пересборка не завершена. Исправьте ошибку и повторите команду с --apply")
    except (OSError,ValueError) as error:
        parser.error(str(error))
