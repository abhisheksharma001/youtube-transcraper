"""Start Transcraper: python app.py"""

import argparse
import socket
import sys
import threading
import webbrowser

if sys.version_info < (3, 10):
    sys.exit("Transcraper needs Python 3.10 or newer, and this is Python %d.%d.\n"
             "Install a newer Python from python.org, delete the venv folder and do the Start steps again."
             % sys.version_info[:2])
try:
    import uvicorn
except ImportError:
    sys.exit("Transcraper isn't installed yet. Run this first, and check that it finishes without errors:\n"
             "  pip install -r requirements.txt")


def main():
    p = argparse.ArgumentParser(description="Turn YouTube videos into searchable, reusable content.")
    p.add_argument("--port", type=int, default=8501)
    p.add_argument("--no-browser", action="store_true", help="don't open a browser window")
    args = p.parse_args()
    url = f"http://localhost:{args.port}"
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", args.port)) == 0:
            sys.exit(f"Port {args.port} is already in use. If Transcraper is already running, open {url} in your browser.\n"
                     f"Otherwise start it on another port:  python app.py --port {args.port + 1}")
    print(f"\n  Transcraper is running at {url}\n  Press Ctrl+C to stop. Your library is kept.\n")
    if not args.no_browser:
        threading.Timer(1.2, webbrowser.open, [url]).start()
    # Local only: there is no login, so it must not be reachable from the network.
    uvicorn.run("transcraper.server:app", host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
