"""Offline tests for modules.extractor (stopwords, bigrams, Hindi/English)."""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.extractor import clean_text, extract_keywords, extract_topics_for_video


def test_stopwords_filtered_out():
    assert extract_keywords("the and of is are but or") == []


def test_empty_text_returns_empty():
    assert extract_keywords("") == []
    assert extract_keywords(None) == []


def test_clean_text_strips_urls_and_lowercases():
    cleaned = clean_text("Check https://example.com/x NOW")
    assert "http" not in cleaned
    assert cleaned.endswith("now")


def test_single_char_words_dropped():
    # "a", "I" become single chars after cleaning; punctuation removed
    top = extract_keywords("a b I x y realword realword realword")
    assert all(w.startswith("realword") for w in top)
    assert "realword" in top


def test_bigram_outranks_unigrams():
    text = "cricket match cricket match cricket match"
    top = extract_keywords(text, top_n=5)
    # bigram appears 3 times -> weight 4.5 vs unigram count 3/3
    assert top[0] == "cricket match"


def test_hindi_keywords_extracted():
    text = "क्रिकेट मैच क्रिकेट मैच क्रिकेट मैच"
    top = extract_keywords(text, top_n=5)
    assert top[0] == "क्रिकेट मैच"
    assert "क्रिकेट" in top


def test_mixed_language_both_represented():
    en = "python coding python coding python"
    hi = "कोडिंग सीखो कोडिंग सीखो कोडिंग"
    top = extract_keywords(f"{en} {hi}", top_n=10)
    assert any(w.isascii() for w in top)
    assert any(not w.isascii() for w in top)


def test_cross_script_bigram_not_created():
    text = "hello नमस्ते hello नमस्ते hello नमस्ते"
    top = extract_keywords(text, top_n=10)
    assert all(" " not in w or len(set(c.isascii() for c in w if c.isalpha())) <= 1 for w in top)
    # Explicitly: no mixed-script bigram like "hello नमस्ते"
    assert "hello नमस्ते" not in top


def test_topics_combined_and_deduplicated():
    video_data = {
        "english_transcript": "machine learning machine learning machine",
        "hindi_transcript": "मशीन लर्निंग मशीन लर्निंग मशीन",
    }
    topics = extract_topics_for_video(video_data, top_n=5)
    assert len(topics) == len(set(topics))
    assert len(topics) <= 10


def test_topics_supports_alt_key_names():
    video_data = {
        "en_transcript": "sitar music sitar music sitar",
        "hi_transcript": "",
    }
    topics = extract_topics_for_video(video_data, top_n=5)
    assert topics  # non-empty means alt keys were read


def test_urls_ignored_in_extraction():
    text = "subscribe at https://bit.ly/xyz yoga yoga yoga yoga"
    top = extract_keywords(text, top_n=5)
    assert all("http" not in w for w in top)
    # "subscribe"/"at" are stopwords; yoga survives (alone or in bigram)
    assert top[0] in ("yoga", "yoga yoga")
    assert any(w.startswith("yoga") for w in top)
