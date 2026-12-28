from transcraper import db, research, studio

from .test_app import EN, HI, client, seed, segs  # noqa: F401

VID = "abcdefghijk"


def channel(n=6):
    vids = [{"id": f"video{i:06}", "title": f"V{i}", "channel": "C", "views": 100 if i else 1000} for i in range(n)]
    db.add_source("c", "C", "channel", vids)
    for v in vids:
        db.store_transcripts(v["id"], [{"lang": "en", "label": "English", "auto": True, "segments": EN}])
    return vids


def test_find_ranks_words_not_phrases_in_both_scripts(client):
    seed()
    assert "salary" in client.get("/api/research/find", params={"q": "how does salary affect saving?"}).json()["results"][0]["text"]
    hit = client.get("/api/research/find", params={"q": "इंतज़ार"}).json()["results"]
    assert hit and hit[0]["lang"] == "hi"
    for odd in ('"', "AND OR *", "a:b (c", "100%", "", "???"):
        assert client.get("/api/research/find", params={"q": odd}).status_code == 200


def test_find_respects_scope_and_spreads_across_videos(client):
    channel()
    seed()
    x = next(s for s in client.get("/api/sources").json() if s["title"] == "X")
    assert {r["video_id"] for r in research.find("interest", x["id"])} == {VID}
    assert len({r["video_id"] for r in research.find("interest", limit=7)}) == 7


def test_patterns_compare_with_channel(client):
    channel()
    p = client.get("/api/research/patterns").json()
    assert [(v["id"], v["lift"]) for v in p["standouts"]] == [("video000000", 10.0)]
    assert next(t for t in p["topics"] if t["term"] == "compound interest")["videos"] == 6
    assert p["openings"][0]["video_id"] == "video000000" and p["questions"]


def test_repeats_are_merged(client):
    channel()
    assert len(client.get("/api/research/patterns").json()["openings"]) == 1
    db.store_transcripts("video000000", [{"lang": "en", "label": "E", "auto": True, "segments": segs("Robot robot.")}])
    db.store_transcripts("video000001", [{"lang": "en", "label": "E", "auto": True, "segments": segs("Robots robots.")}])
    assert [t["videos"] for t in research.patterns()["topics"] if t["term"].startswith("robot")] == [2]


def test_question_words_that_carry_meaning_are_searched():
    assert research.query_terms("How long does it take to build a habit?") == ["long", "take", "build", "habit"]


def test_patterns_do_not_compare_tiny_channels(client):
    channel(3)
    p = client.get("/api/research/patterns").json()
    assert p["standouts"] == [] and p["comparable"] == 0


def test_two_languages_count_once(client):
    seed()
    assert all(t["videos"] == 1 for t in client.get("/api/research/patterns").json()["topics"])
    assert client.get("/api/research/patterns").json()["transcripts"] == 1


def test_index_follows_deletes_and_refetches(client):
    seed()
    seed()
    assert len([r for r in research.find("automate") if r["lang"] == "en"]) == 1
    client.delete(f"/api/videos/{VID}")
    assert research.find("automate") == []
    with db.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 0
        c.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('integrity-check')")


def test_older_library_gets_indexed(client):
    seed()
    with db.connect() as c:
        c.execute("DELETE FROM chunks")
        c.execute("PRAGMA user_version=0")
    research.build_index()
    assert research.find("automate")


def test_project_flow(client, monkeypatch):
    seed()
    pid = client.post("/api/projects", json={"question": "Why do people fail at saving?"}).json()["id"]
    pin = {"video_id": VID, "lang": "en", "start": 4.0, "text": "The biggest mistake is waiting."}
    eid = client.post(f"/api/projects/{pid}/evidence", json=pin).json()["id"]
    assert client.post(f"/api/projects/{pid}/evidence", json=pin).json()["id"] == eid  # no duplicates
    client.put(f"/api/evidence/{eid}", json={"note": "Use as hook"})
    client.put(f"/api/projects/{pid}", json={"notes": "Beginners"})
    prompt = client.post(f"/api/projects/{pid}/prompt", json={"language": "en"}).json()["text"]
    assert "[1] “Money” at 0:04\nThe biggest mistake is waiting." in prompt and "Use as hook" in prompt and "Beginners" in prompt

    monkeypatch.setattr(studio, "stream", lambda *a: iter(["They wait [1]. ", "Odd [99]."]))
    assert '"saved"' in client.post(f"/api/projects/{pid}/brief", json={}).text
    md = client.get(f"/api/projects/{pid}/export").text
    assert f"[\\[1\\]](https://www.youtube.com/watch?v={VID}&t=4s)" in md and "Odd [99]" in md and "Use as hook" in md

    def broken(*a):
        yield "half"
        raise RuntimeError("Nope")
    monkeypatch.setattr(studio, "stream", broken)
    client.post(f"/api/projects/{pid}/brief", json={})
    assert client.get(f"/api/projects/{pid}").json()["brief"].startswith("They wait")  # a failed rewrite keeps the old one

    client.delete(f"/api/videos/{VID}")
    assert client.get(f"/api/projects/{pid}").json()["evidence"][0]["note"] == "Use as hook"
    client.delete(f"/api/projects/{pid}")
    assert client.get(f"/api/projects/{pid}").status_code == 404


def test_brief_needs_something_to_read(client):
    pid = client.post("/api/projects", json={"question": "Anything at all?"}).json()["id"]
    assert client.post(f"/api/projects/{pid}/brief", json={}).status_code == 400


def test_hindi_question_words_count_without_a_question_mark():
    # Automatic Hindi captions have no punctuation, so the opening word is the only sign of a question.
    from transcraper.insights import analyse
    lines = ["क्या हम रोज़ सुबह जल्दी उठ पाते हैं", "क्यों हम अपना काम कल पर टालते रहते हैं",
             "कैसे शुरू करें यह सवाल सबके मन में आता है", "क्यारी में आज नए फूल खिले हुए हैं"]
    found = analyse([{"start": i * 6.0, "duration": 4.0, "text": t} for i, t in enumerate(lines)])["passages"]
    assert [p["tag"] for p in found] == ["question", "question", "question", None]


def test_research_limited_to_a_collection_searches_everything_once_it_is_gone(client):
    channel()
    seed()
    x = next(s for s in client.get("/api/sources").json() if s["title"] == "X")
    by_delete = client.post("/api/projects", json={"question": "compound interest", "source_id": x["id"]}).json()["id"]
    assert client.delete(f"/api/sources/{x['id']}").status_code == 200
    # The page shows "All videos" for a collection that no longer exists, and the next collection reuses its number.
    assert client.get(f"/api/projects/{by_delete}").json()["source_id"] is None
    assert client.post(f"/api/projects/{by_delete}/prompt", json={}).status_code == 200

    db.add_source("p", "Emptied", "playlist", [])  # what "Remove waiting" leaves of a collection it empties
    w = next(s for s in client.get("/api/sources").json() if s["title"] == "Emptied")
    by_clear = client.post("/api/projects", json={"question": "compound interest", "source_id": w["id"]}).json()["id"]
    assert client.post("/api/queue/clear").status_code == 200
    assert client.get(f"/api/projects/{by_clear}").json()["source_id"] is None
