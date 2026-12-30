"""Unit tests for cross-platform standalone app-window launching (Windows Edge/Chrome, macOS, Linux)."""

from __future__ import annotations

import pathlib
import unittest
from unittest.mock import patch

from dotline import __main__ as launcher


class TestWindowsStandaloneAppLauncher(unittest.TestCase):
    def test_windows_finds_edge_in_program_files_when_chrome_missing(self) -> None:
        env = {
            "PROGRAMFILES": r"C:\Program Files",
            "PROGRAMFILES(X86)": r"C:\Program Files (x86)",
            "LOCALAPPDATA": r"C:\Users\Ramana\AppData\Local",
        }
        expected_edge = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
        cmd = launcher._build_app_window_command(
            "http://127.0.0.1:5842",
            platform_name="win32",
            environ=env,
            path_exists=lambda p: p == expected_edge,
            which=lambda _: None,
        )
        self.assertEqual(cmd, [expected_edge, "--app=http://127.0.0.1:5842", "--window-size=1420,900"])

    def test_windows_finds_per_user_chrome_in_localappdata(self) -> None:
        env = {
            "PROGRAMFILES": r"C:\Program Files",
            "PROGRAMFILES(X86)": r"C:\Program Files (x86)",
            "LOCALAPPDATA": r"C:\Users\Ramana\AppData\Local",
        }
        expected_chrome = r"C:\Users\Ramana\AppData\Local\Google\Chrome\Application\chrome.exe"
        expected_edge = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
        cmd = launcher._build_app_window_command(
            "http://127.0.0.1:5842",
            platform_name="win32",
            environ=env,
            path_exists=lambda p: p in (expected_chrome, expected_edge),
            which=lambda _: None,
        )
        self.assertEqual(cmd, [expected_chrome, "--app=http://127.0.0.1:5842", "--window-size=1420,900"])

    def test_windows_falls_back_to_path_which_for_msedge_or_chrome(self) -> None:
        cmd = launcher._build_app_window_command(
            "http://127.0.0.1:5842",
            platform_name="win32",
            environ={},
            path_exists=lambda _: False,
            which=lambda exe: r"D:\CustomBrowser\msedge.exe" if exe == "msedge" else None,
        )
        self.assertEqual(
            cmd,
            [r"D:\CustomBrowser\msedge.exe", "--app=http://127.0.0.1:5842", "--window-size=1420,900"],
        )

    def test_open_desktop_window_uses_subprocess_or_webbrowser_fallback(self) -> None:
        url = "http://127.0.0.1:5842"
        with (
            patch.object(launcher, "_wait_for_server") as wait_mock,
            patch.object(launcher, "_build_app_window_command", return_value=["msedge.exe", f"--app={url}", "--window-size=1420,900"]),
            patch.object(launcher.subprocess, "Popen") as popen_mock,
            patch.object(launcher.webbrowser, "open") as web_mock,
        ):
            launcher._open_desktop_window(url, "127.0.0.1", 5842)
            wait_mock.assert_called_once_with("127.0.0.1", 5842)
            popen_mock.assert_called_once()
            web_mock.assert_not_called()

        with (
            patch.object(launcher, "_wait_for_server"),
            patch.object(launcher, "_build_app_window_command", return_value=None),
            patch.object(launcher.subprocess, "Popen") as popen_mock,
            patch.object(launcher.webbrowser, "open") as web_mock,
        ):
            launcher._open_desktop_window(url, "127.0.0.1", 5842)
            popen_mock.assert_not_called()
            web_mock.assert_called_once_with(url)

    def test_windows_batch_launcher_exists_and_handles_venv(self) -> None:
        bat = pathlib.Path(__file__).resolve().parent.parent / "desktop" / "Dotline.bat"
        self.assertTrue(bat.exists())
        text = bat.read_text(encoding="utf-8")
        self.assertIn(".venv\\Scripts\\pythonw.exe", text)
        self.assertIn("run_dotline.py", text)


if __name__ == "__main__":
    unittest.main()
