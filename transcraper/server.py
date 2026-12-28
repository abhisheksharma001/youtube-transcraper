"""Local web server: a JSON API plus the static interface."""

import json
import os
import re
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Literal, Optional
from urllib.parse import quote, urlparse

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import db, exports, insights, meaning, research, studio, watcher, youtube
from .worker import worker

STATIC = Path(__file__).parent / "static"
CSP = ("default-src 'self'; script-src 'self' https://www.youtube.com; img-src 'self' https://i.ytimg.com data:; "
       "frame-src https://www.youtube-nocookie.com https://www.youtube.com; style-src 'self' 'unsafe-inline'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


@asynccontextmanager
async def lifespan(_):
    db.init()
    threading.Thread(target=research.build_index, daemon=True, name="research-index").start()
    worker.start()
    watcher.start()
    threading.Thread(target=meaning.loop, daemon=True, name="meaning-index").start()
    yield


app = FastAPI(title="Transcraper", lifespan=lifespan)


@app.middleware("http")
async def guard(request: Request, call_next):
    # Other websites open in the same browser must not be able to drive this app.
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD") and origin and urlparse(origin).netloc != request.headers.get("host"):
        return JSONResponse({"detail": "Cross-site request refused"}, 403)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"  # YouTube's player needs an origin
    response.headers.setdefault("Cache-Control", "no-cache")
    return response


# Refusing unknown Host names stops DNS-rebinding attacks on a localhost server.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=[
    "localhost", "127.0.0.1", "testserver", *filter(None, os.environ.get("TRANSCRAPER_HOSTS", "").split(","))])


def video_or_404(video_id):
    video = db.get_video(video_id)
    if not video:
        raise HTTPException(404, "That video isn’t in your library.")
    return video


def track_or_404(video, lang):
    track = next((t for t in video["tracks"] if t["lang"] == lang), None) if lang else None
    track = track or next(iter(video["tracks"]), None)
    if not track:
        raise HTTPException(404, "This video has no transcript yet.")
    return track


def download(data, name, mime):
    ascii_name = re.sub(r"[^\x20-\x7e]|[\"\\]", "_", name)
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"})


# ---- importing and the queue ----------------------------------------------

class ImportBody(BaseModel):
    urls: List[str] = Field(min_length=1, max_length=200)
    limit: int = Field(25, ge=0)  # 0 means everything
    tab: Literal["videos", "shorts", "streams"] = "videos"


@app.post("/api/import")
def import_links(body: ImportBody):
    proxy, singles, results, errors = db.get_settings()["proxy_url"], [], [], []
    for raw in body.urls:
        try:
            kind, target = youtube.parse_link(raw, body.tab)
            listing = youtube.list_videos(kind, target, body.limit, proxy)
            if not listing["videos"]:
                raise youtube.LinkError(f"No videos found at {target}")
            if kind == "video":
                singles += listing["videos"]
            else:
                results.append(db.add_source(target, listing["title"], kind, listing["videos"]))
        except youtube.LinkError as e:
            errors.append(str(e))
    if singles:
        results.append(db.add_source("", "", "video", singles))
    if results:
        worker.resume()
    elif errors:
        raise HTTPException(400, " ".join(errors[:3]))
    return {"found": sum(r["found"] for r in results), "added": sum(r["added"] for r in results),
            "errors": errors,
            "video_id": singles[0]["id"] if len(singles) == 1 and len(results) == 1 else None}


class OldExport(BaseModel):
    name: str = "Imported file"
    items: List[dict]


def _text(value):
    """Old files can hold anything: keep text and numbers, mend half-cut emoji, drop lists and objects."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    return value.encode("utf-8", "replace").decode() if isinstance(value, str) else None


@app.post("/api/import-file")
def import_file(body: OldExport):
    """Bring in JSON files made by earlier versions of this tool."""
    videos, texts = [], {}
    for item in body.items:
        try:
            kind, vid = youtube.parse_link(str(item.get("video_url", "")))
        except youtube.LinkError:
            continue
        if kind != "video" or vid in texts:
            continue
        videos.append({"id": vid, "title": _text(item.get("title")), "channel": _text(item.get("channel"))})
        texts[vid] = [(code, label, _text(item.get(key)) or "") for code, label, key in
                      (("en", "English", "english_transcript"), ("hi", "Hindi", "hindi_transcript"))]
    if not videos:
        raise HTTPException(400, "No videos found in that file. Choose a JSON file exported by this app.")
    db.add_source("file:" + body.name, body.name, "file", videos)
    imported = 0
    for vid, tracks in texts.items():
        tracks = [{"lang": code, "label": label, "auto": True,
                   "segments": [{"start": None, "duration": 0, "text": text.strip()}]}
                  for code, label, text in tracks if text.strip()]
        if tracks and not db.get_video(vid)["tracks"]:  # never replace a timed transcript
            db.store_transcripts(vid, tracks)
            imported += 1
    return {"found": len(videos), "imported": imported}


@app.get("/api/status")
def status():
    return worker.status()


@app.post("/api/queue/{action}")
def queue(action: Literal["pause", "resume", "retry", "clear"]):
    if action == "pause":
        worker.pause()
    elif action == "resume":
        worker.resume()
    elif action == "retry":
        with db.connect() as c:
            c.execute("UPDATE videos SET status='pending', error=NULL WHERE status='error'")
        worker.resume()
    else:
        with db.connect() as c:
            # A finished video that was only queued for another try keeps its transcript.
            c.execute("UPDATE videos SET status='ok' WHERE status='pending' AND id IN (SELECT video_id FROM transcripts)")
            c.execute("DELETE FROM videos WHERE status='pending'")
            c.execute("DELETE FROM sources WHERE id NOT IN (SELECT source_id FROM source_videos)")
    return worker.status()


# ---- library --------------------------------------------------------------

@app.get("/api/sources")
def sources():
    with db.connect() as c:
        return [dict(r) for r in c.execute(
            "SELECT s.id,s.title,s.kind,s.url,s.watch,s.mine,COUNT(sv.video_id) videos FROM sources s "
            "LEFT JOIN source_videos sv ON sv.source_id=s.id GROUP BY s.id ORDER BY s.created DESC")]


class SourceEdit(BaseModel):
    watch: Optional[bool] = None
    mine: Optional[bool] = None


@app.put("/api/sources/{source_id}")
def edit_source(source_id: int, body: SourceEdit):
    with db.connect() as c:
        for key, value in body.model_dump(exclude_none=True).items():
            if not c.execute(f"UPDATE sources SET {key}=? WHERE id=?", (int(value), source_id)).rowcount:
                raise HTTPException(404, "That collection was deleted.")
    return {"ok": True}


@app.post("/api/sources/{source_id}/check")
def check_source(source_id: int):
    try:
        return watcher.check(source_id)
    except youtube.LinkError as e:
        raise HTTPException(502, str(e))


@app.delete("/api/sources/{source_id}")
def delete_source(source_id: int):
    with db.connect() as c:
        c.execute("DELETE FROM videos WHERE id IN (SELECT video_id FROM source_videos WHERE source_id=?) AND id NOT IN "
                  "(SELECT video_id FROM source_videos WHERE source_id<>?) "
                  "AND alone=0", (source_id, source_id))
        c.execute("DELETE FROM sources WHERE id=?", (source_id,))
    return {"ok": True}


@app.get("/api/videos")
def videos(source: Optional[int] = None, q: str = "", status: str = "", sort: str = "added", offset: int = 0):
    return db.list_videos(source, q.strip(), status, sort, offset)


@app.get("/api/videos/{video_id}")
def video(video_id: str, lang: str = ""):
    v = video_or_404(video_id)
    out = {k: v[k] for k in ("id", "title", "channel", "duration", "views", "status", "error", "details")}
    out["tracks"] = [{k: t[k] for k in ("lang", "label", "auto")} for t in v["tracks"]]
    if v["tracks"]:
        track = track_or_404(v, lang)
        out.update(lang=track["lang"], topics=track["topics"], words=len(track["text"].split()),
                   **insights.analyse(track["segments"]))
    return out


@app.delete("/api/videos/{video_id}")
def delete_video(video_id: str):
    with db.connect() as c:
        c.execute("DELETE FROM videos WHERE id=?", (video_id,))
    return {"ok": True}


@app.post("/api/videos/{video_id}/retry")
def retry(video_id: str):
    video_or_404(video_id)
    with db.connect() as c:
        c.execute("UPDATE videos SET status='pending', error=NULL, priority=1 WHERE id=?", (video_id,))
    worker.resume()
    return {"ok": True}


@app.post("/api/videos/{video_id}/details")
def details(video_id: str):
    v = video_or_404(video_id)
    if v["details"]:
        return v["details"]
    try:
        d = youtube.fetch_details(video_id, db.get_settings()["proxy_url"])
    except youtube.LinkError as e:
        raise HTTPException(502, f"YouTube didn’t return the details: {e}")
    with db.connect() as c:
        c.execute("UPDATE videos SET details=?, title=COALESCE(?,title), channel=COALESCE(?,channel), "
                  "duration=COALESCE(?,duration), views=COALESCE(?,views), published=COALESCE(?,published) WHERE id=?",
                  (json.dumps(d, ensure_ascii=False), d["title"], d["channel"], d["duration"], d["views"], d.get("timestamp"), video_id))
    return d


@app.post("/api/videos/{video_id}/comments")
def comments(video_id: str, refresh: bool = False):
    v = video_or_404(video_id)
    if refresh or not v["comments_at"]:
        try:
            found = youtube.fetch_comments(video_id, proxy=db.get_settings()["proxy_url"])
        except youtube.LinkError as e:
            raise HTTPException(502, f"YouTube didn’t return the comments: {e}")
        db.store_comments(video_id, found)
    return db.get_comments(video_id)


@app.get("/api/search")
def search(q: str):
    q = re.sub(r"\s+", " ", q).strip()
    return db.search(q) if len(q) > 1 else []


@app.get("/api/videos/{video_id}/export")
def export_one(video_id: str, format: str, lang: str = ""):
    v = video_or_404(video_id)
    if format not in exports.SINGLE:
        raise HTTPException(400, "Unknown format")
    track = track_or_404(v, lang)
    try:
        text = exports.render(v, track, format)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return download(text.encode(), exports.filename(f"{v['title']} ({track['lang']})", format), exports.SINGLE[format])


@app.get("/api/export")
def export_many(format: Literal["json", "csv", "txt", "md"], source: Optional[int] = None, q: str = "", status: str = ""):
    where, args = db.video_filter(source, q.strip(), status)
    with db.connect() as c:
        ids = [r[0] for r in c.execute(f"SELECT v.id FROM videos v WHERE {where} AND v.status<>'pending' ORDER BY v.seq", args)]
    found = [v for v in map(db.get_video, ids) if v]
    if format == "json":
        return download(exports.bulk_json(found), "transcripts.json", "application/json")
    if format == "csv":
        return download(exports.bulk_csv(found), "transcripts.csv", "text/csv")
    return download(exports.bulk_zip(found, format), f"transcripts-{format}.zip", "application/zip")


# ---- content studio -------------------------------------------------------

class DraftBody(BaseModel):
    video_id: str
    lang: str = ""
    format: str
    language: str = "same"
    notes: str = Field("", max_length=4000)


def draft_inputs(body: DraftBody):
    if body.format not in studio.FORMATS or body.language not in studio.LANGUAGES:
        raise HTTPException(400, "Unknown format or language")
    if body.format == "custom" and not body.notes.strip():
        raise HTTPException(400, "Describe what you want first.")
    v = video_or_404(body.video_id)
    return v, track_or_404(v, body.lang), db.get_settings()


@app.get("/api/formats")
def formats():
    return [{"id": k, "name": n, "about": a} for k, (n, a, _) in studio.FORMATS.items()]


@app.post("/api/prompt")
def prompt(body: DraftBody):
    v, track, settings = draft_inputs(body)
    return {"text": studio.prompt_for_copy(v, track, body.format, body.language, body.notes, settings["voice"])}


@app.post("/api/generate")
def generate(body: DraftBody):
    v, track, settings = draft_inputs(body)

    return stream_reply(studio.generate(v, track, body.format, body.language, body.notes, settings),
                        lambda text: insert_saved(v, "draft", body.format, text, None))


def stream_reply(pieces, keep):
    """
    Send text as it is written, one JSON object per line, and store it only once complete.
    If the reader leaves, the request to Claude is closed so it doesn't keep writing.
    """
    async def lines():
        text = ""
        try:
            while (piece := await run_in_threadpool(next, pieces, None)) is not None:
                text += piece
                yield json.dumps({"text": piece}) + "\n"
            yield json.dumps({"saved": await run_in_threadpool(keep, text)}) + "\n"
        except RuntimeError as e:
            yield json.dumps({"error": str(e)}) + "\n"
        except Exception as e:
            yield json.dumps({"error": f"Something went wrong while writing: {type(e).__name__}"}) + "\n"
        finally:
            if hasattr(pieces, "close"):
                pieces.close()

    return StreamingResponse(lines(), media_type="application/x-ndjson")


# ---- saved ----------------------------------------------------------------

class SaveBody(BaseModel):
    video_id: str
    text: str = Field(min_length=1)
    start: Optional[float] = None


class TextBody(BaseModel):
    text: str = Field(min_length=1)


def insert_saved(video, kind, fmt, text, start):
    with db.connect() as c:
        return c.execute("INSERT INTO saved(video_id,video_title,kind,format,text,start,created) VALUES(?,?,?,?,?,?,?)",
                         (video["id"], video["title"], kind, fmt, text, start, time.time())).lastrowid


@app.get("/api/saved")
def saved():
    with db.connect() as c:
        return [dict(r) for r in c.execute("SELECT * FROM saved ORDER BY created DESC")]


@app.post("/api/saved")
def save(body: SaveBody):
    return {"id": insert_saved(video_or_404(body.video_id), "quote", None, body.text, body.start)}


@app.put("/api/saved/{saved_id}")
def edit_saved(saved_id: int, body: TextBody):
    with db.connect() as c:
        if not c.execute("UPDATE saved SET text=? WHERE id=?", (body.text, saved_id)).rowcount:
            raise HTTPException(404, "That item was deleted.")
    return {"ok": True}


@app.delete("/api/saved/{saved_id}")
def delete_saved(saved_id: int):
    with db.connect() as c:
        c.execute("DELETE FROM saved WHERE id=?", (saved_id,))
    return {"ok": True}


# ---- research -------------------------------------------------------------

class ProjectBody(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    source_id: Optional[int] = None


class ProjectEdit(BaseModel):
    question: Optional[str] = Field(None, min_length=3, max_length=500)
    notes: Optional[str] = Field(None, max_length=50000)
    source_id: Optional[int] = None


class EvidenceBody(BaseModel):
    video_id: str
    lang: str = ""
    start: Optional[float] = None
    text: str = Field(min_length=1, max_length=10000)
    kind: Literal["transcript", "comment"] = "transcript"


class NoteBody(BaseModel):
    note: str = Field(max_length=4000)


class BriefBody(BaseModel):
    language: Literal["same", "en", "hi", "hinglish"] = "en"


def project_or_404(project_id):
    p = research.get_project(project_id)
    if not p:
        raise HTTPException(404, "That research project was deleted.")
    return p


@app.get("/api/research/patterns")
def research_patterns(source: Optional[int] = None):
    return research.patterns(source)


@app.get("/api/research/find")
def research_find(q: str, source: Optional[int] = None, kind: Literal["transcript", "comment"] = "transcript"):
    search = research.find_comments if kind == "comment" else research.find
    return {"terms": research.query_terms(q), "results": search(q, source),
            "meaning": kind == "transcript" and meaning.enabled()}


@app.get("/api/research/audience")
def research_audience(source: Optional[int] = None):
    return research.audience(source)


@app.get("/api/research/watchlist")
def research_watchlist():
    return research.watchlist()


@app.get("/api/research/compare")
def research_compare():
    return research.compare()


@app.get("/api/projects")
def projects():
    return research.list_projects()


@app.post("/api/projects")
def create_project(body: ProjectBody):
    with db.connect() as c:
        return {"id": c.execute("INSERT INTO projects(question,source_id,created) VALUES(?,?,?)",
                                (body.question.strip(), body.source_id, time.time())).lastrowid}


@app.get("/api/projects/{project_id}")
def project(project_id: int):
    return project_or_404(project_id)


@app.put("/api/projects/{project_id}")
def edit_project(project_id: int, body: ProjectEdit):
    project_or_404(project_id)
    with db.connect() as c:
        for key, value in body.model_dump(exclude_unset=True).items():
            if value is not None or key == "source_id":
                c.execute(f"UPDATE projects SET {key}=? WHERE id=?", (value, project_id))
    return {"ok": True}


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: int):
    with db.connect() as c:
        c.execute("DELETE FROM projects WHERE id=?", (project_id,))
    return {"ok": True}


@app.post("/api/projects/{project_id}/evidence")
def pin(project_id: int, body: EvidenceBody):
    project_or_404(project_id)
    return {"id": research.add_evidence(project_id, video_or_404(body.video_id), body.lang, body.start, body.text, body.kind)}


@app.put("/api/evidence/{evidence_id}")
def edit_evidence(evidence_id: int, body: NoteBody):
    with db.connect() as c:
        if not c.execute("UPDATE evidence SET note=? WHERE id=?", (body.note.strip(), evidence_id)).rowcount:
            raise HTTPException(404, "That evidence was removed.")
    return {"ok": True}


@app.delete("/api/evidence/{evidence_id}")
def unpin(evidence_id: int):
    with db.connect() as c:
        c.execute("DELETE FROM evidence WHERE id=?", (evidence_id,))
    return {"ok": True}


def brief_inputs(project_id, language):
    p, settings = project_or_404(project_id), db.get_settings()
    refs = research.gather(p)
    if not refs:
        raise HTTPException(400, "Nothing in your transcripts matches this question yet. Pin some evidence or reword it.")
    return refs, *research.brief_input(p, refs, language, settings["voice"]), settings


@app.post("/api/projects/{project_id}/prompt")
def brief_prompt(project_id: int, body: BriefBody):
    refs, material, request, _ = brief_inputs(project_id, body.language)
    links = "\n".join(f"[{i}] {exports.watch_url(r['video_id'], r['start'])}" for i, r in enumerate(refs, 1))
    return {"text": "\n\n".join([research.RULES, material, request, "Links for the citations:\n" + links])}


@app.post("/api/projects/{project_id}/brief")
def write_brief(project_id: int, body: BriefBody):
    refs, material, request, settings = brief_inputs(project_id, body.language)
    return stream_reply(studio.stream(research.RULES, material, request, settings),
                        lambda text: research.save_brief(project_id, text, refs) or project_id)


@app.get("/api/projects/{project_id}/export")
def export_project(project_id: int):
    p = project_or_404(project_id)
    return download(research.markdown(p).encode(), exports.filename(p["question"], "md"), "text/markdown")


# ---- settings -------------------------------------------------------------

class SettingsBody(BaseModel):
    languages: Optional[List[str]] = None
    delay: Optional[float] = Field(None, ge=1, le=60)
    proxy_url: Optional[str] = None
    anthropic_api_key: Optional[str] = None
    model: Optional[str] = None
    voice: Optional[str] = Field(None, max_length=4000)
    meaning: Optional[bool] = None


@app.get("/api/settings")
def read_settings():
    s = db.get_settings()
    # Secrets go in but never come back out.
    return {"languages": s["languages"], "delay": s["delay"], "model": s["model"], "voice": s["voice"],
            "models": studio.MODELS, "has_key": bool(s["anthropic_api_key"]), "has_proxy": bool(s["proxy_url"]),
            "ai_ready": studio.ready(s), "meaning": meaning.status()}


@app.put("/api/settings")
def write_settings(body: SettingsBody):
    values = body.model_dump(exclude_none=True)
    if "languages" in values:
        codes = [c.strip().lower() for c in values["languages"] if c.strip()]
        if not codes or not all(re.fullmatch(r"[a-z]{2,3}(-[a-z0-9]{2,8})?", c) for c in codes):
            raise HTTPException(400, "Use language codes separated by commas, such as en, hi.")
        values["languages"] = list(dict.fromkeys(codes))
    if values.get("proxy_url") and not re.match(r"^(https?|socks5h?)://\S+$", values["proxy_url"].strip()):
        raise HTTPException(400, "A proxy looks like http://user:password@host:port")
    if "model" in values and values["model"] not in studio.MODELS:
        raise HTTPException(400, "Unknown model")
    for key in ("proxy_url", "anthropic_api_key"):
        if key in values:
            values[key] = values[key].strip()
    if values.get("meaning") and not meaning.installed():
        raise HTTPException(400, "Install it first: pip install fastembed")
    db.save_settings(values)
    meaning.wake()
    return read_settings()


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/", StaticFiles(directory=STATIC), name="static")
