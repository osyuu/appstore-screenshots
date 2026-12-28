"""Stands in for `bundle exec ruby app_store_connect.rb REQUEST`: answers from
$HOME/store.json and logs each call to $HOME/calls.json, one per line. After an
upload, $HOME/sent.json is the editable version. `tamper` in store.json changes
it: a list of [texts or images, language, field or image set, value]."""

import hashlib
import json
import os
import signal
import sys
import time
from pathlib import Path

home = Path(os.environ["HOME"])
store = json.loads((home / "store.json").read_text())
sent = home / "sent.json"
request = json.loads(Path(sys.argv[-1]).read_text())
with open(home / "calls.json", "a") as f:
    f.write(json.dumps({"args": sys.argv[1:], "env": dict(os.environ),
                        "request": request,
                        "folder": os.getcwd(),
                        "files": sorted(os.listdir())}) + "\n")

FIELDS = ("subtitle", "description", "keywords", "promotional_text",
          "release_notes")
SETS = {"iphone": "APP_IPHONE_65", "ipad": "APP_IPAD_PRO_3GEN_129"}


def answer(code=0, **data):
    Path(request["response"]).write_text(json.dumps(data))
    sys.exit(code)


def late():
    """`late` in store.json: how many looks after an upload show the old state."""
    calls = [json.loads(line) for line in (home / "calls.json").read_text().splitlines()]
    looks = sum(c["request"]["action"] == "info" for c in calls)
    return looks - 1 <= store.get("late", 0) and looks > 1


def describe(kind):
    """The version in the shape that app_store_connect.rb gives it."""
    version = store[kind]
    if version is None:
        return None
    if kind == "editable" and sent.exists() and not late():
        return json.loads(sent.read_text())
    return {
        **{key: version[key] for key in ("id", "version", "state")},
        "texts": {language: {field: f"{language} {field} of {version['version']}"
                             for field in FIELDS}
                  for language in version["languages"]},
        "images": {language: {
            name: [{"name": f"old{i}.png", "checksum": f"old{i}",
                    "state": "COMPLETE"} for i in range(count)]
            for name, count in sets.items()}
            for language, sets in version["languages"].items()}}


def info():
    if sent.exists() and store.get("check") == "fails":
        answer(1, error="Apple does not answer")
    if sent.exists() and store.get("check") == "waits":
        wait()
    answer(versions=[store[name] for name in ("live", "editable") if store[name]],
           image_sets={device: SETS[device] for device in request["device_images"]},
           unsupported_languages=store.get("unsupported_languages", []),
           live=store["live"], editable=describe("editable"),
           app_info_languages=store.get(
               "app_info_languages", list((store["editable"] or {}).get("languages", {}))))


def download():
    kind = next(name for name in request["kinds"] if store[name])
    version = describe(kind)
    for language, texts in version["texts"].items():
        folder = Path(request["metadata_path"], language)
        folder.mkdir(parents=True)
        for field, text in texts.items():
            (folder / f"{field}.txt").write_text(f"{text}\n")
    for language, sets in version["images"].items():
        folder = Path(request["screenshots_path"], language)
        folder.mkdir(parents=True)
        for name, images in sets.items():
            for i in range(len(images) - store.get("lost_images", 0)):
                (folder / f"{i}_{name}_{i}.png").write_bytes(b"png")
    if store.get("wait"):
        wait()
    answer(kind=kind, version=version)


def wait(changed=False):
    """Until a signal comes. Like the real script, ignores a second one."""
    def stop(*_):
        for number in signals:
            signal.signal(number, signal.SIG_IGN)
        answer(1, error="SIGINT", declined=False, changed=changed)
    signals = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    for number in signals:
        signal.signal(number, stop)
    (home / "waiting").write_text(str(os.getpid()))
    time.sleep(60)


def receive():
    version = describe("editable")
    for path in sorted(Path(request["metadata_path"]).glob("*/*.txt")):
        if store["live"] or path.stem != "release_notes":
            version["texts"].setdefault(path.parent.name, {})[path.stem] = path.read_text()
    for folder in Path(request["screenshots_path"]).iterdir():
        sets = version["images"][folder.name] = {}
        for path in sorted(folder.iterdir()):
            sets.setdefault(SETS[path.stem.split("_")[1]], []).append(
                {"name": path.name, "state": "COMPLETE",
                 "checksum": hashlib.md5(path.read_bytes()).hexdigest()})
    for part, language, key, value in store.get("tamper", []):
        version[part][language][key] = value
    sent.write_text(json.dumps(version))


def deliver():
    ending = store.get("deliver", "works")
    if ending == "declined":
        answer(1, error="declined", declined=True, changed=False)
    if ending == "waits at preview":
        wait(changed=False)
    if ending == "fails early":
        answer(1, error="no preview", declined=False, changed=False)
    if ending == "fails late":
        answer(1, error="Apple said no", declined=False, changed=True)
    if ending != "killed early":
        Path(request["response"]).write_text(json.dumps({"changed": True}))
    if ending.startswith("killed"):
        os.kill(os.getpid(), signal.SIGKILL)
    if ending == "waits in upload":
        wait(changed=True)
    receive()
    answer(changed=True)


{"info": info, "download": download, "deliver": deliver}[request["action"]]()
