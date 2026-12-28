"""Optional search by meaning: finds the same idea in other words, and across Hindi and English.

Needs the fastembed package. The model (about 240 MB) downloads once, then runs on this computer.
"""

import importlib.util
import threading
import time

from . import db

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
CLOSE_ENOUGH = 0.35
BATCH = 64

_lock = threading.Lock()
_model = None
_version = 0      # bumped whenever vectors are added, so the cached matrix is rebuilt
_cache = (None, None, None)
_error = ""
_wake = threading.Event()


def installed() -> bool:
    return importlib.util.find_spec("fastembed") is not None


def enabled() -> bool:
    return bool(db.get_settings()["meaning"]) and installed()


def _embed(texts):
    global _model
    import numpy as np
    with _lock:
        if _model is None:
            from fastembed import TextEmbedding
            _model = TextEmbedding(MODEL, cache_dir=str(db.DATA_DIR / "models"))
        v = np.array(list(_model.embed(texts)), dtype="float32")
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)


def index_batch() -> int:
    """Embed the next paragraphs that have no vector yet."""
    global _version
    with db.connect() as c:
        rows = [tuple(r) for r in c.execute(
            "SELECT id,text FROM chunks WHERE kind='para' AND id NOT IN (SELECT chunk_id FROM vectors) LIMIT ?", (BATCH,))]
    if rows:
        vectors = _embed([t for _, t in rows])
        with db.connect() as c:
            for (chunk_id, text), v in zip(rows, vectors):
                # Only if the paragraph is still there and unchanged: ids can be reused.
                c.execute("INSERT OR REPLACE INTO vectors SELECT id,? FROM chunks WHERE id=? AND text=?",
                          (v.astype("float16").tobytes(), chunk_id, text))
        _version += 1
    return len(rows)


def loop():
    global _error
    while True:
        busy = 0
        if enabled():
            try:
                busy = index_batch()
                _error = ""
            except Exception as e:
                _error = f"The meaning model couldn’t load ({type(e).__name__}). Check your internet connection."
                _wake.wait(60)
        if not busy:
            _wake.wait(5)
            _wake.clear()
        else:
            time.sleep(0.05)  # leave room for everything else


def wake():
    _wake.set()


def status() -> dict:
    with db.connect() as c:
        total = c.execute("SELECT COUNT(*) FROM chunks WHERE kind='para'").fetchone()[0]
        done = c.execute("SELECT COUNT(*) FROM vectors").fetchone()[0]
    return {"installed": installed(), "enabled": enabled(), "done": done, "total": total, "error": _error}


def nearest(text: str, limit: int = 120) -> list:
    """Paragraph ids closest in meaning, best first. Empty until something is indexed."""
    global _cache
    if not enabled():
        return []
    import numpy as np
    version, ids, matrix = _cache
    if version != (_version, str(db.db_path())):
        with db.connect() as c:
            rows = c.execute("SELECT chunk_id,vec FROM vectors").fetchall()
        ids = [r["chunk_id"] for r in rows]
        matrix = np.frombuffer(b"".join(r["vec"] for r in rows), dtype="float16").reshape(len(ids), -1).astype("float32") if rows else None
        _cache = ((_version, str(db.db_path())), ids, matrix)
    if matrix is None:
        return []
    try:
        scores = matrix @ _embed([text])[0]
    except Exception:
        return []  # word search still works
    best = np.argsort(-scores)[:limit]
    return [ids[i] for i in best if scores[i] >= CLOSE_ENOUGH]
