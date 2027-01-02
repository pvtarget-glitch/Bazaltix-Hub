"""Private index for trusted local backups. No caller-supplied paths or shell commands."""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import time
from contextlib import closing, contextmanager
from pathlib import Path

GIB = 1024**3
PAGE = 25
DEFAULT = dict(enabled=False, keep=7, days=30)
PATTERN = r"[0-9]{8}-[0-9]{6}-[a-f0-9]{8}"


def matches(product, name):
    suffix = r"\.dump" if product == "crm" else ""
    return bool(isinstance(name, str) and re.fullmatch(re.escape(product)+"-"+PATTERN+suffix, name))


def regular(path):
    item = path.lstat()
    if not stat.S_ISREG(item.st_mode) or item.st_nlink != 1:
        raise ValueError("Нужен обычный файл без ссылок")
    return item


def inspect(path):
    """Fingerprint filesystem metadata without exposing filenames or reading customer data."""
    fingerprint = hashlib.sha256()
    size = 0

    def add(p, s):
        nonlocal size
        fingerprint.update(repr((p.relative_to(path.parent).as_posix(), s.st_ino, s.st_size,
                                 s.st_mtime_ns, s.st_ctime_ns, s.st_mode, s.st_dev)).encode())
        if stat.S_ISREG(s.st_mode):
            size += s.st_size

    if path.suffix == ".dump":
        add(path, regular(path))
        sidecar = path.with_suffix(".sha256")
        add(sidecar, regular(sidecar))
    else:
        device = path.parent.stat().st_dev

        def walk(p):
            s = p.lstat()
            if s.st_dev != device:
                raise ValueError("Вложенный том")
            if stat.S_ISDIR(s.st_mode):
                add(p, s)
                for child in sorted(p.iterdir()):
                    walk(child)
            else:
                add(p, regular(p))

        walk(path)
        if ({p.name for p in path.iterdir()} != {"manifest.json", "payload"} or
                not (path/"manifest.json").is_file() or not (path/"payload/data").is_dir()):
            raise ValueError("Незавершённая копия")
    return fingerprint.hexdigest(), size


def check_dump(path):
    regular(path)
    sidecar = path.with_suffix(".sha256")
    if regular(sidecar).st_size > 512:
        raise ValueError("Повреждён файл контрольной суммы")
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        if stream.read(5) != b"PGDMP":
            raise ValueError("Ожидается дамп PostgreSQL")
        stream.seek(0)
        for block in iter(lambda: stream.read(1024*1024), b""):
            checksum.update(block)
    if sidecar.read_text().split() != [checksum.hexdigest(), path.name]:
        raise ValueError("Контрольная сумма дампа не совпадает")


class Vault:
    def __init__(self, base, state, products):
        self.base, self.products = Path(base), products
        self.db = Path(state)/"vault.sqlite"
        if self.db.parent.is_symlink() or self.db.is_symlink():
            raise ValueError("Проверьте каталог .agent")
        self.db.parent.mkdir(exist_ok=True, mode=0o700)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS copies(name TEXT PRIMARY KEY, created INTEGER,
                    stamp TEXT, verified INTEGER, managed INTEGER, pinned INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS retention(product TEXT PRIMARY KEY,
                    enabled INTEGER, keep INTEGER, days INTEGER);
                CREATE TABLE IF NOT EXISTS limits(id INTEGER PRIMARY KEY, reserve INTEGER);
            """)

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def location(self):
        if self.base.is_symlink() or (self.base.exists() and not self.base.is_dir()):
            raise ValueError("Проверьте каталог копий")
        return self.base if self.base.exists() else self.base.parent

    def space(self):
        usage = shutil.disk_usage(self.location())
        with self.connection() as db:
            row = db.execute("SELECT reserve FROM limits WHERE id=1").fetchone()
        reserve = row[0] if row else 1
        return dict(total=usage.total, free=usage.free, reserve=reserve, low=usage.free < reserve*GIB)

    def set_reserve(self, reserve):
        if type(reserve) is not int or not 1 <= reserve <= 1024:
            raise ValueError()
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO limits VALUES(1,?)", (reserve,))

    def require_space(self, extra=0):
        space = self.space()
        if space["free"] - extra < space["reserve"]*GIB:
            raise ValueError("Недостаточно места с учётом резерва")

    def path(self, product, name):
        if product not in self.products or not matches(product, name):
            raise ValueError("Неизвестная копия")
        self.location()
        path = self.base/name
        if path.is_symlink() or not path.exists():
            raise ValueError("Копия недоступна")
        return path

    def register(self, product, name, created=False, expected=None):
        path = self.path(product, name)
        stamp, _ = inspect(path)
        if expected and stamp != expected:
            raise ValueError("Копия изменилась во время проверки")
        now = int(time.time())
        with self.connection() as db:
            db.execute("""INSERT INTO copies(name,created,stamp,verified,managed) VALUES(?,?,?,?,?)
                ON CONFLICT(name) DO UPDATE SET stamp=excluded.stamp, verified=excluded.verified,
                managed=CASE WHEN copies.stamp=excluded.stamp THEN copies.managed ELSE 0 END""",
                       (name, now if created else int(path.stat().st_mtime), stamp, now, int(created)))

    def pin(self, product, name, enabled):
        if type(enabled) is not bool:
            raise ValueError()
        path = self.path(product, name)
        inspect(path)
        with self.connection() as db:
            db.execute("""INSERT INTO copies VALUES(?,?,'',0,0,?)
                          ON CONFLICT(name) DO UPDATE SET pinned=excluded.pinned""",
                       (name, int(path.stat().st_mtime), enabled))

    def configure(self, product, enabled, keep, days):
        if (product not in self.products or type(enabled) is not bool or
                type(keep) is not int or not 2 <= keep <= 365 or
                type(days) is not int or not 1 <= days <= 3650):
            raise ValueError()
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO retention VALUES(?,?,?,?)", (product, enabled, keep, days))

    def scan(self, product):
        if product not in self.products:
            raise ValueError()
        self.location()
        with self.connection() as db:
            config = db.execute("SELECT enabled,keep,days FROM retention WHERE product=?", (product,)).fetchone()
            rows = {r["name"]: r for r in db.execute("SELECT * FROM copies WHERE name LIKE ?", (product+"-%",))}
        policy = dict(config or DEFAULT)
        policy["enabled"] = bool(policy["enabled"])
        items = []
        if self.base.exists():
            for path in self.base.iterdir():
                name = path.name
                if not matches(product, name) or path.is_symlink():
                    continue
                stored = rows.get(name)
                try:
                    stamp, size = inspect(path)
                except (ValueError, OSError, RecursionError):
                    stamp, size = "", None
                verified = bool(stamp and stored and stored["stamp"] == stamp)
                try:
                    at = stored["created"] if stored else int(path.lstat().st_mtime)
                except OSError:
                    continue
                items.append(dict(name=name, created=at, size=size, stamp=stamp,
                                  verified=stored["verified"] if verified else 0,
                                  managed=bool(verified and stored["managed"]),
                                  pinned=bool(stored and stored["pinned"]), eligible=False))
        items.sort(key=lambda i: (i["created"],i["name"]), reverse=True)
        cutoff = time.time() - policy["days"]*86400
        managed = [i for i in items if i["managed"] and not i["pinned"]]
        for item in managed[policy["keep"]:]:
            item["eligible"] = item["created"] < cutoff
        return items, policy

    @staticmethod
    def preview(items, policy):
        snapshot = [(i["name"],i["stamp"],i["pinned"],i["managed"],i["eligible"]) for i in items]
        token = hashlib.sha256(json.dumps([policy,snapshot]).encode()).hexdigest()
        return dict(token=token, count=sum(i["eligible"] for i in items),
                    bytes=sum(i["size"] for i in items if i["eligible"]))

    def page(self, product, offset):
        if type(offset) is not int or not 0 <= offset <= 10000000:
            raise ValueError()
        items, policy = self.scan(product)
        preview = self.preview(items, policy)
        page = items[offset:offset+PAGE]
        for row in page:
            row["revision"] = row.pop("stamp")
        return dict(items=page, product=product, policy=policy, preview=preview, pageSize=PAGE,
                    count=len(items), bytes=sum(i["size"] or 0 for i in items), space=self.space())

    def prune(self, product, verify, token=None):
        """Under the host CLI lock. Only previously registered, unchanged data can be removed."""
        if token is None:
            with self.connection() as db:
                if not db.execute("SELECT 1 FROM retention WHERE product=? AND enabled=1",(product,)).fetchone():
                    return 0
        items, policy = self.scan(product)
        plan = self.preview(items, policy)
        if token is None and not policy["enabled"]:
            return 0
        if token is not None and token != plan["token"]:
            raise ValueError("Обновите список перед очисткой")
        if not plan["count"]:
            return 0
        # Revalidate the retained floor as well as every candidate before removing anything.
        for item in items:
            if not item["managed"] or item["pinned"]:
                continue
            path = self.path(product, item["name"])
            if product == "crm":
                check_dump(path)
            else:
                verify(product, path)
        fresh, current = self.scan(product)
        if self.preview(fresh,current) != plan:
            raise ValueError("План очистки изменился")
        for item in reversed(fresh):
            if not item["eligible"]:
                continue
            path = self.path(product, item["name"])
            if inspect(path)[0] != item["stamp"]:
                raise ValueError("Копия изменилась")
            if product == "crm":
                path.unlink()
                path.with_suffix(".sha256").unlink()
            else:
                shutil.rmtree(path)
            with self.connection() as db:
                db.execute("DELETE FROM copies WHERE name=?", (item["name"],))
        return plan["count"]
