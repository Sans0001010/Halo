"""Only local application state. Encrypt user settings and host credential via Windows DPAPI."""
import ctypes as c
from ctypes import wintypes as w
import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path


class Blob(c.Structure):
    _fields_ = [('size', w.DWORD), ('data', c.c_void_p)]


def protect(data: bytes, *, read=False) -> bytes:
    src = c.create_string_buffer(data)
    blob, result = Blob(len(data), c.addressof(src)), Blob()
    dll = c.WinDLL("crypt32", use_last_error=True)
    fn = dll.CryptUnprotectData if read else dll.CryptProtectData
    if not fn(c.byref(blob), None, None, None, None, 1, c.byref(result)):
        raise c.WinError(c.get_last_error())
    try:
        return c.string_at(result.data, result.size)
    finally:
        c.windll.kernel32.LocalFree(c.c_void_p(result.data))


class Store:
    def __init__(self, path: Path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS prefs (id INTEGER PRIMARY KEY, value BLOB);
                CREATE TABLE IF NOT EXISTS audit (stamp INTEGER, role TEXT, operation TEXT, result TEXT);
            """)

    def load(self):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT value FROM prefs WHERE id=1").fetchone()
            return json.loads(protect(row[0], read=True)) if row else {}

    def save(self, data):
        encrypted = protect(json.dumps(data, ensure_ascii=False).encode())
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR REPLACE INTO prefs VALUES (1,?)", (encrypted,))

    @contextmanager
    def edit(self):
        """Serialize cross-process updates to a single encrypted preferences row."""
        with closing(sqlite3.connect(self.path, timeout=20)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT value FROM prefs WHERE id=1").fetchone()
            data = json.loads(protect(row[0], read=True)) if row else {}
            yield data
            encrypted = protect(json.dumps(data, ensure_ascii=False).encode())
            db.execute("INSERT OR REPLACE INTO prefs VALUES (1,?)", (encrypted,))

    def audit(self, role, operation, result):
        # Caller passes only internal enum values, never an input URL, payload or ID.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO audit VALUES(unixepoch(),?,?,?)", (role, operation, result))
            db.execute("DELETE FROM audit WHERE stamp < unixepoch()-2592000")


def unlocked():
    user = c.WinDLL("user32", use_last_error=True)
    user.OpenInputDesktop.restype = w.HANDLE
    handle = user.OpenInputDesktop(0, False, 1)
    if not handle:
        return False
    try:
        name = c.create_unicode_buffer(64)
        ok = user.GetUserObjectInformationW(w.HANDLE(handle), 2, name, c.sizeof(name), None)
        return bool(ok) and name.value.casefold() == 'default'
    finally:
        user.CloseDesktop(w.HANDLE(handle))
