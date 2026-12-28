"""Read the local desktop credential without passing it on the command line."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from storage import protect


def credential(demo):
    db=Path(os.environ["LOCALAPPDATA"])/"Halo"/("demo" if demo else "local")/"runtime.sqlite3"
    if not db.is_file() or db.is_symlink():
        return ""
    try:
        with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True,timeout=.2)) as conn:
            val=conn.execute("SELECT value FROM prefs WHERE id=1").fetchone()
        return json.loads(protect(val[0],read=True)).get("desktop","") if val else ""
    except (OSError,ValueError,sqlite3.Error,TypeError):
        return ""
