"""Run from a terminal with Python 3.11 or 3.12."""

import argparse
import os
import sys
import threading
import time
import urllib.request
import webbrowser


def open_tab(url, tab):
    for _ in range(80):
        try:
            with urllib.request.urlopen(url + "/info", timeout=0.5) as r:
                if r.status == 200:
                    webbrowser.open(url + "/#" + tab)
                    return
        except OSError:
            time.sleep(0.3)


def main():
    if sys.version_info < (3, 11):
        raise SystemExit("Please use Python 3.11 or 3.12.")
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "tab", choices=["agents"], default="agents", nargs="?"
    )
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    import uvicorn

    url = f"http://127.0.0.1:{args.port}"
    print("Opening the lab at " + url + "/#" + args.tab, flush=True)
    if not args.no_browser:
        threading.Thread(target=open_tab, args=(url, args.tab), daemon=True).start()
    uvicorn.run(
        "app:create_app",
        factory=True,
        host=os.getenv("LAB_BIND", "127.0.0.1"),
        port=args.port,
        access_log=False,
    )


if __name__ == "__main__":
    main()
