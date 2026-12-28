"""Start Transcraper: python app.py"""

import argparse
import threading
import webbrowser

import uvicorn


def main():
    p = argparse.ArgumentParser(description="Turn YouTube videos into searchable, reusable content.")
    p.add_argument("--port", type=int, default=8501)
    p.add_argument("--no-browser", action="store_true", help="don't open a browser window")
    args = p.parse_args()
    url = f"http://localhost:{args.port}"
    print(f"\n  Transcraper is running at {url}\n  Press Ctrl+C to stop. Your library is kept.\n")
    if not args.no_browser:
        threading.Timer(1.2, webbrowser.open, [url]).start()
    # Local only: there is no login, so it must not be reachable from the network.
    uvicorn.run("transcraper.server:app", host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
