#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml"]
# ///
"""
App Store Screenshot Renderer — HTML template + headless Chrome.

Composites app screenshots into App Store marketing images by filling an
HTML template per panel and rasterizing it with headless Chrome at the
exact device canvas size. This replaces the earlier Pillow compositor:
templates are plain HTML/CSS, so gradients, glows, device frames and
typography are designed (and previewed) in a browser instead of being
re-implemented in imaging code.

Usage:
  uv run render.py --app MyApp [--device iphone|ipad|all] [--locale ja]
                               [--keep-html]
  python render.py --app MyApp ...   # if PyYAML is already installed

Requires: PyYAML + a Chrome/Chromium binary (override with $CHROME_BIN).
The PyYAML dependency is declared inline (PEP 723) above, so `uv run`
installs it automatically — no venv or `--with pyyaml` needed.
"""

from __future__ import annotations

import argparse
import contextlib
import html
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

import yaml

BASE_DIR = Path(__file__).parent
APPS_DIR = BASE_DIR / "apps"
TEMPLATES_DIR = BASE_DIR / "templates"
OUTPUT_DIR = BASE_DIR / "output"

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome",
    "chromium",
    "chromium-browser",
]

MARK_RE = re.compile(r"\[\[(.*?)\]\]")
LEFTOVER_RE = re.compile(r"\{\{[A-Z0-9_]+\}\}")

# Keys consumed by the engine itself; everything else in `style:` or a
# screenshot item is passed through to the template as {{UPPERCASED_KEY}}.
RESERVED_ITEM_KEYS = {"id", "iphone", "ipad", "headline", "subheadline"}

# With `languages`, these belong in captions/<language>.yaml, as does every
# other key that any captions file uses.
TEXT_KEYS = {"headline", "subheadline", "badge"}
REQUIRED_TEXT_KEYS = {"headline", "subheadline"}

# Languages, devices and file names become folders that are deleted before a
# render, so a value like ".." must never pass.
LANGUAGE_RE = re.compile(r"[a-z]{2,3}(-[A-Za-z]{2,4})?")
DEVICE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")

RTL_LANGUAGES = {"ar", "he", "ur"}

# Each worker is a whole Chrome; more than this gains little and uses a lot
# of memory at iPad canvas sizes.
MAX_WORKERS = min(4, os.cpu_count() or 1)
CHROME_TIMEOUT = 120  # seconds


class ProblemsFound(Exception):
    """Everything that is wrong, so the user can fix it in one pass."""

    def __init__(self, problems: Sequence[str]):
        super().__init__("\n".join(problems))
        self.problems = list(problems)


@dataclass(frozen=True)
class Panel:
    """One image to render. `language` is None in a config without languages."""
    language: Optional[str]
    device: str
    size: Tuple[int, int]
    position: int          # 1-based place in the config, over all devices
    index: int             # 0-based place among the panels of this device
    count: int
    filename: str
    capture: Path
    item: dict             # config item merged with this language's captions


def find_chrome() -> str:
    env = os.environ.get("CHROME_BIN")
    if env:
        if shutil.which(env) is None:
            raise ProblemsFound([
                f"No program at the path in CHROME_BIN: {env}. A browser "
                "update can change that path"])
        return env
    for cand in CHROME_CANDIDATES:
        found = shutil.which(cand)
        if found:
            return found
    raise ProblemsFound([
        "No Chrome/Chromium binary found. Install Chrome or set $CHROME_BIN."
    ])


def rich_text(text: str) -> str:
    """Escape + markup: `[[keyword]]` -> <em>keyword</em>, newline -> <br>."""
    out_lines = []
    for line in text.split("\n"):
        parts, last = [], 0
        for m in MARK_RE.finditer(line):
            parts.append(html.escape(line[last:m.start()]))
            parts.append(f"<em>{html.escape(m.group(1))}</em>")
            last = m.end()
        parts.append(html.escape(line[last:]))
        out_lines.append("".join(parts))
    return "<br>".join(out_lines)


def load_config(app: str) -> dict:
    path = APPS_DIR / app / "config.yaml"
    try:
        cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ProblemsFound([f"No config file: {path}"])
    except yaml.YAMLError as error:
        raise ProblemsFound([f"{path}: {error}"])
    if not isinstance(cfg, dict):
        raise ProblemsFound([f"{path}: the file must be a map"])
    return cfg


def read_template(cfg: dict, app_dir: Path) -> str:
    """`template: generic` -> templates/generic.html (shared, committed);
    `template: template.html` / any *.html -> resolved against the app dir
    (app-local template, e.g. a brand-specific look)."""
    name = cfg.get("template", "generic")
    if name.endswith(".html"):
        path = (app_dir / name).resolve()
    else:
        path = TEMPLATES_DIR / f"{name}.html"
    if not path.exists():
        raise ProblemsFound([f"Template not found: {path}"])
    return path.read_text(encoding="utf-8")


def find_screenshot(app_dir: Path, device: str, filename: str) -> Path | None:
    for cand in (
        app_dir / "screenshots" / device / filename,
        app_dir / "screenshots" / filename,
    ):
        if cand.exists():
            return cand
    return None


def png_size(path: Path) -> Optional[Tuple[int, int]]:
    """Width and height from the header, or None if this is not a PNG."""
    with open(path, "rb") as f:
        head = f.read(24)
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


# ---------- config + captions -> panels ----------

def load_panels(app_dir: Path, cfg: dict, locale: str = ""
                ) -> Tuple[List[Panel], List[str]]:
    """Every panel of the app, or of one language, and warnings. Raises
    ProblemsFound with all problems at once, so nothing is rendered from a
    half-valid config. With `locale`, no other captions file is opened."""
    problems: List[str] = []
    languages = read_languages(cfg, problems) if "languages" in cfg else []
    if locale and not problems:
        if locale not in languages:
            raise ProblemsFound([f"LOCALE={locale} is not in the `languages` "
                                 f"of apps/{app_dir.name}/config.yaml"])
        languages = [locale]
    if "languages" not in cfg:
        return _panels_without_languages(app_dir, cfg)
    devices = _read_devices(cfg, problems)
    items = _read_items(app_dir, cfg, devices, problems)
    captions = _read_captions(app_dir, cfg, languages, items, problems)
    if problems:
        raise ProblemsFound(problems)

    panels = []
    for language in languages:
        for device, size in devices.items():
            shown = [(position, item) for position, item
                     in enumerate(items, start=1) if item.get(device)]
            for index, (position, item) in enumerate(shown):
                text = captions[language][str(item["id"])]
                panels.append(Panel(
                    language, device, size, position, index, len(shown),
                    item[device], find_screenshot(app_dir, device, item[device]),
                    {**item, **text}))
    return panels, []


def _panels_without_languages(app_dir: Path, cfg: dict
                              ) -> Tuple[List[Panel], List[str]]:
    panels, warnings = [], []
    for device, dev_cfg in cfg["devices"].items():
        if not dev_cfg:
            continue
        shown = [(position, item) for position, item
                 in enumerate(cfg["screenshots"], start=1) if item.get(device)]
        for index, (position, item) in enumerate(shown):
            capture = find_screenshot(app_dir, device, item[device])
            if capture is None:
                warnings.append(f"[{device}] screenshot missing, skipped: "
                                f"{item[device]}")
                continue
            panels.append(Panel(None, device, tuple(dev_cfg["size"]), position,
                                index, len(shown), item[device], capture, item))
    return panels, warnings


def read_languages(cfg: dict, problems: List[str]) -> List[str]:
    value = cfg.get("languages")
    if not isinstance(value, list) or not value:
        problems.append("config.yaml: `languages` must be a list of "
                        "App Store Connect languages, such as [en-US, ja]")
        return []
    languages: List[str] = []
    for entry in value:
        if entry is False:
            problems.append('config.yaml: YAML reads a bare `no` as false; '
                            'write "no" in quotes for Norwegian')
        elif not isinstance(entry, str) or not LANGUAGE_RE.fullmatch(entry):
            problems.append(f"config.yaml: not a language name: {entry!r}")
        elif entry.lower() in [known.lower() for known in languages]:
            problems.append(f"config.yaml: language listed twice: {entry}")
        else:
            languages.append(entry)
    return languages


def _read_devices(cfg: dict, problems: List[str]
                  ) -> Dict[str, Tuple[int, int]]:
    value = cfg.get("devices")
    if not isinstance(value, dict) or not value:
        problems.append("config.yaml: `devices` must map a device to its size")
        return {}
    devices = {}
    for name, dev_cfg in value.items():
        size = dev_cfg.get("size") if isinstance(dev_cfg, dict) else None
        if not isinstance(name, str) or not DEVICE_RE.fullmatch(name):
            problems.append(f"config.yaml: not a device name: {name!r}")
        elif (not isinstance(size, list) or len(size) != 2
              or not all(type(n) is int and n > 0 for n in size)):
            problems.append(f"config.yaml: device {name}: `size` must be "
                            "[width, height] in pixels")
        else:
            devices[name] = (size[0], size[1])
    return devices


def _read_items(app_dir: Path, cfg: dict, devices: Dict[str, Tuple[int, int]],
                problems: List[str]) -> List[dict]:
    value = cfg.get("screenshots")
    if not isinstance(value, list) or not value:
        problems.append("config.yaml: `screenshots` must be a list of panels")
        return []
    items: List[dict] = []
    ids = set()
    used = set()
    for position, item in enumerate(value, start=1):
        if not isinstance(item, dict) or item.get("id") in (None, ""):
            problems.append(f"config.yaml: screenshot {position} has no `id`")
            continue
        name = str(item["id"])
        if name in ids:
            problems.append(f"config.yaml: `id` used twice: {name}")
            continue
        ids.add(name)
        items.append(item)
        if not any(item.get(device) for device in devices):
            problems.append(f"config.yaml: {name} has no capture for any device")
        for device in devices:
            filename = item.get(device)
            if not filename:
                continue
            if not isinstance(filename, str) or Path(filename).name != filename:
                problems.append(f"config.yaml: {name}: {device} must be a file "
                                f"name without folders: {filename!r}")
                continue
            # Images are named after their capture, so a second panel with the
            # same capture would replace the first one.
            if (device, filename.lower()) in used:
                problems.append(f"config.yaml: {name}: another {device} panel "
                                f"already uses {filename}; copy the capture to "
                                "a new name")
            used.add((device, filename.lower()))
            capture = find_screenshot(app_dir, device, filename)
            if capture is None:
                problems.append(f"{name}: {device} capture missing: "
                                f"screenshots/{device}/{filename}")
            elif filename.lower().endswith(".png") and not png_size(capture):
                problems.append(f"{name}: {device} capture is not a PNG file: "
                                f"{capture.relative_to(app_dir)}")
    return items


class _NoDuplicatesLoader(yaml.SafeLoader):
    """YAML keeps the last of two equal keys and says nothing, which would
    drop a translation unnoticed."""


def _map_without_duplicates(loader, node):
    seen = set()
    for key_node, _ in node.value:
        if key_node.value in seen:
            raise yaml.constructor.ConstructorError(
                None, None, f"key used twice: {key_node.value}",
                key_node.start_mark)
        if isinstance(key_node, yaml.ScalarNode):
            seen.add(key_node.value)
    return loader.construct_mapping(node, deep=True)


_NoDuplicatesLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _map_without_duplicates)


def _read_captions(app_dir: Path, cfg: dict, languages: List[str],
                   items: List[dict], problems: List[str]
                   ) -> Dict[str, Dict[str, dict]]:
    engine_keys = {"id"} | set(cfg.get("devices") or {})
    captions: Dict[str, Dict[str, dict]] = {}
    for language in languages:
        where = f"captions/{language}.yaml"
        try:
            text = (app_dir / where).read_text(encoding="utf-8")
            # SafeLoader subclass: builds plain values only.
            data = yaml.load(text, Loader=_NoDuplicatesLoader)
        except FileNotFoundError:
            problems.append(f"{language}: file missing: {where}")
            continue
        except (yaml.YAMLError, UnicodeDecodeError) as error:
            problems.append(f"{language}: cannot read {where}: {error}")
            continue
        if not isinstance(data, dict):
            problems.append(f"{language}: {where} must map each screenshot id "
                            "to its text")
            continue
        captions[language] = {}
        for name, entry in data.items():
            if not isinstance(entry, dict):
                problems.append(f"{language}: {name}: must be a map such as "
                                "`headline: ...`")
                entry = {}
            captions[language][str(name)] = entry

    ids = [str(item["id"]) for item in items]
    keys = {name: set(REQUIRED_TEXT_KEYS) for name in ids}
    for entries in captions.values():
        for name, entry in entries.items():
            if name in keys:
                keys[name] |= set(entry)

    for language, entries in captions.items():
        for name in entries:
            if name not in keys:
                problems.append(f"{language}: {name}: no screenshot in "
                                "config.yaml has this id")
        for name in ids:
            if name not in entries:
                problems.append(f"{language}: {name}: caption missing")
                continue
            for key in sorted(keys[name], key=str):
                if key not in entries[name]:
                    problems.append(f"{language}: {name}: `{key}` missing "
                                    "(write null for none)")
                    continue
                value = entries[name][key]
                if key in engine_keys:
                    problems.append(f"{language}: {name}: `{key}` belongs in "
                                    "config.yaml, not in the captions")
                elif value is not None and (not isinstance(value, str)
                                            or not value.strip()):
                    problems.append(f"{language}: {name}: `{key}` must be text "
                                    "in quotes, or null for none")

    text_keys = TEXT_KEYS.union(*keys.values()) - engine_keys
    for name, source in [("style", cfg.get("style") or {})] + [
            (str(item["id"]), item) for item in items]:
        for key in sorted(text_keys & set(source), key=str):
            problems.append(f"config.yaml: {name}: `{key}` is text; move it to "
                            "captions/<language>.yaml")
    return captions


# ---------- panels -> PNG ----------

def text_direction(language: str) -> str:
    return "rtl" if language.split("-")[0] in RTL_LANGUAGES else "ltr"


def build_vars(cfg: dict, panel: Panel) -> Dict[str, str]:
    language = panel.language or "en"
    panel_pos = panel.index / (panel.count - 1) if panel.count > 1 else 0.5
    variables: Dict[str, str] = {}
    # style-level extras first, per-item extras override
    for source in (cfg.get("style") or {}, panel.item):
        for key, value in source.items():
            if key in RESERVED_ITEM_KEYS or value is None:
                continue
            variables[key.upper()] = str(value)
    variables.update({
        "W": str(panel.size[0]),
        "H": str(panel.size[1]),
        "DEVICE": panel.device,
        "LANG": language,
        "DIR": text_direction(language),
        "APP_NAME": str(cfg.get("app", {}).get("name", "")),
        "ROOT": BASE_DIR.resolve().as_uri(),
        "SCREENSHOT_SRC": panel.capture.resolve().as_uri(),
        "HEADLINE_HTML": rich_text(panel.item.get("headline") or ""),
        "SUBHEADLINE_HTML": rich_text(panel.item.get("subheadline") or ""),
        "PANEL_POS": f"{panel_pos:.4f}",
        "PANEL_INDEX": str(panel.index),
        "PANEL_COUNT": str(panel.count),
    })
    return variables


def fill_template(template_html: str, variables: Dict[str, str]) -> str:
    out = template_html
    for key, value in variables.items():
        out = out.replace("{{" + key + "}}", value)
    return LEFTOVER_RE.sub("", out)


class Browsers:
    """The Chromes of one render. Each runs in its own process group, because
    killing only the main process can leave its helpers running."""

    def __init__(self, chrome: str):
        self.chrome = chrome
        self._lock = threading.Lock()
        self._running: Set[subprocess.Popen] = set()
        self._stopped = False

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            for process in self._running:
                self._kill(process)

    @staticmethod
    def _kill(process: subprocess.Popen) -> None:
        # Repeat until nobody is left: one kill misses a helper that is just
        # being started, and that helper would then run on.
        deadline = time.monotonic() + 5
        with contextlib.suppress(OSError):  # the group is gone
            while time.monotonic() < deadline:
                os.killpg(process.pid, signal.SIGKILL)
                time.sleep(0.01)

    def _run(self, args: List[str]) -> Tuple[Optional[int], str]:
        with self._lock:
            if self._stopped:
                raise ProblemsFound(["stopped"])
            process = subprocess.Popen(
                [self.chrome, *args], stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, start_new_session=True)
            self._running.add(process)
        with process:
            try:
                output, _ = process.communicate(timeout=CHROME_TIMEOUT)
                return process.returncode, output
            except subprocess.TimeoutExpired:
                return None, f"no answer after {CHROME_TIMEOUT} seconds"
            finally:
                with self._lock:
                    self._running.discard(process)
                self._kill(process)

    def rasterize(self, html_path: Path, out_png: Path,
                  size: Tuple[int, int]) -> None:
        args = [
            "--headless", "--disable-gpu", "--hide-scrollbars",
            # Without this Chrome asks for the login keychain, and macOS may
            # offer to reset it when HOME is not the real one.
            "--use-mock-keychain",
            "--force-device-scale-factor=1",
            f"--screenshot={out_png.resolve()}",
            f"--window-size={size[0]},{size[1]}",
            html_path.resolve().as_uri(),
        ]
        # On a busy machine Chrome sometimes hangs or dies while it exits.
        # Without a second try, one such panel would throw away the whole set.
        for _ in range(2):
            code, output = self._run(args)
            if code == 0 and out_png.exists():
                return
        raise ProblemsFound(
            [f"Chrome could not render {html_path.name}:\n{output}"])


STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


def ignore_signals() -> None:
    """Call this before cleaning up. `uv run` and make pass on a signal that
    the terminal has also sent here, and the second one would break into the
    clean-up and leave Chromes running."""
    # Not SIG_IGN: Python prints an error if a signal is waiting at that moment.
    for number in STOP_SIGNALS:
        signal.signal(number, lambda *_: None)


def stop_on_signals() -> None:
    """Makes a closed terminal or `kill` take the same way out as Ctrl-C, so
    that running Chromes are stopped too."""
    def interrupt(*_):
        ignore_signals()
        raise KeyboardInterrupt
    for number in STOP_SIGNALS:
        signal.signal(number, interrupt)


def render_panels(chrome: str, cfg: dict, template_html: str,
                  jobs: Sequence[Tuple[Panel, Path]],
                  keep_html: bool = False) -> None:
    """Render each panel to its path. Several Chromes run at once, but files
    are put in place in list order, so the result equals a serial run."""
    browsers = Browsers(chrome)
    with tempfile.TemporaryDirectory(prefix="appstore-render-") as tmp, \
            ThreadPoolExecutor(MAX_WORKERS) as pool:
        try:
            running = []
            for number, (panel, out_png) in enumerate(jobs):
                work = Path(tmp) / str(number)
                work.mkdir()
                html_path = work / f"{out_png.stem}.render.html"
                # Chrome picks the image format by this extension.
                png = work / f"panel{out_png.suffix}"
                html_path.write_text(fill_template(template_html,
                                                   build_vars(cfg, panel)),
                                     encoding="utf-8")
                running.append((html_path, png, out_png, pool.submit(
                    browsers.rasterize, html_path, png, panel.size)))
            for html_path, png, out_png, done in running:
                done.result()
                out_png.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(png), str(out_png))
                if keep_html:
                    shutil.move(str(html_path),
                                str(out_png.parent / html_path.name))
                print(f"    ✓ {out_png.relative_to(BASE_DIR)}", flush=True)
        except BaseException:
            ignore_signals()
            browsers.stop()
            pool.shutdown(wait=False, cancel_futures=True)
            raise


def output_path(root: Path, panel: Panel) -> Path:
    if panel.language is None:
        return root / panel.device / panel.filename
    return root / panel.language / panel.device / panel.filename


def render_app(app: str, device: str, locale: str, keep_html: bool) -> None:
    app_dir = APPS_DIR / app
    cfg = load_config(app)
    panels, warnings = load_panels(app_dir, cfg, locale)
    if device != "all":
        panels = [p for p in panels if p.device == device]
        warnings = [w for w in warnings if w.startswith(f"[{device}]")]
    template_html = read_template(cfg, app_dir)
    chrome = find_chrome()

    print(f"▶ {app}")
    for warning in warnings:
        print(f"    ⚠️  {warning}")
    if not panels:
        print("  nothing to render for this device")
    root = OUTPUT_DIR / app
    jobs = [(panel, output_path(root, panel)) for panel in panels]
    if "languages" in cfg:
        for folder in {out_png.parent for _, out_png in jobs}:
            if folder.exists():
                shutil.rmtree(folder)
    render_panels(chrome, cfg, template_html, jobs, keep_html)
    print(f"\nDone. Output: {root}")


def report_problems(found: ProblemsFound, consequence: str) -> None:
    print(f"\n{len(found.problems)} problem(s). {consequence}",
          file=sys.stderr)
    for problem in found.problems:
        print(f"  - {problem}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", required=True,
                        help="App name, matching a folder under apps/")
    parser.add_argument("--device", default="all",
                        choices=["iphone", "ipad", "all"])
    parser.add_argument("--locale", default="",
                        help="render only this one of the config's languages")
    parser.add_argument("--keep-html", action="store_true",
                        help="keep the intermediate .render.html next to "
                             "each PNG (debugging)")
    args = parser.parse_args()
    stop_on_signals()
    try:
        render_app(args.app, args.device, args.locale, args.keep_html)
    except ProblemsFound as found:
        report_problems(found, "Rendering stopped.")
        return 1
    except KeyboardInterrupt:
        print("\nStopped. The images in output/ are incomplete.",
              file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
