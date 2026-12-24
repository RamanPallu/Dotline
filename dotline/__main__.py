"""CLI & desktop launcher entrypoint for Dotline (`python3 -m dotline`)."""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from dotline.server import create_app


def _find_free_port(preferred: int = 5842) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _open_desktop_window(url: str) -> None:
    """Open Dotline in a clean frameless app window (Chrome app mode or default browser)."""
    time.sleep(0.55)
    chrome_paths = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ]
    for chrome in chrome_paths:
        if os.path.exists(chrome):
            subprocess.Popen([chrome, f"--app={url}", "--window-size=1420,900"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
    webbrowser.open(url)


def main() -> None:
    parser = argparse.ArgumentParser(description="Dotline — Jacquard Saree CAD Studio")
    parser.add_argument("--port", type=int, default=0, help="Port to bind local CAD server (default: auto)")
    parser.add_argument("--headless", action="store_true", help="Run server without opening GUI window")
    parser.add_argument("--host", default="127.0.0.1", help="Host address (default: 127.0.0.1)")
    args = parser.parse_args()

    # Check if native macOS Dotline.app exists and user didn't ask for headless/explicit port
    app_bundle = Path(__file__).resolve().parent.parent / "Dotline.app"
    if sys.platform == "darwin" and app_bundle.exists() and not args.headless and args.port == 0 and os.environ.get("DOTLINE_EMBEDDED") != "1":
        subprocess.Popen(["open", str(app_bundle)])
        return

    port = args.port if args.port > 0 else _find_free_port()
    app = create_app()
    url = f"http://{args.host}:{port}"

    if args.headless:
        print(f"DOTLINE_READY {url}", flush=True)
    else:
        print(f"Starting Dotline Studio at {url}", flush=True)
        threading.Thread(target=_open_desktop_window, args=(url,), daemon=True).start()

    app.run(host=args.host, port=port, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
