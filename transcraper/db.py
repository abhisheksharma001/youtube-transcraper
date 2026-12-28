"""SQLite library: videos, transcripts, saved snippets and settings."""

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

DATA_DIR = Path(os.environ.get("TRANSCRAPER_DATA", Path(__file__).resolve().parent.parent / "data"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources(
  id INTEGER PRIMARY KEY, url TEXT UNIQUE, title TEXT, kind TEXT, created REAL);
CREATE TABLE IF NOT EXISTS videos(
  id TEXT PRIMARY KEY, title TEXT, channel TEXT, duration REAL, views INTEGER,
  status TEXT NOT NULL DEFAULT 'pending',  -- pending | ok | none | error
  error TEXT, priority INTEGER DEFAULT 0, seq INTEGER, added REAL, details TEXT);
CREATE TABLE IF NOT EXISTS source_videos(
  source_id INTEGER REFERENCES sources(id) ON DELETE CASCADE,
  video_id TEXT REFERENCES videos(id) ON DELETE CASCADE,
  PRIMARY KEY(source_id, video_id));
CREATE TABLE IF NOT EXISTS transcripts(
  video_id TEXT REFERENCES videos(id) ON DELETE CASCADE,
  lang TEXT, label TEXT, auto INTEGER, segments TEXT, text TEXT, topics TEXT,
  PRIMARY KEY(video_id, lang));
CREATE TABLE IF NOT EXISTS saved(
  id INTEGER PRIMARY KEY, video_id TEXT, video_title TEXT, kind TEXT, format TEXT,
  text TEXT, start REAL, created REAL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS chunks(
  id INTEGER PRIMARY KEY, video_id TEXT, lang TEXT, kind TEXT,  -- para | opening | question | number
  start REAL, text TEXT,
  FOREIGN KEY(video_id, lang) REFERENCES transcripts(video_id, lang) ON DELETE CASCADE);
CREATE INDEX IF NOT EXISTS idx_chunks ON chunks(video_id, lang);
-- Counting combining marks as letters keeps Hindi words in one piece.
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, content='chunks', content_rowid='id',
  tokenize="unicode61 remove_diacritics 0 categories 'L* N* Co Mn Mc'");
CREATE TRIGGER IF NOT EXISTS chunks_added AFTER INSERT ON chunks BEGIN
  INSERT INTO chunks_fts(rowid, text) VALUES(new.id, new.text); END;
CREATE TRIGGER IF NOT EXISTS chunks_removed AFTER DELETE ON chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES('delete', old.id, old.text); END;
CREATE TABLE IF NOT EXISTS vectors(
  chunk_id INTEGER PRIMARY KEY REFERENCES chunks(id) ON DELETE CASCADE, vec BLOB);
CREATE TABLE IF NOT EXISTS comments(  -- no names: what was said matters here, not who said it
  id INTEGER PRIMARY KEY, video_id TEXT REFERENCES videos(id) ON DELETE CASCADE,
  text TEXT, likes INTEGER, ask INTEGER);
CREATE INDEX IF NOT EXISTS idx_comments ON comments(video_id);
CREATE VIRTUAL TABLE IF NOT EXISTS comments_fts USING fts5(text, content='comments', content_rowid='id',
  tokenize="unicode61 remove_diacritics 0 categories 'L* N* Co Mn Mc'");
CREATE TRIGGER IF NOT EXISTS comments_added AFTER INSERT ON comments BEGIN
  INSERT INTO comments_fts(rowid, text) VALUES(new.id, new.text); END;
CREATE TRIGGER IF NOT EXISTS comments_removed AFTER DELETE ON comments BEGIN
  INSERT INTO comments_fts(comments_fts, rowid, text) VALUES('delete', old.id, old.text); END;
CREATE TABLE IF NOT EXISTS views_log(
  video_id TEXT REFERENCES videos(id) ON DELETE CASCADE, at REAL, views INTEGER);
CREATE INDEX IF NOT EXISTS idx_views_log ON views_log(video_id, at);
CREATE TABLE IF NOT EXISTS projects(
  id INTEGER PRIMARY KEY, question TEXT, notes TEXT NOT NULL DEFAULT '', source_id INTEGER,
  brief TEXT, refs TEXT, created REAL);
CREATE TABLE IF NOT EXISTS evidence(
  id INTEGER PRIMARY KEY, project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
  video_id TEXT, video_title TEXT, lang TEXT, start REAL, text TEXT, note TEXT NOT NULL DEFAULT '', created REAL);
CREATE INDEX IF NOT EXISTS idx_videos_queue ON videos(status, priority DESC, seq);
CREATE INDEX IF NOT EXISTS idx_sv_video ON source_videos(video_id);
"""

# Columns added after the first release, for libraries that already exist.
ADDED = [("videos", "alone", "INTEGER NOT NULL DEFAULT 0"),  # added by its own link, so no collection owns it
         ("videos", "published", "REAL"), ("videos", "comments_at", "REAL"),
         ("sources", "watch", "INTEGER NOT NULL DEFAULT 0"), ("sources", "mine", "INTEGER NOT NULL DEFAULT 0"),
         ("sources", "checked", "REAL"), ("sources", "check_error", "TEXT"),
         ("evidence", "kind", "TEXT NOT NULL DEFAULT 'transcript'")]

DEFAULTS = {
    "languages": ["en", "hi"],
    "delay": 3.0,
    "proxy_url": "",
    "anthropic_api_key": "",
    "model": "claude-opus-5-6",
    "voice": "",
    "meaning": False,
}


def db_path() -> Path:
    return DATA_DIR / "library.db"


def init():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with connect() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        for table, column, kind in ADDED:
            if column not in {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    try:
        # The settings table can hold an API key and proxy password.
        os.chmod(db_path(), 0o600)
    except OSError:
        pass


@contextmanager
def connect():
    """A short-lived connection that commits on success and always closes."""
    con = sqlite3.connect(db_path(), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        with con:
            yield con
    finally:
        con.close()


def like(term: str) -> str:
    """Escape a user term for LIKE ... ESCAPE '\\'."""
    term = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{term}%"


# ---- settings -------------------------------------------------------------

def get_settings() -> dict:
    with connect() as c:
        stored = {r["key"]: json.loads(r["value"]) for r in c.execute("SELECT * FROM settings")}
    return {**DEFAULTS, **stored}


def save_settings(values: dict):
    with connect() as c:
        for key, value in values.items():
            if key in DEFAULTS:
                c.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(value)))


# ---- importing ------------------------------------------------------------

def add_source(url: str, title: str, kind: str, videos: list, requeue: str = "all") -> dict:
    """
    Add videos to the library. Finished videos are kept and failed ones are queued again.
    With requeue="recent", only new uploads are: their captions often arrive a day late.
    """
    now = time.time()
    # Someone pasting a link or two shouldn't wait behind a 1,500-video channel.
    priority = 1 if len(videos) <= 5 else 0
    added = 0
    with connect() as c:
        c.execute("BEGIN IMMEDIATE")  # take the write lock before looking, so two imports can't add the same video
        source_id = None
        if kind != "video":
            c.execute(
                "INSERT INTO sources(url,title,kind,created) VALUES(?,?,?,?) "
                "ON CONFLICT(url) DO UPDATE SET title=excluded.title", (url, title, kind, now))
            source_id = c.execute("SELECT id FROM sources WHERE url=?", (url,)).fetchone()["id"]
        seq = c.execute("SELECT COALESCE(MAX(seq),0) FROM videos").fetchone()[0]
        for v in videos:
            seq += 1
            exists = c.execute("SELECT 1 FROM videos WHERE id=?", (v["id"],)).fetchone()
            if exists:
                c.execute("UPDATE videos SET views=COALESCE(?,views), published=COALESCE(published,?) WHERE id=?",
                          (v.get("views"), v.get("published"), v["id"]))
                c.execute(
                    "UPDATE videos SET priority=MAX(priority,?), status='pending', error=NULL "
                    "WHERE id=? AND status<>'ok' AND (?='all' OR added>?)",
                    (priority, v["id"], requeue, now - 3 * 86400))
            else:
                added += 1
                c.execute(
                    "INSERT INTO videos(id,title,channel,duration,views,published,priority,seq,added) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (v["id"], v.get("title") or v["id"], v.get("channel"), v.get("duration"),
                     v.get("views"), v.get("published"), priority, seq, now))
            if v.get("views") is not None:
                c.execute("INSERT INTO views_log VALUES(?,?,?)", (v["id"], now, v["views"]))
            if not source_id or (exists and not c.execute(
                    "SELECT 1 FROM source_videos WHERE video_id=?", (v["id"],)).fetchone()):
                c.execute("UPDATE videos SET alone=1 WHERE id=?", (v["id"],))
            if source_id:
                c.execute("INSERT OR IGNORE INTO source_videos VALUES(?,?)", (source_id, v["id"]))
    return {"source_id": source_id, "found": len(videos), "added": added}


def store_transcripts(video_id: str, tracks: list):
    from .insights import joined, topics
    from .research import index_track
    with connect() as c:
        if not c.execute("SELECT 1 FROM videos WHERE id=?", (video_id,)).fetchone():
            return  # deleted while it was being fetched
        c.execute("DELETE FROM transcripts WHERE video_id=?", (video_id,))
        end = 0
        for t in tracks:
            text = joined(t["segments"])
            c.execute(
                "INSERT OR REPLACE INTO transcripts VALUES(?,?,?,?,?,?,?)",
                (video_id, t["lang"], t["label"], int(t["auto"]),
                 json.dumps(t["segments"], ensure_ascii=False), text,
                 json.dumps(topics(text), ensure_ascii=False)))
            index_track(c, video_id, t["lang"], t["segments"])
            if t["segments"] and t["segments"][-1]["start"] is not None:
                end = max(end, t["segments"][-1]["start"] + t["segments"][-1]["duration"])
        c.execute("UPDATE videos SET status='ok', error=NULL, duration=COALESCE(duration,?) WHERE id=?",
                  (end or None, video_id))


def store_comments(video_id: str, comments: list):
    from .insights import is_request
    with connect() as c:
        c.execute("DELETE FROM comments WHERE video_id=?", (video_id,))
        c.executemany("INSERT INTO comments(video_id,text,likes,ask) VALUES(?,?,?,?)",
                      [(video_id, m["text"], m["likes"], int(is_request(m["text"]))) for m in comments])
        c.execute("UPDATE videos SET comments_at=? WHERE id=?", (time.time(), video_id))


def get_comments(video_id: str) -> list:
    with connect() as c:
        return [dict(r) for r in c.execute(
            "SELECT text,likes,ask FROM comments WHERE video_id=? ORDER BY likes DESC, id", (video_id,))]


def set_status(video_id: str, status: str, error: str = None):
    with connect() as c:
        c.execute("UPDATE videos SET status=?, error=? WHERE id=?", (status, error, video_id))


def send_to_back(video_id: str):
    """So a video YouTube keeps refusing can't hold up the rest of the queue."""
    with connect() as c:
        c.execute("UPDATE videos SET priority=0, seq=(SELECT MAX(seq)+1 FROM videos) WHERE id=?", (video_id,))


def next_pending():
    with connect() as c:
        r = c.execute("SELECT id,title FROM videos WHERE status='pending' "
                      "ORDER BY priority DESC, seq LIMIT 1").fetchone()
        return dict(r) if r else None


def counts() -> dict:
    with connect() as c:
        found = {r[0]: r[1] for r in c.execute("SELECT status, COUNT(*) FROM videos GROUP BY status")}
    return {k: found.get(k, 0) for k in ("ok", "pending", "none", "error")}


# ---- reading --------------------------------------------------------------

def video_filter(source=None, q="", status=""):
    """Shared WHERE clause, so an export contains exactly what the library shows."""
    where, args = ["1=1"], []
    if source:
        where.append("v.id IN (SELECT video_id FROM source_videos WHERE source_id=?)")
        args.append(source)
    if q:
        where.append("(v.title LIKE ? ESCAPE '\\' OR v.channel LIKE ? ESCAPE '\\')")
        args += [like(q), like(q)]
    if status:
        where.append("v.status=?")
        args.append(status)
    return " AND ".join(where), args


SORTS = {
    "added": "v.added DESC, v.seq",
    "views": "COALESCE(v.views,-1) DESC, v.seq",
    "long": "COALESCE(v.duration,-1) DESC, v.seq",
    "title": "v.title COLLATE NOCASE",
}


def list_videos(source=None, q="", status="", sort="added", offset=0, limit=60) -> dict:
    where, args = video_filter(source, q, status)
    with connect() as c:
        total = c.execute(f"SELECT COUNT(*) FROM videos v WHERE {where}", args).fetchone()[0]
        rows = c.execute(
            f"SELECT v.id,v.title,v.channel,v.duration,v.views,v.status,v.error,"
            f"(SELECT GROUP_CONCAT(lang) FROM transcripts t WHERE t.video_id=v.id) langs,"
            f"(SELECT topics FROM transcripts t WHERE t.video_id=v.id LIMIT 1) topics "
            f"FROM videos v WHERE {where} ORDER BY {SORTS.get(sort, SORTS['added'])} LIMIT ? OFFSET ?",
            [*args, limit, offset]).fetchall()
    videos = []
    for r in rows:
        v = dict(r)
        v["langs"] = v["langs"].split(",") if v["langs"] else []
        v["topics"] = json.loads(v["topics"])[:4] if v["topics"] else []
        videos.append(v)
    return {"total": total, "videos": videos}


def get_video(video_id: str):
    with connect() as c:
        r = c.execute("SELECT * FROM videos WHERE id=?", (video_id,)).fetchone()
        if not r:
            return None
        video = dict(r)
        video["details"] = json.loads(video["details"]) if video["details"] else None
        video["tracks"] = [
            {"lang": t["lang"], "label": t["label"], "auto": bool(t["auto"]), "text": t["text"],
             "segments": json.loads(t["segments"]), "topics": json.loads(t["topics"])}
            for t in c.execute("SELECT * FROM transcripts WHERE video_id=? ORDER BY rowid", (video_id,))]
        return video


def search(term: str, limit: int = 60) -> list:
    """Find a phrase in every transcript, with the caption time of each hit."""
    from .insights import locate
    out = []
    with connect() as c:
        rows = c.execute(
            "SELECT v.id,v.title,v.channel,t.lang,t.text,t.segments FROM transcripts t "
            "JOIN videos v ON v.id=t.video_id WHERE t.text LIKE ? ESCAPE '\\' ORDER BY v.added DESC, v.seq LIMIT ?",
            (like(term), limit)).fetchall()
    for r in rows:
        hits = locate(json.loads(r["segments"]), r["text"], term)
        if hits:
            out.append({"id": r["id"], "title": r["title"], "channel": r["channel"],
                        "lang": r["lang"], "count": len(hits), "hits": hits[:4]})
    return out
