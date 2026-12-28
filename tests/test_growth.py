import sqlite3
import time

import pytest

from transcraper import db, insights, meaning, research, server, watcher, youtube

from .test_app import EN, client, segs  # noqa: F401

DAY = 86400


def track(lines=EN):
    return [{"lang": "en", "label": "English", "auto": True, "segments": lines}]


def add(source, n, prefix, lines=EN, **extra):
    vids = [{"id": f"{prefix}{i:0{11 - len(prefix)}}", "title": f"{prefix}{i}", "channel": source, "views": 100,
             "published": time.time() - i * DAY, **extra} for i in range(n)]
    sid = db.add_source(source, source, "channel", vids)["source_id"]
    for v in vids:
        db.store_transcripts(v["id"], track(lines))
    return sid, [v["id"] for v in vids]


def test_views_are_compared_with_videos_of_the_same_age(client):
    now = time.time()
    old = [{"id": f"old{i:08}", "title": "o", "channel": "C", "views": 10000, "published": now - (900 + i) * DAY} for i in range(20)]
    new = [{"id": f"new{i:08}", "title": "n", "channel": "C", "views": 1000 if i == 5 else 200, "published": now - (i + 1) * DAY} for i in range(20)]
    db.add_source("c", "C", "channel", old + new)
    lift = research.lifts()
    assert lift["new00000005"] == 5.0 and lift["old00000005"] == 1.0 and lift["new00000009"] == 1.0


def test_comments_are_stored_searched_and_summarised(client, monkeypatch):
    _, ids = add("C", 6, "vid")
    calls = []

    def fetch(vid, limit=100, proxy=""):
        calls.append(vid)
        return [{"text": "Please make a video on investing for students", "likes": 40}, {"text": "This changed my life completely", "likes": 90}]
    monkeypatch.setattr(youtube, "fetch_comments", fetch)
    assert len(client.get("/api/research/audience").json()["next"]) == 6
    for _ in range(2):
        assert client.post(f"/api/videos/{ids[0]}/comments").json()[0]["likes"] == 90
    assert calls == [ids[0]]  # second open is served from the library
    a = client.get("/api/research/audience").json()
    assert a["asks"][0]["text"].startswith("Please make") and a["liked"][0]["likes"] == 90 and ids[0] not in a["next"]
    hit = client.get("/api/research/find", params={"q": "investing", "kind": "comment"}).json()["results"][0]
    pid = client.post("/api/projects", json={"question": "investing for students"}).json()["id"]
    client.post(f"/api/projects/{pid}/evidence", json={**{k: hit[k] for k in ("video_id", "text", "kind")}})
    assert "[1] Viewer comment on “vid0”" in client.post(f"/api/projects/{pid}/prompt", json={}).json()["text"]
    client.delete(f"/api/videos/{ids[0]}")
    assert client.get("/api/research/audience").json()["comments"] == 0


def test_new_uploads_are_not_called_slow(client):
    sid, ids = add("C", 8, "vid")
    client.put(f"/api/sources/{sid}", json={"watch": True})
    with db.connect() as c:
        c.execute("UPDATE videos SET views=10 WHERE id IN (?,?)", (ids[0], ids[6]))
    lift = {v["id"]: v["lift"] for v in client.get("/api/research/watchlist").json()["videos"]}
    assert lift[ids[0]] is None and lift[ids[6]] == 0.1


@pytest.mark.parametrize("text,ask,useful", [
    ("Satsang kab milega Prabhu", True, None), ("सर बचत कैसे करें", True, None), ("Which book is this?", True, None),
    ("Radhe Radhe Guru ji koti koti pranam", False, False), ("राधा वल्लभ श्री हरिवंश 🙏🙏", False, False), ("❤❤❤❤❤❤❤❤❤❤❤❤❤", False, False),
    ("Started this in January and finally sleep well", False, True)])
def test_comment_sorting(text, ask, useful):
    assert insights.is_request(text) is ask
    assert useful is None or insights.says_something(text) is useful


def test_empty_comments_are_remembered(client, monkeypatch):
    _, ids = add("C", 1, "vid")
    monkeypatch.setattr(youtube, "fetch_comments", lambda *a, **k: [])
    assert client.post(f"/api/videos/{ids[0]}/comments").json() == []
    assert client.get("/api/research/audience").json()["next"] == []


def test_watch_adds_only_new_videos_and_tracks_growth(client, monkeypatch):
    sid, ids = add("https://www.youtube.com/@c/videos", 6, "vid")
    db.set_status(ids[4], "none", "off")
    with db.connect() as c:
        c.execute("UPDATE videos SET added=added-?", (10 * DAY,))
        c.execute("UPDATE views_log SET at=at-?", (DAY,))
    client.put(f"/api/sources/{sid}", json={"watch": True})
    assert watcher.due() == [sid]
    listing = [{"id": "freshvideo0", "title": "Fresh", "channel": "C", "views": 50, "published": time.time()},
               {"id": ids[0], "title": "x", "views": 1100}, {"id": ids[4], "title": "x", "views": 100}]
    monkeypatch.setattr(youtube, "list_videos", lambda *a: {"title": "C", "videos": listing})
    assert client.post(f"/api/sources/{sid}/check").json() == {"added": 1}
    assert watcher.due() == [] and db.counts()["pending"] == 1  # the old captionless video isn't retried forever
    w = client.get("/api/research/watchlist").json()
    assert w["videos"][0]["id"] == "freshvideo0"
    assert next(v for v in w["videos"] if v["id"] == ids[0])["gain"] == pytest.approx(1000, abs=5)


def test_watch_never_restarts_a_paused_queue(client, monkeypatch):
    sid, _ = add("https://www.youtube.com/@c/videos", 1, "vid")
    db.add_source("p", "P", "playlist", [{"id": "waiting0000", "title": "w"}])
    monkeypatch.setattr(youtube, "list_videos", lambda *a: {"title": "C", "videos": [{"id": "freshvideo0", "title": "F"}]})
    monkeypatch.setattr(watcher.worker, "resume", lambda: pytest.fail("resumed"))
    watcher.check(sid)


def test_failed_check_is_reported(client, monkeypatch):
    sid, _ = add("https://www.youtube.com/@c/videos", 1, "vid")
    client.put(f"/api/sources/{sid}", json={"watch": True})

    def fail(*a):
        raise youtube.LinkError("gone")
    monkeypatch.setattr(youtube, "list_videos", fail)
    assert client.post(f"/api/sources/{sid}/check").status_code == 502
    assert client.get("/api/research/watchlist").json()["sources"][0]["check_error"] == "gone"


def test_compare_finds_uncovered_topics(client):
    assert client.get("/api/research/compare").json()["mine"] == 0
    sid, _ = add("Mine", 2, "min", segs("Compound interest is great.", "I love compound interest."))
    add("Other", 6, "oth", segs("Compound interest and index funds.", "Index funds beat compound interest.", "Buy index funds."))
    client.put(f"/api/sources/{sid}", json={"mine": True})
    r = client.get("/api/research/compare").json()
    assert "index funds" in [t["term"] for t in r["gaps"]]
    assert "compound interest" in [t["term"] for t in r["shared"]] and "compound interest" not in [t["term"] for t in r["gaps"]]


def test_meaning_adds_to_word_search(client, monkeypatch):
    np = pytest.importorskip("numpy")
    monkeypatch.setattr(meaning, "installed", lambda: True)
    monkeypatch.setattr(meaning, "_embed", lambda texts: np.array(
        [[1, 0] if any(w in t.lower() for w in ("rice", "dinner")) else [0, 1] for t in texts], dtype="float32"))
    _, ids = add("C", 1, "vid", segs("We cook rice at home."))
    add("D", 1, "oth", segs("Cars are fast."))
    assert research.find("dinner") == []
    client.put("/api/settings", json={"meaning": True})
    while meaning.index_batch():
        pass
    assert [r["video_id"] for r in research.find("dinner")] == ids
    client.delete(f"/api/videos/{ids[0]}")
    assert research.find("dinner") == []


def test_meaning_needs_its_package(client, monkeypatch):
    monkeypatch.setattr(meaning, "installed", lambda: False)
    assert client.put("/api/settings", json={"meaning": True}).status_code == 400
    assert client.get("/api/settings").json()["meaning"]["enabled"] is False


def test_first_version_libraries_are_upgraded(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    con = sqlite3.connect(tmp_path / "library.db")
    con.executescript("""CREATE TABLE sources(id INTEGER PRIMARY KEY, url TEXT UNIQUE, title TEXT, kind TEXT, created REAL);
      CREATE TABLE videos(id TEXT PRIMARY KEY, title TEXT, channel TEXT, duration REAL, views INTEGER,
        status TEXT NOT NULL DEFAULT 'pending', error TEXT, priority INTEGER DEFAULT 0, seq INTEGER, added REAL, details TEXT);
      INSERT INTO videos(id,title,status) VALUES('abcdefghijk','Old','ok');""")
    con.close()
    db.init()
    db.init()
    assert db.get_video("abcdefghijk")["published"] is None
    assert research.watchlist() == {"sources": [], "videos": []}


@pytest.mark.parametrize("body,expected", [
    ('<transcript><text start="0.5" dur="2">नमस्ते दोस्तों</text></transcript>', "नमस्ते दोस्तों"), ("", youtube.Blocked)])
def test_real_caption_library_with_faked_replies(monkeypatch, body, expected):
    """Runs the installed library itself; only the network is replaced."""
    import requests
    tracks = [{"baseUrl": "https://www.youtube.com/api/timedtext?v=x&lang=hi", "name": {"runs": [{"text": "Hindi (auto-generated)"}]},
               "languageCode": "hi", "kind": "asr"}]
    player = {"playabilityStatus": {"status": "OK"},
              "captions": {"playerCaptionsTracklistRenderer": {"captionTracks": tracks, "translationLanguages": []}}}

    class Reply:
        status_code = 200

        def __init__(self, text=""):
            self.text = text

        def json(self):
            return player

        def raise_for_status(self):
            pass
    monkeypatch.setattr(requests.Session, "get", lambda self, url, **k: Reply('"INNERTUBE_API_KEY": "abc"' if "/watch" in url else body))
    monkeypatch.setattr(requests.Session, "post", lambda self, url, **k: Reply())
    if isinstance(expected, str):
        track, = youtube.fetch_captions("abcdefghijk", ["hi", "en"])
        assert track["segments"][0]["text"] == expected and track["label"] == "Hindi" and track["auto"]
    else:
        with pytest.raises(expected):
            youtube.fetch_captions("abcdefghijk", ["hi", "en"])


@pytest.mark.parametrize("kind,limit", [("channel", watcher.LATEST), ("playlist", 0)])
def test_watched_playlists_are_read_to_the_end(client, monkeypatch, kind, limit):
    sid = db.add_source("u", "U", kind, [{"id": "video000000", "title": "v"}])["source_id"]
    asked = []
    monkeypatch.setattr(youtube, "list_videos", lambda k, url, n, proxy: asked.append(n) or {"title": "U", "videos": []})
    watcher.check(sid)
    assert asked == [limit]
