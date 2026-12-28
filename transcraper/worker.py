"""Background queue that fetches captions one video at a time, politely."""

import random
import threading
import time

from . import db, youtube

BATCH, BATCH_REST = 10, 15
BLOCK_BACKOFF = (30, 90)
MAX_CONSECUTIVE_ERRORS = 5


class Worker:
    """Progress lives in the database, so closing the app never loses a queue."""

    def __init__(self):
        self.enabled = False
        self.state = "paused"      # running | waiting | paused | blocked
        self.message = ""
        self.current = None
        self._wake = threading.Event()
        self._thread = None
        self._last = 0.0
        self._done = 0

    def start(self):
        if not self._thread:
            self._thread = threading.Thread(target=self._loop, daemon=True, name="caption-queue")
            self._thread.start()

    def resume(self):
        self.enabled, self.state, self.message = True, "running", ""
        self._wake.set()

    def pause(self, state="paused", message=""):
        self.enabled, self.state, self.message = False, state, message
        self._wake.set()

    def status(self) -> dict:
        counts = db.counts()
        state = self.state if counts["pending"] else "idle"
        per_video = db.get_settings()["delay"] * 1.3 + 1.5 + BATCH_REST / BATCH
        return {"state": state, "message": self.message, "current": self.current, "counts": counts,
                "eta": round(counts["pending"] * per_video) if state == "running" else None}

    def _sleep(self, seconds) -> bool:
        """Wait, but return False at once if the queue is paused."""
        end = time.monotonic() + seconds
        while self.enabled and (left := end - time.monotonic()) > 0:
            self._wake.wait(min(left, 1))
            self._wake.clear()
        return self.enabled

    def _loop(self):
        errors = 0
        while True:
            video = db.next_pending() if self.enabled else None
            if not video:
                self.current = None
                self._wake.wait(2)
                self._wake.clear()
                continue
            settings = db.get_settings()
            gap = settings["delay"] * random.uniform(1, 1.6)
            if self._done and self._done % BATCH == 0:
                gap += BATCH_REST
            if not self._sleep(self._last + gap - time.monotonic() if self._last else 0):
                continue
            video = db.next_pending()  # a newer, higher-priority link may have arrived
            if not video:
                continue
            self.current = video
            try:
                outcome = self._fetch(video["id"], settings)
            except Exception as e:  # one bad video must never kill the queue
                db.set_status(video["id"], "error", str(e)[:300] or type(e).__name__)
                outcome = "error"
            self._last, self._done = time.monotonic(), self._done + 1
            if self.enabled:
                self.message = ""  # a "slowing us down" notice must not outlive its video
            errors = errors + 1 if outcome == "error" else 0
            if errors >= MAX_CONSECUTIVE_ERRORS:
                errors = 0
                self.pause("paused", f"Stopped after {MAX_CONSECUTIVE_ERRORS} failures in a row. "
                                     "Check your internet connection or proxy, then resume.")

    def _fetch(self, video_id, settings):
        for wait in (*BLOCK_BACKOFF, None):
            try:
                tracks = youtube.fetch_captions(video_id, settings["languages"], settings["proxy_url"])
                db.store_transcripts(video_id, tracks)
                self.state, self.message = ("running", "") if self.enabled else (self.state, self.message)
                return "ok"
            except youtube.NoCaptions as e:
                db.set_status(video_id, "none", str(e))
                return "none"
            except youtube.Blocked:
                if wait is None:
                    db.send_to_back(video_id)
                    self.pause("blocked", "YouTube is blocking requests from your network. Nothing is lost. "
                                          "Wait an hour or switch networks, then resume.")
                    return "blocked"
                self.message = f"YouTube is slowing us down. Trying again in {wait} seconds."
                if not self._sleep(wait):
                    return "paused"


worker = Worker()
