"""Command-line extraction into the same library the app uses.

    python run_extraction.py https://www.youtube.com/@BhajanSaar
    python run_extraction.py LINK --limit 50 --csv out.csv

Stop with Ctrl+C at any time and run it again to continue.
"""

import argparse
import sys
import time
from pathlib import Path

from transcraper import db, exports, youtube
from transcraper.worker import worker


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("link", help="video, playlist or channel link, or an @handle")
    p.add_argument("--limit", type=int, default=0, help="only the first N videos (default: all)")
    p.add_argument("--tab", choices=youtube.TABS, default="videos", help="channel tab to read")
    p.add_argument("--json", type=Path, help="also write results to this JSON file")
    p.add_argument("--csv", type=Path, help="also write results to this CSV file")
    args = p.parse_args()

    db.init()
    print("Reading the video list…")
    try:
        kind, target = youtube.parse_link(args.link, args.tab)
        listing = youtube.list_videos(kind, target, args.limit, db.get_settings()["proxy_url"])
    except youtube.LinkError as e:
        sys.exit(str(e))
    videos = listing["videos"]
    if not videos:
        sys.exit("No videos found at that link.")
    db.add_source(target, listing["title"], kind, videos)
    ids = [v["id"] for v in videos]
    print(f"{listing['title']}: {len(ids)} videos. Press Ctrl+C to pause.")

    worker.start()
    worker.resume()
    reported = set()
    try:
        while True:
            for vid in ids:
                if vid in reported:
                    continue
                v = db.get_video(vid)
                if v and v["status"] != "pending":
                    reported.add(vid)
                    note = ", ".join(t["lang"] for t in v["tracks"]) or v["error"]
                    print(f"[{len(reported)}/{len(ids)}] {v['title'][:60]}: {note}")
            if len(reported) == len(ids) or not worker.enabled:
                break
            time.sleep(1)
    except KeyboardInterrupt:
        worker.pause()
        print("\nPaused. Run the same command to continue.")
    if worker.message:
        print(worker.message)

    found = [db.get_video(i) for i in ids if i in reported]
    for path, build in ((args.json, exports.bulk_json), (args.csv, exports.bulk_csv)):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(build(found))
            print(f"Wrote {path}")


if __name__ == "__main__":
    main()
