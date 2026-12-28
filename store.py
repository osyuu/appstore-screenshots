#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml"]
# ///
"""
Back up and upload the App Store text and images of one app.

Usage:
  uv run store.py backup --app MyApp
  uv run store.py upload --app MyApp [--only screenshots|text]

Nothing here submits an app for review. scripts/app_store_connect.rb does the
talking to App Store Connect, through fastlane. This file decides what may be
sent and when to stop.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Dict, FrozenSet, Iterator, List, Optional, Sequence, Tuple

import render
from render import ProblemsFound

STAGING_DIR = render.BASE_DIR / "staging"
GEMS_DIR = render.BASE_DIR / "vendor" / "bundle"
RUBY_SCRIPT = render.BASE_DIR / "scripts" / "app_store_connect.rb"

# Every other text in the store (name, URLs, category, review contact) is
# managed by hand. A field is sent only if it is listed here.
TEXT_LIMITS = {
    "subtitle": 30,
    "description": 4000,
    "keywords": 100,
    "promotional_text": 170,
    "release_notes": 4000,
}
MAX_IMAGES = 10  # per device and language, set by Apple
# A version in any other state that cannot be edited is still on its way to a
# release, so "create a new version" would be the wrong advice.
FINISHED_STATES = {"READY_FOR_DISTRIBUTION", "REPLACED_WITH_NEW_VERSION"}
# Apple has the file: it is ready, or still being processed.
ARRIVED_STATES = {"COMPLETE", "UPLOAD_COMPLETE"}
STOP_TIMEOUT = 15  # seconds for fastlane to end after Ctrl-C
# App Store Connect can show a change late. Without waiting, a good upload
# would be reported as unfinished.
RECHECK_WAITS = (5, 10, 15, 30)  # seconds

# fastlane reads almost every option from the environment too, submitting for
# review included. Only these variables reach it.
ENV_NAMES = {
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "TERM", "COLORTERM",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "GEM_HOME", "GEM_PATH",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "no_proxy",
}
ENV_PREFIXES = ("RBENV_", "ASDF_", "MISE_", "rvm_")


@dataclass(frozen=True)
class UploadSettings:
    app_id: str
    metadata_path: Optional[Path]
    skip_text: Dict[str, FrozenSet[str]]


def key_path() -> Path:
    return Path.home() / ".appstoreconnect" / "api_key.json"


# ---------- checks that need no network ----------

def find_app(app: str) -> Path:
    # Compared with the listing, because macOS also opens "myapp" for "MyApp",
    # which would give one app two locks.
    names = [p.name for p in render.APPS_DIR.iterdir()
             if (p / "config.yaml").is_file()]
    if app not in names:
        raise ProblemsFound([f"No app {app!r} in apps/. There is: "
                             f"{', '.join(sorted(names)) or 'none'}"])
    return render.APPS_DIR / app


def read_settings(app_dir: Path, cfg: dict, languages: Sequence[str],
                  problems: List[str]) -> UploadSettings:
    value = cfg.get("upload")
    if not isinstance(value, dict):
        problems.append("config.yaml: `upload` with `app_id` is missing")
        value = {}
    for key in value:
        if key not in ("app_id", "metadata_path", "skip_text"):
            problems.append(f"config.yaml: upload: unknown setting `{key}`")
    app_id = value.get("app_id", "")
    if value and not re.fullmatch(r"[A-Za-z0-9.-]+", str(app_id)):
        problems.append("config.yaml: upload: `app_id` must be the bundle "
                        "identifier, such as com.example.MyApp")
    path = value.get("metadata_path")
    if path is not None and not isinstance(path, str):
        problems.append("config.yaml: upload: `metadata_path` must be a path")
        path = None

    skip_text = {}
    skipped = value.get("skip_text") or {}
    if not isinstance(skipped, dict):
        problems.append("config.yaml: upload: `skip_text` must map a language "
                        "to a list of fields")
        skipped = {}
    for language, fields in skipped.items():
        if languages and language not in languages:
            problems.append(f"config.yaml: upload: skip_text: {language} is "
                            "not in `languages`")
        if not isinstance(fields, list):
            fields = [fields]
        for field in fields:
            if field not in TEXT_LIMITS:
                problems.append(f"config.yaml: upload: skip_text: {language}: "
                                f"unknown field `{field}`; there are "
                                f"{', '.join(TEXT_LIMITS)}")
        skip_text[language] = frozenset(map(str, fields))
    return UploadSettings(
        str(app_id), app_dir / Path(path).expanduser() if path else None,
        skip_text)


def read_store_text(settings: UploadSettings, languages: Sequence[str],
                    problems: List[str]) -> Dict[Tuple[str, str], str]:
    """(language, field) -> text, for every field that will be sent."""
    folder = settings.metadata_path
    if folder is None:
        problems.append("config.yaml: upload: `metadata_path` is missing")
        return {}
    if not folder.is_dir():
        problems.append(f"No store text folder at {folder}")
        return {}
    texts = {}
    for language in languages:
        for field, limit in TEXT_LIMITS.items():
            if field in settings.skip_text.get(language, ()):
                continue
            path = folder / language / f"{field}.txt"
            where = f"{language}: {field}: {path}"
            try:
                text = path.read_text(encoding="utf-8-sig").strip()
            except FileNotFoundError:
                problems.append(f"{where} is missing")
                continue
            except (OSError, UnicodeDecodeError) as error:
                problems.append(f"{where} cannot be read: {error}")
                continue
            # deliver skips an empty text silently, so the old one would stay.
            if not text:
                problems.append(f"{where} is empty. If that is on purpose, "
                                "list it under `skip_text`")
            elif len(text) > limit:
                problems.append(f"{where} has {len(text)} characters; "
                                f"Apple allows {limit}")
            texts[language, field] = text
    return texts


def staged_image(root: Path, panel: render.Panel) -> Path:
    # The number comes first because deliver orders images by file name.
    return root / panel.language / f"{panel.position:02d}_{panel.device}.png"


def check_images(root: Path, panels: Sequence[render.Panel]) -> List[str]:
    """What was rendered, against what the config asks for."""
    problems = []
    expected = {staged_image(root, panel): panel for panel in panels}
    found = {p for p in root.rglob("*") if p.is_file()}
    for path, panel in expected.items():
        name = path.relative_to(root)
        if path not in found:
            problems.append(f"image missing: {name}")
            continue
        size = render.png_size(path)
        if size != panel.size:
            problems.append(
                f"wrong size: {name} is "
                + ("not a PNG" if size is None else f"{size[0]}x{size[1]}")
                + f"; config.yaml says {panel.size[0]}x{panel.size[1]}")
    for path in sorted(found - set(expected)):
        problems.append(f"image not in config.yaml: {path.relative_to(root)}")
    counts: Dict[Tuple[str, str], int] = {}
    for panel in panels:
        key = (panel.language, panel.device)
        counts[key] = counts.get(key, 0) + 1
    for (language, device), count in counts.items():
        if count > MAX_IMAGES:
            problems.append(f"{language}: {count} {device} images; Apple "
                            f"allows {MAX_IMAGES}")
    return problems


def check_tools(problems: List[str]) -> None:
    path = key_path()
    try:
        key = json.loads(path.read_text(encoding="utf-8"))
        # Never quote the content or the parser's message, which can quote it.
        if not isinstance(key, dict) or not key.get("key_id") or not key.get("key"):
            problems.append(f"{path} is not fastlane's JSON format: it needs "
                            "`key_id`, `issuer_id` and `key`")
    except FileNotFoundError:
        problems.append(f"No App Store Connect API key at {path}. The README "
                        "says how to create it")
    except OSError as error:
        problems.append(f"Cannot open {path}: {error.strerror}")
    except ValueError:
        problems.append(f"{path} is not JSON. The README shows the format")
    if not GEMS_DIR.is_dir():
        problems.append("fastlane is not installed. Run: make install-fastlane")
    elif shutil.which("bundle") is None:
        problems.append("Ruby's `bundle` command was not found on PATH")


# ---------- running the Ruby side ----------

@contextlib.contextmanager
def app_lock(app: str) -> Iterator[int]:
    """Held by the open file, so the system releases it however we end."""
    STAGING_DIR.mkdir(exist_ok=True)
    with open(STAGING_DIR / f"{app}.lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ProblemsFound([f"A backup or upload of {app} is already "
                                 "running. Wait for it, or stop it first"])
        yield f.fileno()


@dataclass(frozen=True)
class Answer:
    data: dict         # empty if the answer cannot be read
    failed: bool
    interrupted: bool


def call_ruby(request: dict, folder: Path, lock: int) -> Answer:
    request_path, response_path = folder / "request.json", folder / "response.json"
    # The Ruby side replaces this right before the first change in the store.
    # If it dies earlier, this is still here and still true.
    response_path.write_text(json.dumps({"changed": False}), encoding="utf-8")
    request_path.write_text(json.dumps(
        {**request, "api_key_path": str(key_path()),
         "response": str(response_path)}), encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if k in ENV_NAMES or k.startswith(ENV_PREFIXES)}
    env.update({"BUNDLE_GEMFILE": str(render.BASE_DIR / "Gemfile"),
                "BUNDLE_PATH": str(GEMS_DIR), "BUNDLE_FROZEN": "true",
                "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8",
                "FASTLANE_SKIP_UPDATE_CHECK": "1"})

    interrupted: List[int] = []
    children: List[subprocess.Popen] = []

    def note(number, _frame):
        # Do not stop here: only the child's answer tells whether the store was
        # changed. Ctrl-C and a closed terminal reach the child directly.
        if not interrupted and number == signal.SIGTERM:
            for child in children:
                child.terminate()
        interrupted.append(number)

    # Set before the child starts, or a signal in between would leave it alone.
    before = [signal.signal(number, note) for number in render.STOP_SIGNALS]
    # The child keeps the lock open too: if only this process is killed, a
    # second upload must still not start next to the first.
    child = subprocess.Popen(
        ["bundle", "exec", "ruby", str(RUBY_SCRIPT), str(request_path)],
        cwd=folder, env=env, pass_fds=(lock,))
    children.append(child)
    if interrupted:
        child.terminate()
    code = wait_for(child, interrupted)
    if interrupted:
        render.ignore_signals()
    else:
        for number, handler in zip(render.STOP_SIGNALS, before):
            signal.signal(number, handler)
    try:
        data = json.loads(response_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return Answer(data, code != 0, bool(interrupted))


def wait_for(child: subprocess.Popen, interrupted: List[int]) -> int:
    while not interrupted:
        with contextlib.suppress(subprocess.TimeoutExpired):
            return child.wait(timeout=0.5)
    try:
        return child.wait(timeout=STOP_TIMEOUT)
    except subprocess.TimeoutExpired:
        child.kill()
        return child.wait()


def ask_store(request: dict, folder: Path, lock: int) -> dict:
    """For requests that only read. Raises unless there is a full answer."""
    answer = call_ruby(request, folder, lock)
    if answer.interrupted:
        raise KeyboardInterrupt
    if answer.failed:
        raise ProblemsFound([answer.data.get("error")
                             or "fastlane ended without an answer; see above"])
    return answer.data


# ---------- backup ----------
#
# A copy is a folder in apps/<App>/backups/ with metadata/, screenshots/ and
# backup.json. The last holds the app id, the kind and the version.

@dataclass(frozen=True)
class Copy:
    folder: Path
    app_id: str
    kind: str            # live or editable
    version: dict        # every text and image, as App Store Connect had them
    missing: List[str]   # a copy with any of these does not count
    unsaved: List[str]   # images that Apple had not finished


def read_copy(folder: Path) -> Copy:
    saved = json.loads((folder / "backup.json").read_text(encoding="utf-8"))
    version = saved["version"]
    return Copy(folder, saved["app_id"], saved["kind"], version,
                *check_copy(folder, version))


def read_copies(app_dir: Path) -> Iterator[Tuple[str, Optional[Copy]]]:
    """Newest first, with None for one that cannot be read."""
    for folder in sorted((app_dir / "backups").glob("[!.]*"), reverse=True):
        try:
            copy = read_copy(folder)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            copy = None
        yield folder.name, copy


def check_copy(folder: Path, version: dict) -> Tuple[List[str], List[str]]:
    """What is missing in the folder, and which images could not be saved,
    because one that Apple has not finished has no address."""
    missing, unsaved = [], []
    for language, fields in version["texts"].items():
        missing += [f"{language}: {field}" for field in fields if not (
            folder / "metadata" / language / f"{field}.txt").is_file()]
    # Images of Messages and TV apps are one folder further down.
    found = {(p.parent.name, p.stem) for p in (folder / "screenshots").rglob("*")
             if p.is_file() and p.stat().st_size}
    for language, sets in version["images"].items():
        for name, images in sets.items():
            for i, image in enumerate(images):
                if (language, f"{i}_{name}_{i}") in found:
                    continue
                text = f"{language}: {name}: {image['name']}"
                if image["state"] == "COMPLETE":
                    missing.append(text)
                else:
                    unsaved.append(f"{text} ({image['state']})")
    return missing, unsaved


def save_copy(app: str, app_id: str, kinds: Sequence[str],
              lock: int) -> Copy:
    """Saves the first of these kinds of version that the app has."""
    backups = render.APPS_DIR / app / "backups"
    backups.mkdir(exist_ok=True)
    for leftover in backups.glob(".incomplete-*"):
        shutil.rmtree(leftover)
    # Readable by this user only: it can hold a demo password.
    folder = Path(tempfile.mkdtemp(prefix=".incomplete-", dir=backups))
    # Inside the repo, or rbenv and asdf would miss its .ruby-version. A
    # fixed name, so that the next run removes what a killed one left.
    work = STAGING_DIR / f".backup-{app}"
    try:
        if work.exists():
            shutil.rmtree(work)
        work.mkdir()
        answer = ask_store(
            {"action": "download", "app_id": app_id, "kinds": kinds,
             "metadata_path": str(folder / "metadata"),
             "screenshots_path": str(folder / "screenshots")}, work, lock)
        (folder / "backup.json").write_text(json.dumps(
            {"app_id": app_id, "kind": answer["kind"],
             "version": answer["version"]}, indent=2), encoding="utf-8")
        copy = read_copy(folder)
        if copy.missing:
            raise ProblemsFound([f"not saved: {text}" for text in copy.missing])
        target = free_name(backups, datetime.now().strftime("%Y-%m-%d_%H%M%S"))
        folder.rename(target)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return replace(copy, folder=target)


def backup(app: str) -> None:
    app_dir = find_app(app)
    problems: List[str] = []
    settings = read_settings(app_dir, render.load_config(app), (), problems)
    check_tools(problems)
    if problems:
        raise ProblemsFound(problems)
    with app_lock(app) as lock:
        copy = save_copy(app, settings.app_id, ["live", "editable"], lock)
    print(f"\nSaved the {copy.kind} version {copy.version['version']} to "
          f"{copy.folder}")
    print_unsaved(copy)
    print("It can hold review contact details and a demo password. Copy only "
          "language folders out of it.")


def print_unsaved(copy: Copy) -> None:
    if copy.unsaved:
        print("  Images that are not in the copy, because App Store Connect has "
              "not finished them:")
    for image in copy.unsaved:
        print(f"    {image}")


def find_live_backup_problem(app: str, app_dir: Path, app_id: str,
                             live: dict) -> Optional[str]:
    """None if there is a complete backup of the version that is live now."""
    others, broken = [], []
    for name, copy in read_copies(app_dir):
        if copy is None:
            broken.append(f"{name} is incomplete (backup.json cannot be read)")
        # A version saved while it was still editable can have changed before
        # it went live, so the kind must match too.
        elif copy.app_id != app_id or copy.kind != "live":
            continue
        elif copy.version["id"] != live["id"]:
            others.append(copy.version["version"])
        elif copy.missing:
            broken.append(f"{name} is incomplete ({'; '.join(copy.missing)})")
        else:
            return None
    text = f"No complete backup of the live version {live['version']}"
    if broken:
        text += f": {'; '.join(broken)}"
    elif others:
        text += f"; the last one is of {others[0]}"
    return f"{text}. Run: make backup APP={shlex.quote(app)}"


def find_copy(app_dir: Path, app_id: str, version: dict) -> Optional[Copy]:
    """The newest complete copy with exactly the content that is there now."""
    for _, copy in read_copies(app_dir):
        if copy and copy.app_id == app_id and not copy.missing and all(
                copy.version[key] == version[key]
                for key in ("id", "texts", "images")):
            return copy
    return None


def free_name(folder: Path, name: str) -> Path:
    path, number = folder / name, 1
    while path.exists():
        number += 1
        path = folder / f"{name}-{number}"
    return path


# ---------- upload ----------

def check_image_sets(panels: Sequence[render.Panel],
                     image_sets: Dict[str, Optional[str]]) -> List[str]:
    """`image_sets` maps each device to the App Store's name for its size."""
    problems = []
    first: Dict[str, str] = {}
    for device, size in {p.device: p.size for p in panels}.items():
        image_set = image_sets[device]
        if image_set is None:
            problems.append(f"config.yaml: device {device}: App Store Connect "
                            f"takes no images of {size[0]}x{size[1]}")
        elif first.setdefault(image_set, device) != device:
            problems.append(
                f"config.yaml: devices {first[image_set]} and {device} belong "
                f"to one image set in the App Store, {image_set}, and would be "
                "mixed there. Upload only one of them")
    return problems


def check_store(app: str, app_dir: Path, app_id: str, store: dict,
                languages: Sequence[str], text: bool) -> List[str]:
    problems = [f"App Store Connect has no language {language}"
                for language in store["unsupported_languages"]]
    editable = store["editable"]
    unfinished = [v for v in store["versions"]
                  if v["state"] not in FINISHED_STATES]
    if editable is None and unfinished:
        problems += [f"Version {v['version']} is in the state {v['state']} and "
                     "cannot be edited. Take it out of review or finish its "
                     "release in App Store Connect, then run this again"
                     for v in unfinished]
    elif editable is None:
        problems.append("The app has no version that can be edited. Create a "
                        "new version in App Store Connect, then run this again")
    elif editable["state"] == "WAITING_FOR_REVIEW":
        problems.append(f"Version {editable['version']} is waiting for review "
                        "and cannot be changed. Remove it from review in App "
                        "Store Connect, then run this again")
    else:
        present = set(editable["images"])
        if text and store["app_info_languages"] is None:
            problems.append("The app information, which holds the subtitle, "
                            "cannot be edited now")
        elif text:
            present &= set(store["app_info_languages"])
        # Apple takes a new language only with an app name, and deliver sends
        # none: it would stop halfway, and so would every repeat.
        problems += [f"{language} is not in version {editable['version']} yet. "
                     "Add the language there in App Store Connect and enter "
                     "its app name, then run this again"
                     for language in languages if language not in present
                     and language not in store["unsupported_languages"]]
    if store["live"]:
        problem = find_live_backup_problem(app, app_dir, app_id, store["live"])
        if problem:
            problems.append(problem)
    return problems


def is_first_version(store: dict) -> bool:
    """deliver sends no release notes then, by the same rule."""
    return len(store["versions"]) == 1


def print_plan(app_id: str, store: dict, languages: Sequence[str],
               panels: Sequence[render.Panel],
               texts: Dict[Tuple[str, str], str], copy: Copy) -> None:
    editable = store["editable"]
    present = editable["images"]
    untouched = [name for name in present if name not in languages]
    print(f"\nApp Store Connect: {app_id}")
    print(f"  Version that will change: {editable['version']} "
          f"({editable['state']})")
    print(f"  Copy of what it has now: {copy.folder}")
    print_unsaved(copy)
    print("  Languages in the store that stay untouched: "
          f"{', '.join(untouched) or 'none'}")
    if texts:
        print("  Text that will be replaced:")
        for language in languages:
            fields = [field for name, field in texts if name == language]
            print(f"    {language}: {', '.join(fields) or 'none'}")
        if is_first_version(store):
            print("    (release_notes are not sent for an app's first version)")
    if panels:
        print("  Image sets that will be deleted, every size included:")
        deleted = [f"    {language}: " + ", ".join(
                       f"{name} ({len(images)})" for name, images in sets.items())
                   for language, sets in present.items()
                   if language in languages and sets]
        print("\n".join(deleted) or "    none")
        print("  Images that will be sent:")
        for language in languages:
            devices = [p.device for p in panels if p.language == language]
            print(f"    {language}: " + ", ".join(
                f"{devices.count(d)} {d}" for d in dict.fromkeys(devices)))
    print("  Nothing is submitted for review.\n", flush=True)


def upload(app: str, only: str) -> int:
    if only not in ("", "screenshots", "text"):
        raise ProblemsFound([f"ONLY={only} must be screenshots or text"])
    images, text = only != "text", only != "screenshots"
    app_dir = find_app(app)
    cfg = render.load_config(app)

    problems: List[str] = []
    panels: List[render.Panel] = []
    texts: Dict[Tuple[str, str], str] = {}
    template_html = chrome = ""
    if "languages" not in cfg:
        raise ProblemsFound(["config.yaml: an upload needs `languages` and "
                             "captions; the README says how to add them"])
    languages = render.read_languages(cfg, [] if images else problems)
    settings = read_settings(app_dir, cfg, languages, problems)
    if images:
        try:
            panels, _ = render.load_panels(app_dir, cfg)
            template_html = render.read_template(cfg, app_dir)
        except ProblemsFound as found:
            problems += found.problems
        try:
            chrome = render.find_chrome()
        except ProblemsFound as found:
            problems += found.problems
    if text:
        texts = read_store_text(settings, languages, problems)
    check_tools(problems)
    if problems:
        raise ProblemsFound(problems)

    with app_lock(app) as lock:
        # deliver runs in this folder. It has to start empty: deliver would
        # pick up a stray .ipa or Deliverfile from it.
        folder = STAGING_DIR / app
        if folder.exists():
            shutil.rmtree(folder)
        screenshots, metadata = folder / "screenshots", folder / "metadata"
        screenshots.mkdir(parents=True)
        metadata.mkdir()
        for (language, field), content in texts.items():
            (metadata / language).mkdir(exist_ok=True)
            (metadata / language / f"{field}.txt").write_text(
                content, encoding="utf-8")
        if images:
            print(f"▶ {app}: rendering {len(panels)} images")
            render.render_panels(
                chrome, cfg, template_html,
                [(panel, staged_image(screenshots, panel)) for panel in panels])
            problems = check_images(screenshots, panels)
            if problems:
                raise ProblemsFound(problems)

        print("\nAsking App Store Connect ...", flush=True)
        question = {"action": "info", "app_id": settings.app_id,
                    "languages": languages, "device_images": {
                        panel.device: str(staged_image(screenshots, panel))
                        for panel in panels}}
        store = ask_store(question, folder, lock)
        problems = check_store(app, app_dir, settings.app_id, store,
                               languages, text)
        problems += check_image_sets(panels, store["image_sets"])
        if problems:
            raise ProblemsFound(problems)
        # Only now, because a check can no longer refuse the upload.
        version = store["editable"]
        copy = find_copy(app_dir, settings.app_id, version)
        if copy is None:
            print(f"\nSaving version {version['version']} before it changes ...",
                  flush=True)
            copy = save_copy(app, settings.app_id, ["editable"], lock)
        print_plan(settings.app_id, store, languages, panels, texts, copy)
        answer = call_ruby(
            {"action": "deliver", "app_id": settings.app_id,
             "languages": languages, "text": text, "images": images,
             "metadata_path": str(metadata),
             "screenshots_path": str(screenshots)}, folder, lock)
        if answer.failed:
            return report_failure(app, only, answer)

        # deliver also ends without an error when it left something out.
        print("\nChecking what App Store Connect has now ...", flush=True)
        try:
            differences = check_result(question, store, texts, panels, folder, lock)
        except (ProblemsFound, KeyboardInterrupt) as error:
            return report_unchecked(app, only, error)
    if differences:
        report_unfinished(app, only, "fastlane reported no error, but App "
                          "Store Connect does not have what was sent",
                          differences)
        return 1
    print("\nUploaded. App Store Connect has everything that was sent. Nothing "
          "was submitted for review; do that in App Store Connect.")
    return 0


def check_result(question: dict, before: dict,
                 texts: Dict[Tuple[str, str], str],
                 panels: Sequence[render.Panel], folder: Path,
                 lock: int) -> List[str]:
    """Asks the store again and lists what differs from what was sent."""
    if is_first_version(before):
        texts = {key: content for key, content in texts.items()
                 if key[1] != "release_notes"}
    images: Dict[Tuple[str, str], List[Path]] = {}
    for panel in panels:
        key = (panel.language, before["image_sets"][panel.device])
        images.setdefault(key, []).append(
            staged_image(folder / "screenshots", panel))
    for wait in (*RECHECK_WAITS, None):
        version = ask_store(question, folder, lock)["editable"]
        if version is None or version["id"] != before["editable"]["id"]:
            raise ProblemsFound(["the version can no longer be edited"])
        differences = compare_upload(version, texts, images)
        if not differences or wait is None:
            break
        print(f"  Not everything is there yet. Looking again in {wait} "
              "seconds ...", flush=True)
        time.sleep(wait)
    return differences


def compare_upload(version: dict, texts: Dict[Tuple[str, str], str],
                   images: Dict[Tuple[str, str], List[Path]]) -> List[str]:
    """What was sent, against what the version has now."""
    def lines(text: str) -> List[str]:
        return [line.rstrip() for line in text.strip().splitlines()]

    problems = []
    for (language, field), sent in texts.items():
        found = version["texts"].get(language, {}).get(field) or ""
        if lines(found) != lines(sent):
            problems.append(f"{language}: {field} "
                            + ("is another text" if found else "is missing"))

    # An upload replaces every image set of its languages, so a set that was
    # not sent must be gone.
    expected = dict(images)
    for language in dict.fromkeys(language for language, _ in images):
        for name, there in version["images"].get(language, {}).items():
            if there:
                expected.setdefault((language, name), [])
    for (language, name), paths in expected.items():
        checksums = {path.name: hashlib.md5(path.read_bytes()).hexdigest()
                     for path in paths}
        found_names = []
        for image in version["images"].get(language, {}).get(name, []):
            text = str(image["name"])
            if image["state"] not in ARRIVED_STATES:
                text += f" ({image['state']})"
            # Apple publishes the checksum some time after the image.
            elif image["checksum"] and image["checksum"] != checksums.get(
                    text, image["checksum"]):
                text += " (another image)"
            found_names.append(text)
        if found_names != list(checksums):
            problems.append(f"{language}: image set {name} has "
                            f"{', '.join(found_names) or 'no images'} instead "
                            f"of {', '.join(checksums) or 'none'}")
    return problems


def upload_command(app: str, only: str) -> str:
    command = f"make upload APP={shlex.quote(app)}"
    return f"{command} ONLY={only}" if only else command


def report_unfinished(app: str, only: str, reason: str,
                      differences: Sequence[str] = ()) -> None:
    print(f"\n{reason}. The upload did not finish, and the store may now hold "
          "an incomplete set of images or text.", file=sys.stderr)
    if differences:
        print(f"{len(differences)} difference(s):", file=sys.stderr)
    for difference in differences:
        print(f"  - {difference}", file=sys.stderr)
    print("To repair it, run the same command again: "
          f"{upload_command(app, only)}", file=sys.stderr)


def report_unchecked(app: str, only: str, error: BaseException) -> int:
    stopped = isinstance(error, KeyboardInterrupt)
    print("\nfastlane reported no error, but the result could not be checked: "
          f"{'you stopped the check' if stopped else error}.\nLook at the "
          "version in App Store Connect, or run the same command again: "
          f"{upload_command(app, only)}", file=sys.stderr)
    return 130 if stopped else 1


def report_failure(app: str, only: str, answer: Answer) -> int:
    reason = ("You stopped it" if answer.interrupted
              else "You declined the preview" if answer.data.get("declined")
              else answer.data.get("error") or "fastlane ended unexpectedly")
    # Only a clear answer counts. Without one, the store may have changed.
    if answer.data.get("changed") is False:
        print(f"\n{reason}. Nothing was changed in App Store Connect.",
              file=sys.stderr)
    else:
        report_unfinished(app, only, reason)
    return 130 if answer.interrupted else 1


# ---------- main ----------

def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["backup", "upload"])
    parser.add_argument("--app", required=True,
                        help="App name, matching a folder under apps/")
    parser.add_argument("--only", default="",
                        help="upload only `screenshots` or only `text`")
    args = parser.parse_args()
    render.stop_on_signals()
    result = ("No backup was saved." if args.command == "backup"
              else "Nothing was changed in App Store Connect.")
    try:
        if args.command == "upload":
            return upload(args.app, args.only)
        backup(args.app)
    except ProblemsFound as found:
        render.report_problems(found, result)
        return 1
    except KeyboardInterrupt:
        print(f"\nStopped. {result}", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
