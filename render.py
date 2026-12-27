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
  uv run render.py --app MyApp [--device iphone|ipad|all] [--keep-html]
  python render.py --app MyApp ...   # if PyYAML is already installed

Requires: PyYAML + a Chrome/Chromium binary (override with $CHROME_BIN).
The PyYAML dependency is declared inline (PEP 723) above, so `uv run`
installs it automatically — no venv or `--with pyyaml` needed.
"""

from __future__ import annotations

import argparse
import html
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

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


def find_chrome() -> str:
    env = os.environ.get("CHROME_BIN")
    if env:
        return env
    for cand in CHROME_CANDIDATES:
        if "/" in cand and Path(cand).exists():
            return cand
        found = shutil.which(cand)
        if found:
            return found
    raise SystemExit(
        "No Chrome/Chromium binary found. Install Chrome or set $CHROME_BIN."
    )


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
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def resolve_template(cfg: dict, app_dir: Path) -> Path:
    """`template: generic` -> templates/generic.html (shared, committed);
    `template: template.html` / any *.html -> resolved against the app dir
    (app-local template, e.g. a brand-specific look)."""
    name = cfg.get("template", "generic")
    if name.endswith(".html"):
        path = (app_dir / name).resolve()
    else:
        path = TEMPLATES_DIR / f"{name}.html"
    if not path.exists():
        raise SystemExit(f"Template not found: {path}")
    return path


def find_screenshot(app_dir: Path, device: str, filename: str) -> Path | None:
    for cand in (
        app_dir / "screenshots" / device / filename,
        app_dir / "screenshots" / filename,
    ):
        if cand.exists():
            return cand
    return None


def build_vars(cfg: dict, item: dict, device: str, size: tuple[int, int],
               screenshot: Path, index: int, count: int) -> dict[str, str]:
    panel_pos = index / (count - 1) if count > 1 else 0.5
    variables: dict[str, str] = {}
    # style-level extras first, per-item extras override
    for source in (cfg.get("style") or {}, item):
        for key, value in source.items():
            if key in RESERVED_ITEM_KEYS or value is None:
                continue
            variables[key.upper()] = str(value)
    variables.update({
        "W": str(size[0]),
        "H": str(size[1]),
        "DEVICE": device,
        "APP_NAME": str(cfg.get("app", {}).get("name", "")),
        "ROOT": BASE_DIR.resolve().as_uri(),
        "SCREENSHOT_SRC": screenshot.resolve().as_uri(),
        "HEADLINE_HTML": rich_text(item.get("headline", "")),
        "SUBHEADLINE_HTML": rich_text(item.get("subheadline") or ""),
        "PANEL_POS": f"{panel_pos:.4f}",
        "PANEL_INDEX": str(index),
        "PANEL_COUNT": str(count),
    })
    return variables


def fill_template(template_html: str, variables: dict[str, str]) -> str:
    out = template_html
    for key, value in variables.items():
        out = out.replace("{{" + key + "}}", value)
    return LEFTOVER_RE.sub("", out)


def rasterize(chrome: str, html_path: Path, out_png: Path,
              size: tuple[int, int]) -> None:
    cmd = [
        chrome, "--headless", "--disable-gpu", "--hide-scrollbars",
        "--force-device-scale-factor=1",
        f"--screenshot={out_png.resolve()}",
        f"--window-size={size[0]},{size[1]}",
        html_path.resolve().as_uri(),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0 or not out_png.exists():
        print(result.stdout)
        print(result.stderr)
        raise SystemExit(f"Chrome rasterization failed for {out_png.name}")


def render_device(app: str, device: str, cfg: dict, chrome: str,
                  keep_html: bool) -> None:
    app_dir = APPS_DIR / app
    template = resolve_template(cfg, app_dir)
    template_html = template.read_text(encoding="utf-8")

    dev_cfg = cfg["devices"].get(device)
    if not dev_cfg:
        print(f"  [{device}] not configured, skipping")
        return
    size = tuple(dev_cfg["size"])

    items = [i for i in cfg["screenshots"] if i.get(device)]
    if not items:
        print(f"  [{device}] no screenshots configured, skipping")
        return

    out_dir = OUTPUT_DIR / app / device
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"  [{device}] {len(items)} panel(s) at {size[0]}x{size[1]}"
          f" (template: {template.name})")

    with tempfile.TemporaryDirectory(prefix="appstore-render-") as tmp:
        for i, item in enumerate(items):
            filename = item[device]
            screenshot = find_screenshot(app_dir, device, filename)
            if screenshot is None:
                print(f"    ⚠️  screenshot missing, skipped: {filename}")
                continue
            variables = build_vars(cfg, item, device, size, screenshot,
                                   i, len(items))
            page = fill_template(template_html, variables)

            html_dir = out_dir if keep_html else Path(tmp)
            html_path = html_dir / f"{Path(filename).stem}.render.html"
            html_path.write_text(page, encoding="utf-8")

            out_png = out_dir / filename
            rasterize(chrome, html_path, out_png, size)
            print(f"    ✓ {out_png.relative_to(BASE_DIR)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", required=True,
                        help="App name, matching a folder under apps/")
    parser.add_argument("--device", default="all",
                        choices=["iphone", "ipad", "all"])
    parser.add_argument("--keep-html", action="store_true",
                        help="keep the intermediate .render.html next to "
                             "each PNG (debugging)")
    args = parser.parse_args()

    cfg = load_config(args.app)
    chrome = find_chrome()
    devices = list(cfg["devices"]) if args.device == "all" else [args.device]

    print(f"▶ {args.app}")
    for device in devices:
        render_device(args.app, device, cfg, chrome, args.keep_html)
    print(f"\nDone. Output: {OUTPUT_DIR / args.app}")


if __name__ == "__main__":
    main()
