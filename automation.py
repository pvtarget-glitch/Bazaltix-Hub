"""Private host-side schedules and job history. Call under the bridge's single job lock."""
import re
import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta

from agent import NAMES

GRACE = 15 * 60


def validate(product, action, day, clock):
    if (product not in NAMES or action not in ("backup", "check") or
            type(day) is not int or not -1 <= day <= 6 or
            not isinstance(clock, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", clock)):
        raise ValueError("Invalid schedule")


def next_run(now, day, clock):
    """Use host wall time for each date (including changes in the UTC offset)."""
    hour, minute = map(int, clock.split(":"))
    local = datetime.fromtimestamp(now)
    slot = local.replace(hour=hour, minute=minute, second=0, microsecond=0, fold=0)
    if day != -1:
        slot += timedelta(days=(day - slot.weekday()) % 7)
    if slot.timestamp() <= now:
        slot += timedelta(days=1 if day == -1 else 7)
    return int(slot.timestamp())


class Store:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS schedules(
                    product TEXT, action TEXT, day INTEGER, clock TEXT, due INTEGER,
                    PRIMARY KEY(product, action));
                CREATE TABLE IF NOT EXISTS jobs(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, product TEXT, action TEXT, target TEXT,
                    scheduled INTEGER, started INTEGER, state TEXT, finished INTEGER);
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value INTEGER);
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}
            if "subject" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN subject TEXT DEFAULT ''")
            if "result" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN result TEXT DEFAULT '{}'")
            self.interrupted = db.execute(
                "UPDATE jobs SET state='interrupted',finished=? WHERE state='running'",
                (int(time.time()),)).rowcount

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def recent(self):
        with closing(self.connect()) as db:
            return [dict(row, result=json.loads(row["result"]))
                    for row in db.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 20")]

    def desktop(self, enabled=None):
        with closing(self.connect()) as db, db:
            if enabled is not None:
                db.execute("INSERT OR REPLACE INTO settings VALUES('desktop',?)", (enabled,))
            row = db.execute("SELECT value FROM settings WHERE key='desktop'").fetchone()
            return bool(row and row[0])

    def configure(self, product, action, day, clock, enabled, now):
        validate(product, action, day, clock)
        if type(enabled) is not bool:
            raise ValueError()
        with closing(self.connect()) as db, db:
            if enabled:
                db.execute("INSERT OR REPLACE INTO schedules VALUES(?,?,?,?,?)",
                           (product, action, day, clock, next_run(now, day, clock)))
            else:
                db.execute("DELETE FROM schedules WHERE product=? AND action=?", (product, action))

    def schedules(self):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute("SELECT * FROM schedules ORDER BY due,action,product")]

    def begin(self, product, action, target, now, slot=None, subject=""):
        # Commit the next occurrence and the job together before starting a process.
        # A crash can interrupt a job, but must never trigger the same backup twice.
        due = 0
        state = "running"
        with closing(self.connect()) as db, db:
            if slot is not None:
                day, clock, due = slot["day"], slot["clock"], slot["due"]
                validate(product, action, day, clock)
                if due > now:
                    raise ValueError()
                changed = db.execute("""UPDATE schedules SET due=? WHERE product=? AND action=?
                                      AND due=? AND day=? AND clock=?""",
                                     (next_run(now, day, clock), product, action, due, day, clock))
                if not changed.rowcount:
                    return None
                if action == "backup" and now - due > GRACE:
                    state = "missed"
            last = db.execute("""INSERT INTO jobs(product,action,target,scheduled,started,state,finished,subject)
                                 VALUES(?,?,?,?,?,?,?,?)""",
                              (product, action, target, due, now, state, now if state == "missed" else None,subject))
            db.execute("DELETE FROM jobs WHERE id <= ?", (last.lastrowid - 20,))
            return dict(db.execute("SELECT * FROM jobs WHERE id=?", (last.lastrowid,)).fetchone(),result={})

    def finish(self, job):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE jobs SET state=?,finished=?,result=? WHERE id=?",
                       (job["state"], job["finished"], json.dumps(job["result"]), job["id"]))
