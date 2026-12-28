"""Owner-only primary transcript. No chat contents in routine state snapshots."""
from contextlib import closing
import json
import re
import sqlite3
import time

from storage import protect


def seal(value):
    return protect(json.dumps(value,ensure_ascii=False,separators=(",",":")).encode())


def open_record(blob):
    return json.loads(protect(blob,read=True))


class History:
    def __init__(self, folder):
        self.path=folder/"chat.sqlite3"
        self.issue=False
        self.pending=None
        self.review=None

    def connect(self):
        if self.path.is_symlink():
            raise ValueError("聊天记录路径不可用。")
        db=sqlite3.connect(self.path,timeout=1)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("CREATE TABLE IF NOT EXISTS turns(seq INTEGER PRIMARY KEY,uid TEXT UNIQUE NOT NULL,body BLOB NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS context(id INTEGER PRIMARY KEY,body BLOB NOT NULL)")
            return db
        except Exception:
            db.close()
            raise

    def save(self,row):
        # Commit each visible turn independently, even when the window has gone.
        # Updating a pending row never moves it past newer messages.
        try:
            with closing(self.connect()) as db,db:
                db.execute("""INSERT INTO turns(uid,body) VALUES(?,?)
                    ON CONFLICT(uid) DO UPDATE SET body=excluded.body""",(row["id"],seal(row)))
        except (OSError,sqlite3.Error,TypeError,ValueError):
            self.issue=True

    def start(self,work,question,shares):
        self.pending=dict(id=work["id"],q=question,a="",mode="pending",at=int(time.time()),shares=shares)
        self.save(self.pending)

    def finish(self,work,shares):
        row=self.pending
        if not row or row["id"]!=work["id"] or work.get("busy"):
            return
        self.pending=None
        text=work.get("text") or work.get("error") or "这次回复已中断。"
        row.update(a=text,mode="gpt",shares=sorted(set(row["shares"])|set(shares)))
        if work.get("error") or not work.get("text"):
            row.update(mode="error")
        elif work.get("review"):
            row.update(mode="proposal")
            self.review=(work["review"]["id"],row,work["review"].get("reply",""))
        elif work.get("executed"):
            row.update(mode="tool",context=work.get("spoken",""))
        elif work.get("local_only"):
            row.update(mode="tool",context=text+"（本轮没有执行操作）" if work.get("clarification") else "")
        elif work.get("weather"):
            row.update(mode="weather",context="天气查询，日期偏移 "+str(work.get("day",0))+" 天。",
                       forecast=work.get("forecast",""),card=work.get("card"))
        self.save(row)

    def voice(self,work):
        # Only the displayed response, no audio, user transcript or action handle.
        review=work.get("review")
        row=dict(id=work["id"],q="语音提问",a=review["preview"] if review else work["text"],
                 mode="proposal" if review else "voice",at=int(time.time()))
        if review:
            self.review=(review["id"],row,review.get("reply",""))
        self.save(row)

    def resolved(self,uid,allow,result):
        if self.review and self.review[0]==uid:
            _,row,prefix=self.review
            self.review=None
            row.update(mode="tool",a=(prefix+"\n\n" if allow else "")+result.get("reply",""))
            self.save(row)

    def prompt(self,row,text):
        self.save(dict(id=row["id"],mode="prompt",at=int(row["at"]),a=text,smart=row.get("smart",False)))

    def checkpoint(self,uid,summary,shares):
        try:
            with closing(self.connect()) as db,db:
                last=db.execute("SELECT seq FROM turns WHERE uid=?",(uid,)).fetchone()
                if not last:
                    self.issue=True
                    return
                checkpoint=dict(through=last[0],summary=summary,shares=shares)
                db.execute("INSERT OR REPLACE INTO context VALUES(1,?)",(seal(checkpoint),))
        except (OSError,sqlite3.Error,TypeError,ValueError):
            self.issue=True

    def page(self,before):
        if type(before) is not int or not 0<=before<2**63:
            raise ValueError("无效的聊天位置。")
        out=dict(rows=[],older=False)
        try:
            with closing(self.connect()) as db:
                if before==0:
                    prefix=db.execute("SELECT body FROM context WHERE id=1").fetchone()
                    if prefix:
                        out.update(open_record(prefix[0]))
                size=0
                for seq,blob in db.execute("SELECT seq,body FROM turns WHERE seq<? ORDER BY seq DESC LIMIT 33",
                                           (before or 2**63-1,)):
                    if len(out["rows"])==32 or (size and size+len(blob)>167936):
                        out["older"]=True
                        break
                    item=open_record(blob)
                    item["seq"]=seq
                    out["rows"].append(item)
                    size+=len(blob)
        except (OSError,sqlite3.Error,TypeError,ValueError):
            raise ValueError("聊天记录暂时无法读取，原文件已保留。") from None
        out["rows"].reverse()
        return out


def valid_id(uid):
    return isinstance(uid,str) and bool(re.fullmatch("[a-f0-9]{32}",uid))
