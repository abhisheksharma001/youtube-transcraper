"""Export transcripts for documents, subtitles, spreadsheets and code."""

import csv
import io
import json
import re
import zipfile

from .insights import passages

SINGLE = {"txt": "text/plain", "md": "text/markdown", "srt": "application/x-subrip",
          "vtt": "text/vtt", "json": "application/json"}


def clock(seconds) -> str:
    s = int(seconds or 0)
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def _stamp(seconds, sep):
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}{sep}{ms % 1000:03}"


def watch_url(video_id, start=None):
    return f"https://www.youtube.com/watch?v={video_id}" + (f"&t={int(start)}s" if start else "")


def filename(title, ext):
    safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title or "")
    safe = re.sub(r"\s+", " ", safe).strip(" .")[:80]
    return f"{safe or 'transcript'}.{ext}"


def paragraphs(segments):
    out = []
    for p in passages(segments):
        if p["para"]:
            out.append({"start": p["start"], "text": p["text"]})
        else:
            out[-1]["text"] += " " + p["text"]
    return out


def render(video: dict, track: dict, fmt: str) -> str:
    segments = track["segments"]
    if fmt in ("srt", "vtt"):
        if segments[0]["start"] is None:
            raise ValueError("This transcript was imported without timings, so it can’t become subtitles.")
        sep, out = ("," if fmt == "srt" else "."), ["WEBVTT\n"] if fmt == "vtt" else []
        for i, s in enumerate(segments):
            end = s["start"] + s["duration"]
            if i + 1 < len(segments):  # automatic captions overlap; players then stack lines
                end = min(end, segments[i + 1]["start"])
            text = s["text"].replace("-->", "→")
            out.append(f"{i + 1}\n{_stamp(s['start'], sep)} --> {_stamp(max(end, s['start'] + .05), sep)}\n{text}\n")
        return "\n".join(out)
    if fmt == "json":
        return json.dumps({"video_id": video["id"], "video_url": watch_url(video["id"]), "title": video["title"],
                           "channel": video["channel"], "language": track["lang"], "auto_generated": track["auto"],
                           "topics": [t["term"] for t in track["topics"]], "segments": segments,
                           "text": track["text"]}, ensure_ascii=False, indent=2)
    paras = paragraphs(segments)
    if fmt == "md":
        body = "\n\n".join(
            (f"[{clock(p['start'])}]({watch_url(video['id'], p['start'])}) " if p["start"] is not None else "") + p["text"]
            for p in paras)
        return f"# {video['title']}\n\n{video['channel'] or 'YouTube'} · {watch_url(video['id'])}\n\n{body}\n"
    return f"{video['title']}\n{watch_url(video['id'])}\n\n" + "\n\n".join(p["text"] for p in paras) + "\n"


def _by_language(video, code):
    return next((t for t in video["tracks"] if t["lang"].split("-")[0] == code), None)


def row(video: dict) -> dict:
    """Keeps the column names of the original exporter so existing sheets still work."""
    en, hi = _by_language(video, "en"), _by_language(video, "hi")
    topics = list(dict.fromkeys(t["term"] for track in video["tracks"] for t in track["topics"]))
    out = {
        "video_url": watch_url(video["id"]), "title": video["title"], "channel": video["channel"] or "",
        "english_transcript": en["text"] if en else "", "hindi_transcript": hi["text"] if hi else "",
        "topics_discussed": topics, "en_available": bool(en), "hi_available": bool(hi),
        "other_transcripts": {t["lang"]: t["text"] for t in video["tracks"]
                              if t["lang"].split("-")[0] not in ("en", "hi")},
    }
    if video["error"]:
        out["error"] = video["error"]
    return out


def bulk_json(videos) -> bytes:
    return json.dumps([row(v) for v in videos], ensure_ascii=False, indent=2).encode()


def _cell(value):
    # Titles are written by strangers: stop spreadsheets from running one as a formula.
    return "'" + value if isinstance(value, str) and value[:1] in ("=", "+", "-", "@") else value


def bulk_csv(videos) -> bytes:
    fields = ["video_url", "title", "channel", "english_transcript", "hindi_transcript", "topics_discussed",
              "en_available", "hi_available", "other_transcripts", "error"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fields, restval="")
    w.writeheader()
    for v in videos:
        r = row(v)
        r["topics_discussed"] = ", ".join(r["topics_discussed"])
        r["other_transcripts"] = json.dumps(r["other_transcripts"], ensure_ascii=False) if r["other_transcripts"] else ""
        w.writerow({k: _cell(x) for k, x in r.items()})
    return buf.getvalue().encode("utf-8-sig")  # the BOM makes Excel read Hindi correctly


def bulk_zip(videos, fmt) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for v in videos:
            for t in v["tracks"]:
                z.writestr(filename(f"{v['title'][:60]} [{v['id']}] {t['lang']}", fmt), render(v, t, fmt))
    return buf.getvalue()
