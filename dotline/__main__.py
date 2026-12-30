"""CLI & desktop launcher entrypoint for Dotline (`python3 -m dotline`)."""

from __future__ import annotations

import argparse
import ntpath
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Callable, List, Mapping, Optional

from dotline.server import create_app


def _find_free_port(preferred: int = 5842) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_server(host: str, port: int, timeout: float = 4.0) -> None:
    """Poll until the local Flask socket starts accepting connections."""
    connect_host = "127.0.0.1" if host in ("", "0.0.0.0", "::") else host
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((connect_host, port), timeout=0.15):
                return
        except OSError:
            time.sleep(0.06)


def _windows_chromium_candidates(environ: Mapping[str, str]) -> List[str]:
    """Return Windows Chrome, Edge, and Brave executable candidate paths in order."""
    env_ci = {k.upper(): v for k, v in environ.items()}
    roots: List[str] = []
    for env_key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        val = (env_ci.get(env_key) or "").strip()
        if val and val not in roots:
            roots.append(val)

    rel_paths = (
        r"Google\Chrome\Application\chrome.exe",
        r"Microsoft\Edge\Application\msedge.exe",
        r"BraveSoftware\Brave-Browser\Application\brave.exe",
    )
    candidates: List[str] = []
    for rel in rel_paths:
        for root in roots:
            candidates.append(ntpath.join(root, rel))
    return candidates


def _find_app_browser(
    platform_name: Optional[str] = None,
    environ: Optional[Mapping[str, str]] = None,
    path_exists: Callable[[str], bool] = os.path.exists,
    which: Callable[[str], Optional[str]] = shutil.which,
) -> Optional[str]:
    """Locate a Chromium-based browser (Chrome, Edge, Brave) that supports `--app=` standalone windows."""
    plat = (platform_name or sys.platform).lower()
    env = environ if environ is not None else os.environ

    if plat.startswith("win"):
        for candidate in _windows_chromium_candidates(env):
            if path_exists(candidate):
                return candidate
        for exe_name in ("chrome", "msedge", "brave"):
            found = which(exe_name)
            if found:
                return found
        return None

    if plat == "darwin":
        mac_paths = (
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        )
        for candidate in mac_paths:
            if path_exists(candidate):
                return candidate
        return None

    for exe_name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
        found = which(exe_name)
        if found:
            return found
    return None


def _build_app_window_command(
    url: str,
    platform_name: Optional[str] = None,
    environ: Optional[Mapping[str, str]] = None,
    path_exists: Callable[[str], bool] = os.path.exists,
    which: Callable[[str], Optional[str]] = shutil.which,
) -> Optional[List[str]]:
    """Build Chromium `--app=` standalone window launch arguments, or None if unavailable."""
    browser = _find_app_browser(
        platform_name=platform_name,
        environ=environ,
        path_exists=path_exists,
        which=which,
    )
    if not browser:
        return None
    return [browser, f"--app={url}", "--window-size=1420,900"]


def _open_desktop_window(url: str, host: str = "127.0.0.1", port: int = 5842) -> None:
    """Open Dotline in a standalone frameless Edge/Chrome/Brave app window or default browser."""
    _wait_for_server(host, port)
    cmd = _build_app_window_command(url)
    if cmd:
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            pass
    webbrowser.open(url)


def _ensure_stdio_streams() -> None:
    """Prevent crashes when launched via `pythonw.exe` on Windows where stdout/stderr may be None."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def main() -> None:
    _ensure_stdio_streams()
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
        threading.Thread(target=_open_desktop_window, args=(url, args.host, port), daemon=True).start()

    app.run(host=args.host, port=port, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
