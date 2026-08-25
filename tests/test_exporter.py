"""Offline tests for modules.exporter (JSON/CSV round-trip via tmp_path)."""

import sys
import os
import json

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.exporter import export_json, export_csv, generate_output_paths


SAMPLE_DATA = [
    {
        "video_url": "https://www.youtube.com/watch?v=vid1",
        "title": "Video One",
        "english_transcript": "hello world",
        "hindi_transcript": "नमस्ते दुनिया",
        "topics_discussed": ["hello world", "नमस्ते"],
        "en_available": True,
        "hi_available": True,
    },
    {
        "video_url": "https://www.youtube.com/watch?v=vid2",
        "title": "Video Two",
        "english_transcript": "",
        "hindi_transcript": "",
        "topics_discussed": [],
        "en_available": False,
        "hi_available": False,
        "error": "No English or Hindi transcript available",
    },
]


def test_json_round_trip(tmp_path):
    out = tmp_path / "transcripts.json"
    export_json(SAMPLE_DATA, str(out))

    with open(out, encoding="utf-8") as f:
        loaded = json.load(f)

    assert loaded == SAMPLE_DATA


def test_json_preserves_hindi_chars(tmp_path):
    out = tmp_path / "transcripts.json"
    export_json(SAMPLE_DATA, str(out))
    raw = out.read_text(encoding="utf-8")
    assert "नमस्ते" in raw


def test_csv_round_trip(tmp_path):
    out = tmp_path / "transcripts.csv"
    export_csv(SAMPLE_DATA, str(out))

    df = pd.read_csv(out)
    assert list(df.columns) == [
        "video_url", "title", "english_transcript", "hindi_transcript",
        "topics_discussed", "en_available", "hi_available", "error",
    ]
    assert len(df) == 2
    row0 = df.iloc[0]
    assert row0["video_url"].endswith("vid1")
    assert row0["topics_discussed"] == "hello world, नमस्ते"
    assert bool(row0["en_available"]) is True
    # Empty topics become NaN when read back — treat as empty string case
    assert pd.isna(df.iloc[1]["topics_discussed"]) or df.iloc[1]["topics_discussed"] == ""


def test_export_returns_absolute_path(tmp_path):
    out = tmp_path / "x.json"
    path = export_json(SAMPLE_DATA, str(out))
    assert os.path.isabs(path)


def test_generate_output_paths_structure():
    paths = generate_output_paths("mychannel")
    assert "json" in paths and "csv" in paths
    assert "mychannel_" in paths["json"]
    assert paths["json"].startswith("output")
    assert paths["csv"].endswith(".csv")
