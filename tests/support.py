"""A throw-away copy of the tool with its own apps/, HOME and stand-ins."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
SIZES = {"iphone": [30, 60], "ipad": [40, 50]}

def png(width=10, height=20):
    return (b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + width.to_bytes(4, "big")
            + height.to_bytes(4, "big"))


def real_browser():
    """A browser for tests that look at real pixels. The Chrome app shows a
    Dock icon for every image, so it is used only when asked for."""
    if os.environ.get("CHROME_BIN"):
        return os.environ["CHROME_BIN"]
    home = Path.home()
    found = [shutil.which("chrome-headless-shell")] + sorted(
        str(p) for pattern in (
            "Library/Caches/ms-playwright/chromium_headless_shell-*/*/"
            "chrome-headless-shell",
            ".cache/puppeteer/chrome-headless-shell/*/*/chrome-headless-shell")
        for p in home.glob(pattern))[::-1]
    for path in found:
        if path:
            return path
    return "app" if os.environ.get("TEST_WITH_CHROME_APP") == "1" else None


class ToolTest(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="appstore-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "tool"
        self.home = Path(temp.name).resolve() / "home"
        self.bin = Path(temp.name).resolve() / "bin"
        for folder in (self.root, self.home, self.bin):
            folder.mkdir()
        for name in ("render.py", "store.py", "Makefile"):
            if (REPO / name).exists():
                shutil.copy(REPO / name, self.root)
        # Tests with a lasting difference would wait for a minute each.
        store, waits = self.root / "store.py", "RECHECK_WAITS = (5, 10, 15, 30)"
        self.assertIn(waits, store.read_text())
        store.write_text(store.read_text().replace(waits, "RECHECK_WAITS = (0, 0)"))
        for name in ("templates", "scripts"):
            shutil.copytree(REPO / name, self.root / name)
        self.env = {**os.environ, "HOME": str(self.home),
                    "PATH": f"{self.bin}:{os.environ['PATH']}",
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "CHROME_BIN": str(self.stand_in("chrome"))}
        for name in ("APP", "DEVICE", "LOCALE", "ONLY"):
            self.env.pop(name, None)

    def use_real_browser(self):
        browser = real_browser()
        if browser is None:
            self.skipTest("needs chrome-headless-shell: set CHROME_BIN to it, "
                          "or TEST_WITH_CHROME_APP=1 to use the Chrome app")
        self.env["HOME"] = os.environ["HOME"]
        del self.env["CHROME_BIN"]
        if browser != "app":
            self.env["CHROME_BIN"] = browser

    def stand_in(self, name):
        """Puts tests/fake_<name>.py on PATH as <name>."""
        path = self.bin / name
        script = REPO / "tests" / f"fake_{name}.py"
        path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        path.chmod(0o755)
        return path

    def make(self, target, **variables):
        """Runs a make target the way a user types it."""
        return subprocess.run(
            ["make", target, f"PYTHON={sys.executable}"]
            + [f"{k}={v}" for k, v in variables.items()],
            cwd=self.root, env=self.env, text=True, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)

    # ---- an app with two panels and three languages ----

    def add_app(self, name="Demo", languages=("en-US", "ja", "ar-SA"),
                panels=("one", "two"), **config):
        app = self.root / "apps" / name
        self.config = {
            "app": {"name": name}, "template": "t.html",
            "languages": list(languages),
            "devices": {d: {"size": s} for d, s in SIZES.items()},
            "style": {"theme": "light"},
            "screenshots": [{"id": p, "iphone": f"{p}.png", "ipad": f"{p}.png"}
                            for p in panels], **config}
        self.captions = {
            language: {p: {"headline": f"{p} [[{language}]]",
                           "subheadline": None} for p in panels}
            for language in languages}
        for device in SIZES:
            (app / "screenshots" / device).mkdir(parents=True)
            for p in panels:
                (app / "screenshots" / device / f"{p}.png").write_bytes(png())
        (app / "captions").mkdir()
        (app / "t.html").write_text(
            "{{LANG}}|{{DIR}}|{{DEVICE}}|{{HEADLINE_HTML}}|"
            "{{SUBHEADLINE_HTML}}|{{BADGE}}|{{PANEL_INDEX}}/{{PANEL_COUNT}}")
        self.app = app
        self.save()
        return app

    def save(self):
        (self.app / "config.yaml").write_text(
            yaml.safe_dump(self.config, allow_unicode=True))
        for language, entries in self.captions.items():
            (self.app / "captions" / f"{language}.yaml").write_text(
                yaml.safe_dump(entries, allow_unicode=True))

    def files(self, folder):
        folder = self.root / folder
        return sorted(str(p.relative_to(folder)) for p in folder.rglob("*")
                      if p.is_file())

    def assertStops(self, result, *texts):
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("Traceback", result.stdout)
        for text in texts:
            self.assertIn(text, result.stdout)

    def assertWorks(self, result):
        self.assertEqual(result.returncode, 0, result.stdout)


def page(path):
    """The page that the stand-in Chrome was given for this image."""
    return Path(path).read_bytes()[24:].decode()


class StoreTest(ToolTest):
    """An app with upload settings, a key and a stand-in for fastlane."""
    KEY = "SECRET-KEY-CONTENT"

    def setUp(self):
        super().setUp()
        self.stand_in("bundle")
        (self.root / "vendor/bundle").mkdir(parents=True)
        self.key = self.home / ".appstoreconnect/api_key.json"
        self.key.parent.mkdir()
        self.key.write_text(json.dumps(
            {"key_id": "K", "issuer_id": "I", "key": self.KEY}))
        self.add_app(upload={"app_id": "com.example.demo",
                             "metadata_path": "~/texts"})
        self.store = {
            "live": self.version("1.0", "live-id", "READY_FOR_DISTRIBUTION"),
            "editable": self.version("1.1", "edit-id", "PREPARE_FOR_SUBMISSION")}
        # Added in App Store Connect, still without images.
        self.store["editable"]["languages"].update({"ja": {}, "ar-SA": {}})
        self.save_store()

    def use_real_fastlane(self, **variables):
        """Real gems and the real Ruby script. Only the App Store Connect
        objects are replaced, by fake_app_store.rb."""
        gems = REPO / "vendor/bundle"
        if not gems.is_dir():
            self.skipTest("needs fastlane: make install-fastlane")
        # A version manager's shim would look for its files in the test's HOME.
        folder = subprocess.run(
            ["ruby", "-e", "print RbConfig::CONFIG['bindir']"], cwd=REPO,
            stdout=subprocess.PIPE, text=True, check=True).stdout
        (self.root / "vendor/bundle").rmdir()
        (self.root / "vendor/bundle").symlink_to(gems)
        for name in ("Gemfile", "Gemfile.lock"):
            shutil.copy(REPO / name, self.root)
        exports = "".join(f"export {k}='{v}'\n" for k, v in variables.items())
        (self.bin / "bundle").write_text(
            f'#!/bin/sh\n{exports}shift 2\nPATH="{folder}:$PATH" '
            f'exec "{folder}/bundle" exec ruby '
            f'-r "{REPO}/tests/fake_app_store.rb" "$@"\n')
        # deliver opens its preview in the browser with this.
        (self.bin / "open").write_text(f'#!/bin/sh\ncp "$1" "{self.home}/preview"\n')
        (self.bin / "open").chmod(0o755)
        self.key.write_text(json.dumps({
            "key_id": "K", "issuer_id": "I", "key": subprocess.run(
                ["openssl", "ecparam", "-genkey", "-noout", "-name", "prime256v1"],
                stdout=subprocess.PIPE, text=True, check=True).stdout}))

    def store_after(self):
        """The fake store's content and its log of changes."""
        return json.loads((self.home / "after.json").read_text())

    @staticmethod
    def version(number, version_id, state, languages=("en-US", "de-DE")):
        return {"id": version_id, "version": number, "state": state,
                "languages": {language: {"APP_IPHONE_65": 2, "APP_IPAD_97": 1}
                              for language in languages}}

    def save_store(self, **changes):
        self.store.update(changes)
        if (self.home / "sent.json").exists():
            (self.home / "sent.json").unlink()
        (self.home / "store.json").write_text(json.dumps(self.store))

    def calls(self, action=None):
        path = self.home / "calls.json"
        lines = path.read_text().splitlines() if path.exists() else []
        calls = [json.loads(line) for line in lines]
        return [c for c in calls if action in (None, c["request"]["action"])]

    def assertStops(self, result, *texts):
        super().assertStops(result, *texts)
        self.assertNotIn(self.KEY, result.stdout)

    def start(self, *args):
        """Runs store.py as a terminal would: its own process group."""
        return subprocess.Popen(
            [sys.executable, "store.py", *args], cwd=self.root, env=self.env,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, start_new_session=True)

    def wait_for(self, path):
        deadline = time.time() + 20
        while not path.exists() or not path.read_text():
            self.assertLess(time.time(), deadline, f"{path} did not appear")
            time.sleep(0.05)
        return path.read_text()
