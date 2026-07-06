# App Store Screenshot Renderer

Generates App Store marketing screenshots from raw app captures: an HTML
template (background, device frame, typography) is filled per panel and
rasterized with **headless Chrome** at the exact App Store canvas size.

Designing the look in HTML/CSS means gradients, glows, frames and text
layout are authored and previewed in a browser — no imaging code.

## Requirements

- Python 3.9+
- PyYAML (see `requirements.txt`)
- Google Chrome or Chromium (auto-detected; override with `CHROME_BIN`)

```
make install
```

## Usage

```
make render APP=MyApp
make render APP=MyApp DEVICE=iphone
make render APP=MyApp DEVICE=ipad
```

Or directly:

```
.venv/bin/python render.py --app MyApp [--device iphone|ipad|all] [--keep-html]
```

Output is written to `output/<AppName>/iphone/` and `output/<AppName>/ipad/`.
`--keep-html` keeps each panel's intermediate `.render.html` next to the PNG
for debugging in a browser.

## Capturing raw screenshots

`scripts/capture.sh` wraps `xcrun simctl io booted screenshot` to save the
current iOS Simulator frame straight into an app's `screenshots/` folder:

```
scripts/capture.sh MyApp 01_screen1.png
```

Navigate the simulator to the screen you want first. For real store
submissions capture from a **release** build (debug builds stamp a DEBUG
ribbon into the frame — see the script header).

## Adding a new app

1. Create the app directory and place source screenshots:

```
apps/
└── MyApp/
    ├── config.yaml
    └── screenshots/
        ├── 01_screen1.png
        └── 02_screen2.png
```

Screenshots are shared across devices by default. If a device needs
different source images, place them in a subdirectory
(`screenshots/ipad/01_screen1.png` overrides for iPad).

2. Write `config.yaml` (copy `apps/MyApp/config.yaml` as a template):

```yaml
app:
  name: "MyApp"

template: generic        # templates/generic.html; or a per-app "*.html"
                         # path resolved against the app dir

devices:
  iphone:
    size: [1284, 2778]
  ipad:
    size: [2048, 2732]

style:                   # passed to the template as {{UPPERCASED_KEY}}
  theme: light           # generic: light | dark
  accent: "#3E63DD"      # generic: accent color

screenshots:
  - id: screen1
    iphone: "01_screen1.png"
    ipad: "01_screen1.png"
    headline: "Your [[headline]] here."   # [[..]] renders in accent color
    subheadline: "Optional subheadline."
```

3. `make render APP=MyApp`.

## Templates

- `templates/generic.html` — the built-in neutral look: gradient
  background, soft accent halo, device frame (dynamic island on iPhone,
  uniform-bezel frame on iPad), centered headline/subheadline. Light and
  dark themes, one accent parameter.
- **Per-app templates**: set `template: template.html` in the config and
  put that file in the app dir for a fully custom brand look. App dirs
  other than the sample are gitignored, so brand templates stay local.

Template contract (placeholders substituted by `render.py`):

| Placeholder | Value |
|---|---|
| `{{W}}` / `{{H}}` | canvas size in px |
| `{{DEVICE}}` | `iphone` \| `ipad` (use as a CSS class) |
| `{{APP_NAME}}` | from `app.name` |
| `{{ROOT}}` | `file://` URL of the repo root (for local assets/fonts) |
| `{{SCREENSHOT_SRC}}` | `file://` URL of the raw screenshot |
| `{{HEADLINE_HTML}}` | headline; `[[word]]` → `<em>`, `\n` → `<br>` |
| `{{SUBHEADLINE_HTML}}` | subheadline (may be empty) |
| `{{PANEL_POS}}` | 0..1 position of the panel in the set (for drift) |
| `{{ANY_KEY}}` | any other `style:`/screenshot-item key, uppercased |

Unresolved placeholders are blanked, so templates can use optional keys.

## App Store dimensions

| Device | Size |
|--------|------|
| iPhone (6.7") | 1284 x 2778 |
| iPhone (6.5") | 1242 x 2688 |
| iPad Pro 12.9" | 2048 x 2732 |

The canvas size is entirely config-driven (`devices.*.size`); the generic
template's geometry is in `vw`/`vh`, so other sizes work without edits.

## Project structure

```
appstore-screenshots/
├── render.py            # engine: config + template -> Chrome -> PNG
├── templates/
│   └── generic.html     # built-in neutral template
├── scripts/
│   └── capture.sh       # simulator capture helper
├── requirements.txt
├── Makefile
└── apps/
    └── YourApp/         # only the MyApp sample is tracked
        ├── config.yaml
        └── screenshots/
```
