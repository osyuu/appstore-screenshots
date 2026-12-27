# App Store Screenshot Renderer

A generic tool that turns raw app screenshots into polished App Store
marketing images. The look (background, device frame, typography) lives in
an **HTML/CSS template**; `render.py` fills it per panel and rasterizes it
with **headless Chrome** at the exact App Store canvas size.

Because templates are plain HTML/CSS, you design and preview in a browser —
no imaging code. Any app plugs in as a config folder under `apps/`.

```
raw screenshot ──► config.yaml (copy + style) ──► HTML template ──► Chrome ──► App Store PNG
```

---

## 1. Requirements & install

- **Python 3.9+** with **PyYAML** — the only Python dependency, declared
  inline in `render.py` (PEP 723). With **uv** there's nothing to install:

  ```bash
  # uv reads the inline dependency and resolves it on the fly:
  uv run render.py --app MyApp
  make render APP=MyApp PYTHON="uv run"             # same, via make

  # other interpreters (PyYAML must already be importable):
  make render APP=MyApp PYTHON=.venv/bin/python     # a venv you manage
  make render APP=MyApp                             # system python3 (default)
  make install          # = $(PYTHON) -m pip install -r requirements.txt
  ```

- **Google Chrome or Chromium** — auto-detected at
  `/Applications/Google Chrome.app/...`, `google-chrome`, `chromium`;
  override with the `CHROME_BIN` env var if yours lives elsewhere.
- macOS + Xcode command line tools only if you use `scripts/capture.sh`
  (it wraps `xcrun simctl`).

---

## 2. Quick start — a complete worked example

Everything below is copy-pasteable. `MyApp` already exists in the repo as
the tracked sample; substitute your own name everywhere.

### Step 1 — put raw screenshots in place

```
apps/MyApp/screenshots/
├── 01_screen1.png        ← shared by all devices (fallback)
├── 02_screen2.png
└── ipad/
    └── 01_screen1.png    ← optional iPad-specific override
```

Any portrait PNG works (e.g. 1206×2622 simulator captures). To capture
from a booted iOS Simulator — first navigate the app to the screen you
want, then:

```bash
scripts/capture.sh MyApp 01_screen1.png            # → apps/MyApp/screenshots/01_screen1.png
scripts/capture.sh MyApp 02_screen2.png booted     # explicit device arg ("booted" or a UDID)
```

> ⚠️ **Debug builds stamp a DEBUG ribbon** into the top-right corner of
> every frame (Flutter and others). Fine for previews; for real store
> submissions capture from a **release/profile** build. The renderer
> cannot remove it afterwards.

### Step 2 — write `apps/MyApp/config.yaml`

```yaml
app:
  name: "MyApp"

template: generic          # templates/generic.html (built-in look)

devices:
  iphone:
    size: [1284, 2778]     # 6.7" iPhone — App Store accepted
  ipad:
    size: [2048, 2732]     # 12.9" iPad Pro

style:                     # every key here reaches the template as {{UPPERCASED_KEY}}
  theme: light             # generic template: light | dark
  accent: "#3E63DD"        # generic template: any CSS color

screenshots:
  - id: screen1
    iphone: "01_screen1.png"     # filename under screenshots/ (per device)
    ipad: "01_screen1.png"       # omit a device key to skip that device
    headline: "Your [[headline]] here."
    subheadline: "Optional subheadline."

  - id: screen2
    iphone: "02_screen2.png"
    ipad: "02_screen2.png"
    headline: "Two lines\nwork [[too]]."
    subheadline: null            # subheadline is optional
```

Copy syntax (headline and subheadline):

| You write | You get |
|---|---|
| `[[word]]` | that span rendered in the accent color |
| `"line one\nline two"` | manual line break (double-quoted YAML string) |

### Step 3 — render

```bash
make render APP=MyApp                  # all configured devices
make render APP=MyApp DEVICE=iphone   # iPhone only → 1284×2778 PNGs
make render APP=MyApp DEVICE=ipad     # iPad only   → 2048×2732 PNGs

# equivalent direct calls (any Python 3.9+ with PyYAML):
python3 render.py --app MyApp --device all
uv run render.py --app MyApp --device iphone --keep-html
```

### Step 4 — collect output

```
output/MyApp/
├── iphone/
│   ├── 01_screen1.png    ← 1284×2778, ready for App Store Connect
│   └── 02_screen2.png
└── ipad/
    ├── 01_screen1.png    ← 2048×2732
    └── 02_screen2.png
```

`--keep-html` additionally writes each panel's intermediate
`*.render.html` next to the PNG — open it in a normal browser to inspect
or tweak the layout live.

---

## 3. Customization recipes

All copy-pasteable. The generic template needs **no edits** for recipes
A–D — they're pure config. Recipe E forks the template.

### A. Change the accent color / dark theme (config only)

```yaml
style:
  theme: dark            # flips background gradient + text colors
  accent: "#E4573D"      # headline [[marks]], accent bar, background halo
```

### B. One odd panel in a set (per-panel override)

Any `style:` key can be overridden per screenshot item:

```yaml
screenshots:
  - id: hero
    iphone: "01_hero.png"
    headline: "The [[hero]] shot."
    theme: dark            # this panel is dark; the rest follow style.theme
```

### C. iPhone ↔ iPad, other canvas sizes

Devices are entirely config-driven; the generic template's geometry is in
`vw`/`vh`, so other sizes need no CSS edits:

```yaml
devices:
  iphone:
    size: [1284, 2778]     # 6.7"  (also accepted: 1242×2688 for 6.5")
  ipad:
    size: [2048, 2732]     # 12.9" iPad Pro
```

- `iphone` panels draw a dynamic-island phone frame.
- `ipad` panels draw a uniform-bezel tablet frame with a fixed 4:3 screen.
  A portrait phone screenshot is **letterboxed onto a black stage,
  centered, never stretched**; a native tablet capture fills it exactly.
  Provide tablet-specific sources via `screenshots/ipad/<same-name>.png`.

### D. Change the copy only

Edit `headline` / `subheadline` per item and re-run `make render` —
nothing else to touch. Headlines auto-balance; prefer a manual `\n` when
you want to control the break point.

### E. Your own brand template (fork the generic look)

1. Copy the built-in template into your app folder:

   ```bash
   cp templates/generic.html apps/MyApp/template.html
   ```

2. Point the config at it:

   ```yaml
   template: template.html      # resolved relative to apps/MyApp/
   ```

3. Edit the CSS. Common edits, as snippets:

   **Brand background + glow behind the device**
   ```css
   .canvas { background: #101014; }                /* your brand base */
   .halo { position: absolute; inset: 0; background:
     radial-gradient(circle 78vw at calc(40% + var(--panel-pos) * 32%) 26%,
                     rgba(228,87,61,.18), transparent 70%); }
   .device { box-shadow: 0 0 4vh rgba(228,87,61,.30),   /* brand glow */
                         0 1.1vh 3.2vh rgba(0,0,0,.55); }
   ```
   (`--panel-pos` is 0..1 across the screenshot set — the glow drifts
   panel to panel so the set reads as one continuous scene.)

   **Custom font** — drop the file in `assets/fonts/` (gitignored; fonts
   stay local) and reference it through `{{ROOT}}`:
   ```css
   @font-face {
     font-family: "Brand Sans";
     src: url("{{ROOT}}/assets/fonts/BrandSans-Bold.ttf") format("truetype");
     font-weight: 700;
   }
   h1 { font-family: "Brand Sans", sans-serif; }
   ```

   **Left-aligned copy with an eyebrow line** — add a placeholder of your
   own; any config key is available uppercased:
   ```css
   .copy { left: 7.5vw; right: 7.5vw; text-align: left; }
   .eyebrow { font-size: 1.9vh; letter-spacing: .22em;
              text-transform: uppercase; color: #E4573D; }
   ```
   ```html
   <div class="eyebrow">{{EYEBROW}}</div>
   ```
   ```yaml
   style:
     eyebrow: "MYAPP ORIGINALS"
   ```

4. Render as usual: `make render APP=MyApp`.

---

## 4. Template contract (for template authors)

`render.py` substitutes these placeholders; unresolved ones are blanked,
so optional keys are safe:

| Placeholder | Value |
|---|---|
| `{{W}}` / `{{H}}` | canvas size in px |
| `{{DEVICE}}` | `iphone` \| `ipad` — put it on a root class and branch CSS on it |
| `{{APP_NAME}}` | from `app.name` |
| `{{ROOT}}` | `file://` URL of the repo root (for local assets/fonts) |
| `{{SCREENSHOT_SRC}}` | `file://` URL of the panel's raw screenshot |
| `{{HEADLINE_HTML}}` | headline; `[[word]]` → `<em>`, `\n` → `<br>` (style `em` for the accent) |
| `{{SUBHEADLINE_HTML}}` | subheadline, may be empty (pair with a `:empty { display:none }`) |
| `{{PANEL_POS}}` | 0..1 position of this panel in the set (background drift) |
| `{{PANEL_INDEX}}` / `{{PANEL_COUNT}}` | 0-based index of this panel / panels in the set (artwork that runs across panels) |
| `{{ANY_KEY}}` | any other `style:` / screenshot-item key, uppercased |

The Chrome window is exactly the canvas, so `100vw`/`100vh` = full canvas
and all geometry can be written in `vw`/`vh` (resolution-independent).

---

## 5. Repo model: what's tracked vs local

- **Tracked (generic):** engine (`render.py`), `templates/generic.html`,
  `scripts/capture.sh`, the `MyApp` sample config, this README.
- **Local only (gitignored):** every other `apps/<YourApp>/` folder —
  configs, screenshots, brand templates — plus `assets/fonts/` contents
  and all of `output/`. Real product assets never enter the repo; the
  ignore rules already cover them, so a new app needs no gitignore edits.

```
appstore-screenshots/
├── render.py             # engine: config + template → Chrome → PNG
├── templates/
│   └── generic.html      # built-in neutral template (light/dark × accent)
├── scripts/
│   └── capture.sh        # iOS Simulator capture helper
├── assets/fonts/         # local fonts (gitignored)
├── apps/
│   ├── MyApp/            # tracked sample
│   └── YourApp/          # your real app — automatically local-only
└── output/               # rendered PNGs (gitignored)
```

---

## 6. Gotchas

- **DEBUG ribbon**: debug-build captures carry a baked-in DEBUG banner —
  re-capture from a release/profile build for real submissions.
- **Chrome not found**: set `CHROME_BIN=/path/to/chrome`.
- **App Store sizes**: iPhone 6.7" `1284×2778`, iPhone 6.5" `1242×2688`,
  iPad Pro 12.9" `2048×2732`. The canvas is whatever `devices.*.size`
  says — the tool doesn't validate store rules.
- **A device renders nothing**: each screenshot item needs a filename
  under that device's key (`iphone:` / `ipad:`); items without it are
  skipped for that device, and a missing file logs a warning and skips.
- **YAML line breaks**: `\n` only works in **double-quoted** strings.
- **Layout debugging**: re-run with `--keep-html` and open the
  `*.render.html` beside the PNG in a browser.
