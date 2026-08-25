"""Offline tests for modules.scraper (URL normalization, entry flattening)."""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.scraper import _normalize_channel_url, _extract_entries


def test_handle_url_gets_videos_tab():
    assert _normalize_channel_url("https://www.youtube.com/@BhajanSaar") == \
        "https://www.youtube.com/@BhajanSaar/videos"


def test_trailing_slash_handled():
    assert _normalize_channel_url("https://www.youtube.com/@somechannel/") == \
        "https://www.youtube.com/@somechannel/videos"


def test_existing_videos_tab_unchanged():
    url = "https://www.youtube.com/@BhajanSaar/videos"
    assert _normalize_channel_url(url) == url


def test_other_tabs_unchanged():
    for tab in ("/shorts", "/streams", "/live"):
        url = f"https://www.youtube.com/@chan{tab}"
        assert _normalize_channel_url(url) == url


def test_playlist_and_watch_urls_unchanged():
    playlist = "https://www.youtube.com/playlist?list=PL123"
    watch = "https://www.youtube.com/watch?v=abc123"
    assert _normalize_channel_url(playlist) == playlist
    assert _normalize_channel_url(watch) == watch


def test_channel_id_and_legacy_urls_get_videos_tab():
    assert _normalize_channel_url("https://www.youtube.com/channel/UCabc123").endswith("/videos")
    assert _normalize_channel_url("https://www.youtube.com/c/somename").endswith("/videos")
    assert _normalize_channel_url("https://www.youtube.com/user/somename").endswith("/videos")


def test_extract_entries_flattens_nested_playlists():
    entries = [
        {
            "_type": "playlist",
            "entries": [
                {"id": "vid1", "title": "Video One", "duration": 100},
                None,
            ],
        },
        {"id": "vid2", "title": "Video Two", "duration": 200},
        None,
    ]
    videos = _extract_entries(entries)
    assert [v["video_id"] for v in videos] == ["vid1", "vid2"]
    assert videos[0]["url"] == "https://www.youtube.com/watch?v=vid1"


def test_extract_entries_skips_channel_ids():
    entries = [
        {"id": "UCthisisachannelid", "title": "Channel Page"},
        {"id": "realvid", "title": "Real Video", "duration": None},
    ]
    videos = _extract_entries(entries)
    assert [v["video_id"] for v in videos] == ["realvid"]
    # Missing duration key still handled
    assert videos[0]["duration"] is None


def test_extract_entries_empty():
    assert _extract_entries([]) == []
