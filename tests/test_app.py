import csv
import io
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from transcraper import db, exports, insights, server, studio, youtube
from transcraper.worker import Worker


def segs(*lines, step=4.0, overlap=1.5):
    return [{"start": i * step, "duration": step + overlap, "text": t} for i, t in enumerate(lines)]


EN = segs("Why do most people fail at saving money?", "The biggest mistake is waiting for a bigger salary.",
          "I saved 20 percent of every salary for 3 years.", "Compound interest did the rest.",
          "Compound interest is simple but nobody starts.", "So start today with a small amount.",
          "Automate it and forget it.", "That is the whole plan.")
HI = segs("सबसे बड़ी गलती है इंतज़ार करना।", "कंपाउंड इंटरेस्ट समझिए।", "कंपाउंड इंटरेस्ट ज़िंदगी बदल देता है।")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(server, "worker", Worker())  # never started: no network in tests
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(server.worker, "start", lambda: None)
    monkeypatch.setattr(server.watcher, "start", lambda: None)
    monkeypatch.setattr(server.meaning, "loop", lambda: None)
    with TestClient(server.app) as c:
        yield c


def seed(vid="abcdefghijk", title="Money"):
    db.add_source("https://www.youtube.com/@x/videos", "X", "channel", [{"id": vid, "title": title, "channel": "X"}])
    db.store_transcripts(vid, [{"lang": "en", "label": "English", "auto": True, "segments": EN},
                               {"lang": "hi", "label": "Hindi", "auto": False, "segments": HI}])


@pytest.mark.parametrize("raw,expected", [
    ("https://youtu.be/dQw4w9WgXcQ?si=x", ("video", "dQw4w9WgXcQ")),
    ("youtube.com/watch?v=dQw4w9WgXcQ&list=PL1", ("video", "dQw4w9WgXcQ")),
    ("https://m.youtube.com/shorts/dQw4w9WgXcQ", ("video", "dQw4w9WgXcQ")),
    ("@BhajanSaar", ("channel", "https://www.youtube.com/@BhajanSaar/videos")),
    ("https://www.youtube.com/@BhajanSaar/shorts", ("channel", "https://www.youtube.com/@BhajanSaar/shorts")),
    ("https://www.youtube.com/channel/UC123/about", ("channel", "https://www.youtube.com/channel/UC123/videos")),
    ("https://www.youtube.com/playlist?list=PL9", ("playlist", "https://www.youtube.com/playlist?list=PL9")),
])
def test_links(raw, expected):
    assert youtube.parse_link(raw) == expected


@pytest.mark.parametrize("raw", ["https://evil.com/watch?v=dQw4w9WgXcQ", "http://localhost:80/@x",
                                 "https://youtube.com.evil.com/@x", "https://youtu.be/short", "https://youtube.com/", "http://[bad"])
def test_bad_links(raw):
    with pytest.raises(youtube.LinkError):
        youtube.parse_link(raw)


def test_hindi_words_stay_whole():
    assert insights.topics(insights.joined(HI))[0]["term"] == "कंपाउंड इंटरेस्ट"


def test_passages_split_punctuated_and_unpunctuated():
    assert [p["text"] for p in insights.passages(EN)][0] == "Why do most people fail at saving money?"
    raw = segs(*["so this is some speech without any punctuation"] * 30)
    ps = insights.passages(raw)
    assert len(ps) > 5 and max(len(p["text"].split()) for p in ps) <= insights.MAX_WORDS
    assert " ".join(p["text"] for p in ps) == insights.joined(raw)
    assert all(a["start"] <= b["start"] for a, b in zip(ps, ps[1:]))


def test_no_word_lost_in_very_long_sentence():
    raw = segs(" ".join(f"w{i}" for i in range(200)) + ".")
    assert " ".join(p["text"] for p in insights.passages(raw)) == raw[0]["text"]


def test_analyse_tags_and_clips():
    r = insights.analyse(EN)
    tags = {p["text"]: p["tag"] for p in r["passages"]}
    assert tags["The biggest mistake is waiting for a bigger salary."] == "quote"
    assert tags["I saved 20 percent of every salary for 3 years."] in ("number", "quote")
    assert r["clips"] and all(20 <= c["end"] - c["start"] <= 60 for c in r["clips"])
    assert insights.analyse([]) == {"passages": [], "clips": []}


def test_subtitles_do_not_overlap(client):
    seed()
    srt = client.get("/api/videos/abcdefghijk/export?format=srt&lang=en").text
    assert "00:00:00,000 --> 00:00:04,000" in srt and "00:00:04,000 --> 00:00:08,000" in srt


def test_search_spans_caption_lines(client):
    seed()
    hit = client.get("/api/search", params={"q": "the rest. compound"}).json()[0]
    assert hit["hits"][0]["match"] == "the rest. Compound" and 12 <= hit["hits"][0]["start"] <= 16
    assert client.get("/api/search", params={"q": "100%"}).json() == []
    assert client.get("/api/search", params={"q": "गलती"}).json()[0]["lang"] == "hi"


def test_bulk_exports_match_filter_and_are_safe(client):
    seed()
    seed("bbbbbbbbbbb", "=HYPERLINK(1)")
    rows = list(csv.DictReader(io.StringIO(client.get("/api/export?format=csv").content.decode("utf-8-sig"))))
    assert len(rows) == 2 and rows[1]["title"].startswith("'=") and "गलती" in rows[0]["hindi_transcript"]
    assert len(client.get("/api/export?format=json&q=Money").json()) == 1
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/export?format=md").content))
    assert len(z.namelist()) == 4


def test_import_queue_and_reimport_keeps_finished(client, monkeypatch):
    listing = {"title": "Chan", "videos": [{"id": f"video{i:06}", "title": f"V{i}"} for i in range(8)]}
    monkeypatch.setattr(youtube, "list_videos", lambda *a: listing)
    r = client.post("/api/import", json={"urls": ["@chan"]}).json()
    assert (r["found"], r["added"]) == (8, 8)
    db.store_transcripts("video000000", [{"lang": "en", "label": "English", "auto": True, "segments": EN}])
    db.set_status("video000001", "error", "x")
    client.post("/api/import", json={"urls": ["@chan"]})
    assert client.get("/api/status").json()["counts"] == {"ok": 1, "pending": 7, "none": 0, "error": 0}
    # a single link jumps the queue
    monkeypatch.setattr(youtube, "list_videos", lambda *a: {"title": "One", "videos": [{"id": "single00000", "title": "S"}]})
    assert client.post("/api/import", json={"urls": ["https://youtu.be/single00000"]}).json()["video_id"] == "single00000"
    assert db.next_pending()["id"] == "single00000"


def test_old_exports_can_be_imported(client):
    item = {"video_url": "https://www.youtube.com/watch?v=abcdefghijk", "title": "Old", "english_transcript": "Hello there. This is old.", "hindi_transcript": ""}
    r = client.post("/api/import-file", json={"name": "a.json", "items": [item, {"video_url": "nope"}]}).json()
    assert r == {"found": 1, "imported": 1}
    v = client.get("/api/videos/abcdefghijk").json()
    assert v["passages"][0]["start"] is None and v["clips"] == []
    assert client.get("/api/videos/abcdefghijk/export?format=srt").status_code == 400
    assert client.get("/api/videos/abcdefghijk/export?format=md").status_code == 200


def test_secrets_never_come_back(client):
    r = client.put("/api/settings", json={"anthropic_api_key": "sk-ant-secret", "proxy_url": "http://u:pw@h:1"})
    assert r.json()["has_key"] and r.json()["ai_ready"]
    assert "secret" not in r.text and "pw" not in client.get("/api/settings").text


def test_other_sites_are_refused(client):
    assert client.post("/api/queue/clear", headers={"origin": "https://evil.com"}).status_code == 403
    assert client.get("/api/settings", headers={"host": "evil.com"}).status_code == 400


def test_prompt_and_generate(client, monkeypatch):
    seed()
    body = {"video_id": "abcdefghijk", "format": "reel", "language": "hinglish", "notes": "for students"}
    text = client.post("/api/prompt", json=body).json()["text"]
    assert "biggest mistake" in text and "Hinglish" in text and "for students" in text
    assert client.post("/api/prompt", json={**body, "format": "custom", "notes": ""}).status_code == 400
    monkeypatch.setattr(studio, "generate", lambda *a: iter(["Hook: ", "start"]))
    assert '"saved"' in client.post("/api/generate", json=body).text
    assert client.get("/api/saved").json()[0]["text"] == "Hook: start"

    def broken(*a):
        yield "part"
        raise RuntimeError("Nope")
    monkeypatch.setattr(studio, "generate", broken)
    assert '"error": "Nope"' in client.post("/api/generate", json=body).text
    assert len(client.get("/api/saved").json()) == 1


def test_deleting_a_collection_keeps_shared_videos(client):
    seed()
    db.add_source("other", "Other", "playlist", [{"id": "abcdefghijk", "title": "Money"}, {"id": "ccccccccccc", "title": "C"}])
    other = next(s for s in client.get("/api/sources").json() if s["title"] == "Other")
    client.delete(f"/api/sources/{other['id']}")
    assert [v["id"] for v in client.get("/api/videos").json()["videos"]] == ["abcdefghijk"]


def run_worker(monkeypatch, fetch, until):
    monkeypatch.setattr(youtube, "fetch_captions", fetch)
    monkeypatch.setattr("transcraper.worker.BLOCK_BACKOFF", (0.01,))
    monkeypatch.setattr("transcraper.worker.random.uniform", lambda a, b: 0)
    w = Worker()
    w.start()
    w.resume()
    end = time.time() + 5
    while time.time() < end and not until(w):
        time.sleep(0.02)
    assert until(w)
    return w


def test_worker_outcomes(client, monkeypatch):
    db.add_source("s", "S", "channel", [{"id": f"video{i:06}", "title": "t"} for i in range(3)])

    def fetch(vid, *_):
        if vid.endswith("1"):
            raise youtube.NoCaptions("Off")
        if vid.endswith("2"):
            raise ValueError("boom")
        return [{"lang": "en", "label": "English", "auto": True, "segments": EN}]
    run_worker(monkeypatch, fetch, lambda w: db.counts() == {"ok": 1, "none": 1, "error": 1, "pending": 0})


def test_block_stops_queue_and_keeps_videos(client, monkeypatch):
    db.add_source("s", "S", "channel", [{"id": f"video{i:06}", "title": "t"} for i in range(3)])

    def fetch(*_):
        raise youtube.Blocked()
    w = run_worker(monkeypatch, fetch, lambda w: w.state == "blocked")
    assert db.counts()["pending"] == 3 and not w.enabled
    assert db.next_pending()["id"] == "video000001"


def test_fetch_prefers_human_captions(monkeypatch):
    class T:
        def __init__(self, code, auto):
            self.language_code, self.is_generated, self.language = code, auto, code + (" (auto-generated)" if auto else "")

        def fetch(self):
            return [type("S", (), {"start": 0.0, "duration": 1.0, "text": "a\nb"})()]
    monkeypatch.setattr(youtube, "YouTubeTranscriptApi", lambda **k: type("A", (), {"list": lambda s, v: [T("en", True), T("en-GB", False), T("ta", True)]})())
    got = youtube.fetch_captions("x", ["en", "hi"])
    assert [(t["lang"], t["auto"]) for t in got] == [("en-GB", False)] and got[0]["segments"][0]["text"] == "a b"
    assert [t["lang"] for t in youtube.fetch_captions("x", ["fr"])] == ["en-GB"]


@pytest.mark.parametrize("text,expected", [("429 Client Error: Too Many Requests", youtube.Blocked),
                                           ("403 Client Error: Forbidden", youtube.Blocked), ("500 Server Error", RuntimeError)])
def test_rate_limit_page_counts_as_a_block(monkeypatch, text, expected):
    def fail(self, vid):
        raise youtube.YouTubeRequestFailed(vid, Exception(text))
    monkeypatch.setattr(youtube, "YouTubeTranscriptApi", lambda **k: type("A", (), {"list": fail})())
    with pytest.raises(expected):
        youtube.fetch_captions("abcdefghijk", ["en"])


def test_empty_details_are_not_stored(monkeypatch):
    fake = type("Y", (), {"__enter__": lambda s: s, "__exit__": lambda *a: None, "extract_info": lambda *a, **k: {"id": "x"}})
    monkeypatch.setattr(youtube, "_ydl", lambda *a, **k: fake())
    with pytest.raises(youtube.LinkError):
        youtube.fetch_details("abcdefghijk")


def test_abandoned_draft_stops_the_request():
    import asyncio
    closed = []

    def pieces():
        try:
            while True:
                yield "word "
        finally:
            closed.append(True)

    async def leave_early():
        reply = server.stream_reply(pieces(), lambda text: pytest.fail("saved an unfinished draft"))
        assert "word" in await anext(reply.body_iterator)
        await reply.body_iterator.aclose()
    asyncio.run(leave_early())
    assert closed == [True]


@pytest.mark.parametrize("reason", ["max_tokens", "model_context_window_exceeded"])
def test_cut_off_drafts_are_not_called_finished(monkeypatch, reason):
    import anthropic

    class Reply:
        text_stream = ["half"]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def get_final_message(self):
            return type("M", (), {"stop_reason": reason})
    fake = type("C", (), {"beta": type("B", (), {"messages": type("M", (), {"stream": staticmethod(lambda **k: Reply())})})})
    monkeypatch.setattr(anthropic, "Anthropic", lambda **k: fake)
    with pytest.raises(RuntimeError, match="length limit"):
        list(studio.stream("r", "m", "q", {"anthropic_api_key": "k", "model": ""}))


def test_deleting_a_collection_keeps_videos_added_on_their_own(client):
    link = lambda i: {"id": f"video{i:06}", "title": "t"}
    db.add_source("", "", "video", [link(1)])
    a = db.add_source("a", "A", "playlist", [link(1), link(2), link(3)])["source_id"]
    b = db.add_source("b", "B", "playlist", [link(2)])["source_id"]
    db.add_source("", "", "video", [link(3)])  # pasted after the playlist
    client.delete(f"/api/sources/{a}"), client.delete(f"/api/sources/{b}")
    assert {v["id"] for v in client.get("/api/videos").json()["videos"]} == {"video000001", "video000003"}


def test_clearing_the_queue_keeps_finished_transcripts(client):
    db.add_source("", "", "video", [{"id": "video000001", "title": "t"}])
    db.store_transcripts("video000001", [{"lang": "en", "label": "English", "auto": True, "segments": EN}])
    client.post("/api/videos/video000001/retry")
    client.post("/api/queue/clear")
    assert client.get("/api/videos/video000001").json()["tracks"]


def test_import_survives_odd_values(client):
    items = [{"video_url": f"https://youtu.be/ddddddddd{i:02}", "english_transcript": "hello", "title": t, "channel": {"a": 1}}
             for i, t in enumerate([["x"], "cut \ud83d", None, 7])]
    import json
    r = client.post("/api/import-file", content=json.dumps({"name": "odd", "items": items}), headers={"content-type": "application/json"})
    assert r.status_code == 200 and db.counts()["ok"] == 4


def test_same_link_added_twice_at_once(client):
    from concurrent.futures import ThreadPoolExecutor
    for i in range(15):
        with ThreadPoolExecutor(4) as pool:
            added = list(pool.map(lambda _: db.add_source("", "", "video", [{"id": f"race{i:07}", "title": "t"}])["added"], range(4)))
        assert sorted(added) == [0, 0, 0, 1]
