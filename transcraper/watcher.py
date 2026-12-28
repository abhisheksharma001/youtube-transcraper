"""Checks watched channels for new uploads while the app is open."""

import threading
import time

from . import db, youtube
from .worker import worker

EVERY = 6 * 3600
LATEST = 15


def check(source_id: int) -> dict:
    """Look at a source's newest videos. New ones join the library and the caption queue."""
    with db.connect() as c:
        s = c.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
    if not s or s["kind"] not in ("channel", "playlist"):
        raise youtube.LinkError("Only channels and playlists can be checked for new videos.")
    waiting = db.counts()["pending"]
    try:
        # Playlists grow at the bottom, so only a channel can be cut down to its newest videos.
        limit = LATEST if s["kind"] == "channel" else 0
        listing = youtube.list_videos(s["kind"], s["url"], limit, db.get_settings()["proxy_url"])
        result = db.add_source(s["url"], listing["title"], s["kind"], listing["videos"], requeue="recent")
        error = None
    except youtube.LinkError as e:
        error = str(e)
    with db.connect() as c:
        c.execute("UPDATE sources SET checked=?, check_error=? WHERE id=?", (time.time(), error, source_id))
    if error:
        raise youtube.LinkError(error)
    # Never restart a queue the person paused or YouTube blocked.
    if not waiting and worker.state != "blocked":
        worker.resume()
    return {"added": result["added"]}


def due() -> list:
    with db.connect() as c:
        return [r["id"] for r in c.execute(
            "SELECT id FROM sources WHERE watch=1 AND COALESCE(checked,0) < ? ORDER BY checked", (time.time() - EVERY,))]


def loop():
    while True:
        for source_id in due():
            try:
                check(source_id)
            except Exception:
                pass  # stored on the source and shown in the watchlist
            time.sleep(5)
        time.sleep(60)


def start():
    threading.Thread(target=loop, daemon=True, name="watchlist").start()
