"""Everything that talks to YouTube: listing videos, captions and details."""

import json
import re
import urllib.parse
import urllib.request
from xml.etree.ElementTree import ParseError

import yt_dlp
from youtube_transcript_api import (
    AgeRestricted, CouldNotRetrieveTranscript, IpBlocked, PoTokenRequired, RequestBlocked,
    TranscriptsDisabled, VideoUnavailable, VideoUnplayable, YouTubeRequestFailed,
    YouTubeTranscriptApi,
)
from youtube_transcript_api.proxies import GenericProxyConfig

HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
         "youtu.be", "www.youtube-nocookie.com", "youtube-nocookie.com"}
VIDEO_ID = re.compile(r"^[\w-]{11}$")
TABS = ("videos", "shorts", "streams")


class LinkError(ValueError):
    """The link can't be used; the message is written for the person who pasted it."""


class Blocked(Exception):
    """YouTube is refusing requests from this network."""


class NoCaptions(Exception):
    """This video will never have a transcript, so there is no point retrying."""


def parse_link(raw: str, tab: str = "videos"):
    """Return (kind, canonical URL or video ID) for a pasted link or @handle."""
    raw = raw.strip()
    if re.fullmatch(r"@[^\s/]+", raw):
        raw = "https://www.youtube.com/" + raw
    if "://" not in raw:
        raw = "https://" + raw
    try:
        u = urllib.parse.urlparse(raw)
        host = (u.hostname or "").lower()
    except ValueError:
        host = ""
    if host not in HOSTS:
        raise LinkError(f"“{raw.removeprefix('https://')[:80]}” isn’t a YouTube link.")
    query = urllib.parse.parse_qs(u.query)
    parts = [p for p in u.path.split("/") if p]

    video = None
    if host == "youtu.be" and parts:
        video = parts[0]
    elif parts[:1] == ["watch"]:
        video = query.get("v", [""])[0]
    elif len(parts) > 1 and parts[0] in ("shorts", "live", "embed", "v"):
        video = parts[1]
    if video is not None:
        if not VIDEO_ID.match(video):
            raise LinkError("That video link looks cut off. Copy it again from YouTube.")
        return "video", video

    if parts[:1] == ["playlist"] and query.get("list"):
        return "playlist", "https://www.youtube.com/playlist?list=" + urllib.parse.quote(query["list"][0])

    if parts and parts[0].startswith("@"):
        base, rest = parts[0], parts[1:]
    elif len(parts) > 1 and parts[0] in ("channel", "c", "user"):
        base, rest = "/".join(parts[:2]), parts[2:]
    else:
        raise LinkError("Paste a link to a video, playlist or channel.")
    if rest and rest[0] in TABS:
        tab = rest[0]
    return "channel", f"https://www.youtube.com/{base}/{tab if tab in TABS else 'videos'}"


def _ydl(proxy: str, **extra):
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "socket_timeout": 20,
            "noprogress": True, **extra}
    if proxy:
        opts["proxy"] = proxy
    return yt_dlp.YoutubeDL(opts)


def _clean_error(e: Exception) -> str:
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).removeprefix("ERROR: ")
    return text.split("; please report")[0].strip()[:300]


def _oembed(video_id: str, proxy: str) -> dict:
    """Title and channel from YouTube's public embed endpoint. Missing data is fine."""
    url = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(
        f"https://www.youtube.com/watch?v={video_id}", safe="")
    handlers = [urllib.request.ProxyHandler({"http": proxy, "https": proxy})] if proxy else []
    try:
        with urllib.request.build_opener(*handlers).open(url, timeout=10) as r:
            data = json.load(r)
        return {"title": data.get("title"), "channel": data.get("author_name")}
    except Exception:
        return {}


def list_videos(kind: str, target: str, limit: int = 0, proxy: str = "") -> dict:
    """Resolve a parsed link to a title and a list of videos, newest first for channels."""
    if kind == "video":
        info = _oembed(target, proxy)
        return {"title": info.get("title") or target, "videos": [{"id": target, **info}]}
    # Channel lists only say "3 weeks ago"; this turns that into an approximate date.
    extra = {"extract_flat": "in_playlist", "extractor_args": {"youtubetab": {"approximate_date": [""]}}}
    if limit:
        extra["playlistend"] = limit
    try:
        with _ydl(proxy, **extra) as ydl:
            info = ydl.extract_info(target, download=False) or {}
    except yt_dlp.utils.DownloadError as e:
        raise LinkError(f"YouTube couldn’t open that {kind}: {_clean_error(e)}") from e
    owner = info.get("channel") or info.get("uploader")
    videos, seen = [], set()
    for e in _flatten(info.get("entries")):
        vid = e.get("id") or ""
        if not VIDEO_ID.match(vid) or vid in seen:
            continue
        seen.add(vid)
        videos.append({"id": vid, "title": e.get("title"), "duration": e.get("duration"),
                       "views": e.get("view_count"),
                       "published": e.get("timestamp"),
                       "channel": e.get("channel") or e.get("uploader") or (owner if kind == "channel" else None)})
    title = owner if kind == "channel" and owner else info.get("title") or target
    return {"title": title, "videos": videos}


def _flatten(entries):
    for e in entries or []:
        if not e:
            continue
        if e.get("entries") is not None:
            yield from _flatten(e["entries"])
        else:
            yield e


def fetch_captions(video_id: str, languages: list, proxy: str = "") -> list:
    """
    Fetch one track per preferred language, or the video's own language if none match.
    Captions a person wrote win over automatic ones.
    """
    api = YouTubeTranscriptApi(
        proxy_config=GenericProxyConfig(http_url=proxy, https_url=proxy) if proxy else None)
    try:
        available = sorted(api.list(video_id), key=lambda t: t.is_generated)
        chosen = []
        for want in languages:
            match = next((t for t in available
                          if t.language_code.split("-")[0].lower() == want.split("-")[0].lower()), None)
            if match and match not in chosen:
                chosen.append(match)
        tracks = []
        for t in chosen or available[:1]:
            segments = [{"start": round(s.start, 2), "duration": round(s.duration, 2),
                         "text": re.sub(r"\s+", " ", s.text).strip()} for s in t.fetch()]
            segments = [s for s in segments if s["text"]]
            if segments:
                tracks.append({"lang": t.language_code,
                               "label": re.sub(r"\s*\(auto-generated\)", "", t.language),
                               "auto": t.is_generated, "segments": segments})
    # An empty reply is how YouTube refuses a caption request; the library can't parse it.
    except (IpBlocked, RequestBlocked, ParseError) as e:  # also covers language fetches that fail midway
        raise Blocked() from e
    except TranscriptsDisabled as e:
        raise NoCaptions("Captions are turned off for this video") from e
    except (VideoUnavailable, VideoUnplayable) as e:
        raise NoCaptions("Video is private, removed or not playable") from e
    except AgeRestricted as e:
        raise NoCaptions("Video is age-restricted") from e
    except PoTokenRequired as e:
        raise NoCaptions("YouTube requires a signed-in player for these captions") from e
    except YouTubeRequestFailed as e:
        if re.search(r"\b(?:403|429) Client Error|google\.com/sorry", str(e)):
            raise Blocked() from e
        raise RuntimeError("YouTube refused the request. Try again later.") from e
    except CouldNotRetrieveTranscript as e:
        raise RuntimeError(f"YouTube returned an unexpected response ({type(e).__name__})") from e
    except OSError as e:  # requests' network errors
        if "/sorry/" in str(e):
            raise Blocked() from e
        raise RuntimeError("Couldn’t reach YouTube. Check your internet connection or proxy.") from e
    if not tracks:
        raise NoCaptions("No captions on this video")
    return tracks


def fetch_comments(video_id: str, limit: int = 100, proxy: str = "") -> list:
    """The top comments, without names or replies."""
    args = {"youtube": {"max_comments": [str(limit), str(limit), "0", "0"], "comment_sort": ["top"]}}
    try:
        with _ydl(proxy, ignore_no_formats_error=True, getcomments=True, extractor_args=args) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}",
                                    download=False, process=False) or {}
            ydl.post_extract(info)  # comments are only downloaded at this point
    except yt_dlp.utils.DownloadError as e:
        raise LinkError(_clean_error(e)) from e
    if not info.get("title"):
        raise LinkError("it asked for a bot check. Wait a while, then try again.")
    return [{"text": c["text"].strip(), "likes": c.get("like_count") or 0}
            for c in info.get("comments") or [] if (c.get("text") or "").strip()]


def fetch_details(video_id: str, proxy: str = "") -> dict:
    """Description, tags and chapters: one heavier request, made only when asked for."""
    try:
        with _ydl(proxy, ignore_no_formats_error=True) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}",
                                    download=False, process=False) or {}
    except yt_dlp.utils.DownloadError as e:
        raise LinkError(_clean_error(e)) from e
    if not info.get("title"):  # what yt-dlp returns when YouTube asks for a bot check
        raise LinkError("it asked for a bot check. Wait a while, then try again.")
    date = info.get("upload_date") or ""
    return {
        "timestamp": info.get("timestamp"),
        "description": info.get("description") or "",
        "tags": info.get("tags") or [],
        "chapters": [{"start": c.get("start_time") or 0, "title": c.get("title") or ""}
                     for c in info.get("chapters") or []],
        "views": info.get("view_count"), "likes": info.get("like_count"),
        "published": f"{date[:4]}-{date[4:6]}-{date[6:]}" if len(date) == 8 else None,
        "title": info.get("title"), "channel": info.get("channel") or info.get("uploader"),
        "duration": info.get("duration"),
    }
