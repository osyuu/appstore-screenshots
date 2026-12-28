#!/usr/bin/env python3
"""
A throw-away copy of this checkout with the sample app, for driving the real
make commands. Needs only the standard library.

  sandbox.py start                       prints the sandbox folder
  sandbox.py doctor DIR                  read-only: is it worth driving?
  sandbox.py run DIR NAME -- COMMAND...  runs it, keeps DIR/evidence/NAME.txt
  sandbox.py store DIR KEY=JSON ...      changes the store in memory
  sandbox.py stop DIR                    removes all but DIR/evidence

HOME is replaced, so no real key or store text is read. `bundle` is replaced
by the real fastlane against an App Store Connect in memory
(tests/fake_app_store.rb), which refuses to open network connections.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
FIELDS = ("subtitle", "description", "keywords", "promotional_text", "release_notes")
MARK = ".verify-sandbox"


def output(*command):
    return subprocess.run(command, cwd=REPO, check=True, text=True,
                          stdout=subprocess.PIPE).stdout.strip()


def browser():
    found = [os.environ.get("CHROME_BIN"), shutil.which("chrome-headless-shell")]
    for pattern in (
            "Library/Caches/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell",
            ".cache/puppeteer/chrome-headless-shell/*/*/chrome-headless-shell"):
        found += sorted(map(str, Path.home().glob(pattern)), reverse=True)
    for path in filter(None, found):
        return path
    # The Chrome app shows a Dock icon for every image, so never fall back to it.
    sys.exit("No chrome-headless-shell found. Set CHROME_BIN to one.")


def version(number, state):
    sets = {"APP_IPHONE_65": 2, "APP_IPAD_PRO_3GEN_129": 2}
    return {"id": f"id-{number}", "version": number, "state": state,
            "languages": {"en-US": dict(sets), "de-DE": dict(sets)}}


def start():
    root = Path(tempfile.mkdtemp(prefix="verify-appstore-")).resolve()
    tool, home, programs = root / "tool", root / "home", root / "bin"
    for folder in (tool, programs, root / "evidence", home / ".appstoreconnect"):
        folder.mkdir(parents=True)
    # Tracked and new files, but nothing that git ignores: no real app gets in.
    for name in output("git", "ls-files", "-co", "--exclude-standard").splitlines():
        if (REPO / name).is_file():
            (tool / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / name, tool / name)

    config = tool / "apps/MyApp/config.yaml"
    text = config.read_text()
    for old, new in (("com.example.MyApp", "com.example.demo"), ("~/path/to/store", "~/texts")):
        if old not in text:
            sys.exit(f"{config} no longer contains {old}; adapt this script")
        text = text.replace(old, new)
    config.write_text(text)
    for language in ("en-US", "ja", "ar-SA"):
        (home / "texts" / language).mkdir(parents=True)
        for field in FIELDS:
            (home / "texts" / language / f"{field}.txt").write_text(f"{language} new {field}\n")
    editable = version("1.1", "PREPARE_FOR_SUBMISSION")
    # Added in App Store Connect, still without images.
    editable["languages"].update({"ja": {}, "ar-SA": {}})
    (home / "store.json").write_text(json.dumps({
        "live": version("1.0", "READY_FOR_DISTRIBUTION"), "editable": editable}, indent=2))

    gems = REPO / "vendor/bundle"
    if gems.is_dir():
        (tool / "vendor").mkdir()
        (tool / "vendor/bundle").symlink_to(gems)
        ruby = output("ruby", "-e", "print RbConfig::CONFIG['bindir']")
        key = output("openssl", "ecparam", "-genkey", "-noout", "-name", "prime256v1")
        (home / ".appstoreconnect/api_key.json").write_text(json.dumps(
            {"key_id": "K", "issuer_id": "I", "key": key + "\n"}))
        (programs / "bundle").write_text(
            f'#!/bin/sh\nshift 2\nPATH="{ruby}:$PATH" exec "{ruby}/bundle" exec ruby '
            f'-r "{tool}/tests/fake_app_store.rb" "$@"\n')
        # deliver opens its preview with this; keep it instead.
        (programs / "open").write_text(f'#!/bin/sh\ncp "$1" "{root}/evidence/preview.html"\n')
        for name in ("bundle", "open"):
            (programs / name).chmod(0o755)
    (root / MARK).write_text(json.dumps({
        "revision": output("git", "rev-parse", "--short", "HEAD"),
        "uncommitted": output("git", "status", "--short"), "browser": browser(),
        "uv": {"UV_CACHE_DIR": output("uv", "cache", "dir"),
               "UV_PYTHON_INSTALL_DIR": output("uv", "python", "dir")}}))
    print(root)


def opened(path):
    root = Path(path).resolve()
    if not (root / MARK).is_file():
        sys.exit(f"{root} was not made by `sandbox.py start`")
    return root, json.loads((root / MARK).read_text())


def environment(root, info):
    env = {k: v for k, v in os.environ.items()
           if k not in ("APP", "DEVICE", "LOCALE", "ONLY") and not k.startswith("DELIVER_")}
    return {**env, **info["uv"], "HOME": str(root / "home"), "PYTHON": "uv run",
            "PATH": f"{root / 'bin'}:{env['PATH']}", "CHROME_BIN": info["browser"]}


def doctor(path):
    root, info = opened(path)
    apps = sorted(p.name for p in (root / "tool/apps").iterdir() if p.is_dir())
    checks = {
        f"revision {info['revision']} is the checkout's": info["revision"] == output("git", "rev-parse", "--short", "HEAD"),
        f"uncommitted changes are the same ({len(info['uncommitted'].splitlines())} files)": info["uncommitted"] == output("git", "status", "--short"),
        "only the sample app is inside": apps == ["MyApp"],
        f"browser: {info['browser']}": os.access(info["browser"], os.X_OK),
        "fastlane is installed (backup and upload need it: make install-fastlane)": (root / "tool/vendor/bundle").is_dir(),
        "the store is in memory": (root / "bin/bundle").is_file(),
    }
    for text, good in checks.items():
        print("ok  " if good else "FAIL", text)
    return 0 if all(checks.values()) else 1


def run(path, name, command):
    root, info = opened(path)
    # make's own command line wins over the Makefile's `PYTHON ?=` through the
    # environment, so commands can be typed as in the README.
    result = subprocess.run(command, cwd=root / "tool", env=environment(root, info), text=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    text = f"$ {' '.join(command)}\n{result.stdout}\n[exit {result.returncode}]\n"
    (root / "evidence" / f"{name}.txt").write_text(text)
    after = root / "home/after.json"
    if after.exists():
        after.replace(root / "evidence" / f"{name}.store.json")
    print(text, end="")
    return result.returncode


def store(path, changes):
    root, _ = opened(path)
    file = root / "home/store.json"
    data = json.loads(file.read_text())
    for change in changes:
        key, _, value = change.partition("=")
        data[key] = json.loads(value)
    file.write_text(json.dumps(data, indent=2))


def stop(path):
    root, _ = opened(path)
    for name in ("tool", "home", "bin"):
        shutil.rmtree(root / name, ignore_errors=True)
    print(f"Evidence kept in {root / 'evidence'}")


if __name__ == "__main__":
    action, args = (sys.argv[1:2] or [""])[0], sys.argv[2:]
    if action == "start" and not args:
        start()
    elif action == "doctor" and len(args) == 1:
        sys.exit(doctor(args[0]))
    elif action == "run" and len(args) > 3 and args[2] == "--":
        sys.exit(run(args[0], args[1], args[3:]))
    elif action == "store" and len(args) > 1:
        store(args[0], args[1:])
    elif action == "stop" and len(args) == 1:
        stop(args[0])
    else:
        sys.exit(__doc__)
