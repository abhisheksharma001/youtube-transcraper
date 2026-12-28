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


def test_hindi_number_words_are_numbers():
    from transcraper.insights import NUMBER
    assert all(NUMBER.search(t) for t in ("दो करोड़ लोग", "दस हज़ार रुपये", "तीन प्रतिशत लोग", "५० लोग"))
    assert not any(NUMBER.search(t) for t in ("हर दिन", "तालाब में"))


def test_numbers_can_be_searched(client):
    seed()
    assert research.query_terms("80/20 rule") == ["rule", "80", "20"]
    assert "20 percent" in research.find("20")[0]["text"]


def test_short_topics_do_not_match_longer_words(client):
    other = [{"id": f"other{i:06}", "title": "o", "channel": "O"} for i in range(2)]
    db.add_source("o", "O", "channel", other)
    mine = db.add_source("m", "M", "channel", [{"id": "minee000000", "title": "m", "channel": "M"}])["source_id"]
    track = lambda *lines: [{"lang": "hi", "label": "Hindi", "auto": True, "segments": segs(*lines)}]
    for v in other:
        db.store_transcripts(v["id"], track("योग से शांति मिलती", "योग रोज़ कीजिए", "योग सरल साधना"))
    db.store_transcripts("minee000000", track("समाज में योगदान दीजिए"))
    client.put(f"/api/sources/{mine}", json={"mine": True})
    r = client.get("/api/research/compare").json()
    assert "योग" in [t["term"] for t in r["gaps"]] and "योग" not in [t["term"] for t in r["shared"]]


def test_everyday_hindi_words_are_not_topics():
    from transcraper.insights import topics
    assert [t["term"] for t in topics("सबसे पहले निवेश हम सबसे ज़्यादा निवेश आपको निवेश", 5)][0] == "निवेश"
