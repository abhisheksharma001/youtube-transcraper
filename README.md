# Transcraper

Turn YouTube videos into material you can use. Paste a video, playlist or channel link and get searchable transcripts with the best lines already highlighted, clip suggestions, and prompts that turn them into scripts and posts.

![A transcript with quotable lines, numbers and questions highlighted](docs/screenshot.png)

It runs on your own computer. Transcripts, highlights and prompts need no API key.

## Start

You need Python 3.10 or newer. Check with `python3 --version`. If it shows 3.9 or older (the one that comes with a Mac's developer tools), install a newer one from [python.org](https://www.python.org/downloads/) and open a new Terminal window.

```bash
python3 -m venv venv          # Windows: python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Your browser opens at http://localhost:8501.

## What you can do

- **Collect** videos, Shorts, live streams, playlists or whole channels. Paste several links at once. Large channels download in the background; you can pause, close the app and continue later.
- **Read** English, Hindi or any other captioned language next to the player. Click a sentence to play it.
- **Find** quotable lines, numbers, questions, repeated topics and 20–60 second clips. These come from word patterns, not AI.
- **Research** a question across all your videos. See which videos beat a channel's usual views, which topics and questions keep coming up, and how strong videos open. Then collect evidence, add notes and get a brief where every citation links to the moment it came from.
- **Hear the audience.** Collect top comments and see what viewers ask for and agree with. Names aren't kept.
- **Watch channels** for new uploads. They're checked every 6 hours while the app is open, transcribed, and marked when they take off.
- **Compare your channel** with others to find topics that work for them and that you haven't covered.
- **Search** for a phrase across every transcript and jump to the moment it was said.
- **Create** short video scripts, hooks, LinkedIn posts, X threads, carousels, articles, newsletters, summaries and YouTube titles, in English, Hindi or Hinglish. Copy the ready-made prompt into any AI chat for free, or add an Anthropic API key in Settings to write drafts inside the app.
- **Export** text, Markdown, SRT, VTT, JSON or CSV, for one video or everything you have filtered.

![A research project with matching passages and collected evidence](docs/research.png)

### Search by meaning (optional)

Research normally matches words. To also find the same idea in different words, and across Hindi and English:

```bash
pip install -r requirements-meaning.txt
```

Restart the app and turn it on in Settings. It downloads a 240 MB model once, then runs on your computer.

If pip stops with an error about `onnxruntime`, your Python is newer than that library supports yet (Python 3.15 at the time of writing). Nothing was changed, and the rest of the app works as before.

## Command line

```bash
python run_extraction.py https://www.youtube.com/@BhajanSaar --csv output/bhajansaar.csv
```

It uses the same library as the app. Press Ctrl+C to stop and run it again to continue. Don't run it while the app is also downloading.

## Coming from the older version

- Start with `python app.py` instead of `streamlit run app.py`.
- Bring old results in with **Import an old JSON export** on the library page. They have no timings, so subtitles and clips need a fresh download.
- JSON and CSV exports keep their column names and add `channel` and `other_transcripts`.

## If something goes wrong

| Problem | What to do |
|---|---|
| "YouTube asked us to stop for now" | Wait an hour or switch networks, then press Resume. For big channels, set 5 or more seconds between videos in Settings. |
| It is always blocked | YouTube blocks most cloud servers. Run it on your own computer, or set a proxy in Settings. |
| Old videos look like the best performers | Older libraries have no publish dates. Paste the channel link again to add them. |
| No captions | The creator turned them off, or YouTube hasn't made any yet. |
| Errors on every video | Update the YouTube libraries: `pip install -U yt-dlp youtube-transcript-api` |

## Your data

Everything is in `data/library.db`, including your API key if you add one, so don't share that file. The app only accepts connections from your own computer. Other people's videos are their work: use them for ideas, credit the speaker and check the rights before reposting clips.

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The interface is plain HTML, CSS and JavaScript in `transcraper/static`, with no build step. The bundled Anek typeface is licensed under the SIL Open Font License.
