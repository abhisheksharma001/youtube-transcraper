"""Keyless transcript analysis: readable passages, topics, highlights and clip ideas.

These are pattern-based rules, not a language model. They are quick, free and work offline.
"""

import bisect
import re
import unicodedata
from collections import Counter

from .stopwords import STOPWORDS

NOISE = re.compile(r"\[[^\]]{1,40}\]|♪+|>>+|^\s*[-–]\s+")
SENTENCE_END = re.compile(r"[.!?।॥？！。]+[\"'”’)]*(?=\s|$)")
MAX_WORDS = 45

NUMBER = re.compile(
    r"(?:[$₹€£]\s?\d)|\d[\d,.]*\s?(?:%|percent|प्रतिशत|x\b|k\b|m\b|million|billion|lakh|crore|लाख|करोड़|हज़ार|हजार|"
    r"times|years?|months?|weeks?|days?|hours?|minutes?|people|users|customers|साल|महीने|दिन|घंटे|मिनट|लोग)|\b\d{2,}\b|"
    r"\b(?:million|billion|percent|lakh|crore)\b", re.I)
QUESTION_START = re.compile(
    r"^(?:(?:so|and|but|now|okay|ok)\s+)?(?:(?:why|how|what|when|where|who|which)\s+(?:do|does|did|is|are|was|were|can|"
    r"could|should|would|will|if|about|makes?|happens?)|(?:do|did|have|are|can) you|kya|kyun?|kaise)\b|"
    # \b never matches after a Hindi vowel sign, so these words need their own ending.
    r"^(?:क्या|क्यों|कैसे)(?![\u0900-\u097f])", re.I)
STRONG = re.compile(
    r"\b(?:never|always|nobody|no one|everyone|everybody|biggest|best|worst|only|most|secret|truth|mistakes?|problem|"
    r"important|remember|imagine|stop|change[ds]?|fail(?:ed|ure)?|success|simple|hard|easy|free|money|power|"
    r"the reason|the key|the point|that's why|here's|instead|not because|lesson|rule|fear|dream|life|"
    r"sabse|zaroori|galti|zindagi|kabhi|hamesha|sach|paisa|asli)\b|"
    r"सबसे|ज़रूरी|जरूरी|गलती|ग़लती|ज़िंदगी|जिंदगी|जीवन|कभी|हमेशा|सच|पैसा|सफलता|असली|याद रख", re.I)
YOU = re.compile(r"\b(?:you|your|aap|aapko|tum)\b|आप|तुम", re.I)
REQUEST = re.compile(
    r"\b(?:please (?:make|do|explain|cover|share|tell)|make (?:a|another|more) videos?|video (?:on|about) |part (?:2|two)|"
    r"can you (?:make|do|explain|cover)|how (?:do|can|to|should)|which (?:one|app|book)|waiting for|"
    r"video (?:banao|banaiye|banaye|bana do)|kaise|kese|kab|kyu|kyun|kyon|kahan|kaha se|kaun|kaunsa|bataiye|batao|bataye|batayen|kripya)\b|"
    r"वीडियो बना|बताइए|बताइये|बताएं|बताओ|कृपया|(?<![\u0900-\u097f])(?:कैसे|क्यों|कहाँ|कहां|कौन|कब)(?![\u0900-\u097f])", re.I)
# Blessings and greetings fill devotional channels. They are kind, but they say nothing about the video.
GREETINGS = set("""
radha radhe radhey radheshyam krishna krsna hare hari shri shree sri ji jai jay ram sita sitaram shyam shiv har mahadev hanuman
harivansh harivansha vallabh vallabha ballabh maa durga om namah namo guru gurudev guruji satguru sadguru sadgurudev satgurudev
gurudeva maharaj baba bhagwan bhagavan bagvan bhagvan prabhu mahaprabhu rani lal koti pranam pranaam parnam naman dandvat
charan charno charnon charanon crno mein param param pujya poojya pujay first nice good great super video love bless god amen
thanks thank you sir bhai bro wow beautiful
राधा राधे राधेश्याम कृष्ण हरे हरि श्री जी जय जै राम सीता सीताराम श्याम शिव हर महादेव हनुमान हरिवंश वल्लभ राधावल्लभ मां माँ
दुर्गा ॐ नमः नमो गुरु गुरुदेव गुरुजी सतगुरु सद्गुरु सद्गुरुदेव महाराज बाबा भगवान प्रभु रानी लाल कोटि प्रणाम नमन दंडवत साष्टांग
चरण चरणों चरणो परम पूज्य हित
""".split())
FILLER = re.compile(r"\b(?:um|uh|you know|like and subscribe|subscribe|link in the description|sponsor)\b|सब्सक्राइब", re.I)


def joined(segments: list) -> str:
    return " ".join(s["text"] for s in segments)


def is_request(comment: str) -> bool:
    """A viewer asking something or asking for something."""
    return "?" in comment or "？" in comment or bool(REQUEST.search(comment))


def says_something(comment: str) -> bool:
    """False for greetings, blessings and lone emoji."""
    from .stopwords import HI_STOPWORDS, HINGLISH_STOPWORDS
    return len({w for w in tokens(comment) if len(w) > 2} - GREETINGS - HI_STOPWORDS - HINGLISH_STOPWORDS) >= 3


def _offsets(segments):
    out, pos = [], 0
    for s in segments:
        out.append(pos)
        pos += len(s["text"]) + 1
    return out


def _time_at(segments, offsets, pos):
    """Time of a character, interpolated inside its caption. None if captions are untimed."""
    i = max(0, bisect.bisect_right(offsets, pos) - 1)
    s = segments[i]
    if s["start"] is None:
        return None
    end = s["start"] + s["duration"]
    if i + 1 < len(segments):  # automatic captions overlap the next line
        end = min(end, segments[i + 1]["start"])
    share = min(1, (pos - offsets[i]) / max(1, len(s["text"])))
    return round(s["start"] + max(0, end - s["start"]) * share, 2)


def locate(segments: list, text: str, term: str, context: int = 70) -> list:
    """Every occurrence of a phrase with its time and surrounding words."""
    offsets, hits = _offsets(segments), []
    for m in re.finditer(re.escape(term), text, re.I):
        a, b = max(0, m.start() - context), min(len(text), m.end() + context)
        if a:
            a = text.find(" ", a, m.start()) + 1 or m.start()
        if b < len(text):
            b = text.rfind(" ", m.end(), b)
            b = m.end() if b < 0 else b
        hits.append({"start": _time_at(segments, offsets, m.start()),
                     "before": text[a:m.start()], "match": m.group(), "after": text[m.end():b]})
    return hits


def passages(segments: list) -> list:
    """Regroup caption lines into sentences, or natural-length chunks when unpunctuated."""
    clean = []
    for s in segments:
        text = re.sub(r"\s+", " ", NOISE.sub(" ", s["text"])).strip()
        if text:
            clean.append({**s, "text": text})
    if not clean:
        return []
    text = joined(clean)
    offsets = _offsets(clean)
    ends = [m.end() for m in SENTENCE_END.finditer(text)]
    words = len(text.split())
    if not ends or words / len(ends) > 40:
        ends = _chunk_ends(clean, offsets)

    spans, a = [], 0
    for b in [*ends, len(text)]:
        while b > a:
            piece = text[a:b]
            tokens = list(re.finditer(r"\S+", piece))
            cut = b
            if len(tokens) > MAX_WORDS:
                comma = [t.end() for t in tokens[12:MAX_WORDS] if t.group()[-1] in ",;:"]
                cut = a + (comma[-1] if comma else tokens[29].end())
            if tokens:
                spans.append((a + tokens[0].start(), cut))
            a = cut
    out = []
    for a, b in spans:
        out.append({"start": _time_at(clean, offsets, a), "end": _time_at(clean, offsets, b),
                    "text": text[a:b].strip()})
    _paragraphs(out)
    return out


def _chunk_ends(segs, offsets):
    ends, count = [], 0
    for i, s in enumerate(segs):
        count += len(s["text"].split())
        gap = 0
        if i + 1 < len(segs) and s["start"] is not None:
            gap = segs[i + 1]["start"] - (s["start"] + s["duration"])
        if count >= 14 or (gap > 0.8 and count >= 6):
            ends.append(offsets[i] + len(s["text"]))
            count = 0
    return ends


def _paragraphs(items):
    count = 0
    for i, p in enumerate(items):
        gap = 0
        if i and p["start"] is not None and items[i - 1]["end"] is not None:
            gap = p["start"] - items[i - 1]["end"]
        p["para"] = i == 0 or count >= 60 or (gap > 2 and count >= 20)
        count = len(p["text"].split()) + (0 if p["para"] else count)


def tokens(text: str) -> list:
    """Words in any script. Combining marks stay attached, so Hindi words survive intact."""
    text = re.sub(r"https?://\S+|www\.\S+", " ", text.lower())
    text = re.sub(r"['’]", "", text)
    chars = (ch if unicodedata.category(ch)[0] in "LMN" else " " for ch in text)
    return [w for w in "".join(chars).split() if len(w) > 1 and not w.isdigit()]


def topics(text: str, top_n: int = 15) -> list:
    """Most repeated words and two-word phrases, as [{term, count}]."""
    words = tokens(text)
    single = Counter(w for w in words if w not in STOPWORDS and len(w) > 2)
    pairs = Counter(f"{a} {b}" for a, b in zip(words, words[1:])
                    if a != b and a in single and b in single)
    scored = {w: n for w, n in single.items()}
    for pair, n in pairs.items():
        if n < 2:
            continue
        scored[pair] = n * 1.8
        for w in pair.split():  # a word mostly used inside a phrase is that phrase
            if n >= single[w] * 0.6:
                scored.pop(w, None)
    ranked = sorted(scored, key=lambda t: (-scored[t], t))[:top_n]
    return [{"term": t, "count": pairs[t] if " " in t else single[t]} for t in ranked]


def analyse(segments: list) -> dict:
    """Passages tagged as quote, number or question, plus ranked clip suggestions."""
    items = passages(segments)
    top = {w for t in topics(joined(segments), 10) for w in t["term"].split()}
    for i, p in enumerate(items):
        text, n = p["text"], len(p["text"].split())
        p["i"], p["tag"] = i, None
        p["_q"] = "?" in text or "？" in text or bool(QUESTION_START.search(text))
        p["_n"] = bool(NUMBER.search(text))
        score = 1.6 * min(3, len(STRONG.findall(text))) + 0.5 * bool(YOU.search(text))
        score += 0.4 * min(3, len(top & set(tokens(text)))) + 0.5 * p["_n"] + 0.4 * p["_q"]
        if FILLER.search(text):
            score -= 3
        if n < 6 or n > 38:
            score -= 1.5
        p["_s"] = score

    limit = min(15, max(3, round(len(items) * 0.1)))
    for p in sorted(items, key=lambda p: -p["_s"])[:limit]:
        if p["_s"] >= 2:
            p["tag"] = "quote"
    for p in items:
        p["tag"] = p["tag"] or ("number" if p["_n"] else "question" if p["_q"] else None)

    clips = _clips(items)
    for p in items:
        del p["_q"], p["_n"], p["_s"]
    return {"passages": items, "clips": clips}


def _clips(items, shortest=20, longest=60, count=5):
    """Strongest non-overlapping 20-60 second stretches, starting on a strong line."""
    if not items or items[0]["start"] is None:
        return []
    found = []
    for a, first in enumerate(items):
        total = 0
        for b in range(a, len(items)):
            total += max(-1, items[b]["_s"])
            length = items[b]["end"] - first["start"]
            if length > longest:
                break
            if length >= shortest:
                found.append((total / (b - a + 1) + 0.6 * first["_s"], a, b))
    found.sort(key=lambda f: (-f[0], f[1]))
    picked = []
    for score, a, b in found:
        if score > 0.8 and all(b < x or a > y for x, y in picked):
            picked.append((a, b))
        if len(picked) == count:
            break
    return [{"start": items[a]["start"], "end": items[b]["end"], "from": a, "to": b,
             "hook": items[a]["text"], "text": " ".join(p["text"] for p in items[a:b + 1])}
            for a, b in picked]
