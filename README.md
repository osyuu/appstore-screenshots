# App Store Screenshot Renderer

A generic tool that turns raw app screenshots into polished App Store
marketing images. The look (background, device frame, typography) lives in
an **HTML/CSS template**; `render.py` fills it per panel and rasterizes it
with **headless Chrome** at the exact App Store canvas size.

Because templates are plain HTML/CSS, you design and preview in a browser —
no imaging code. Any app plugs in as a config folder under `apps/`.

One set of captures can give a full set of images in every language, and
one command uploads them with the store text. Submitting for review stays
manual.

```
raw screenshot ──► config.yaml (style) + captions/ (text) ──► HTML template ──► Chrome ──► App Store PNG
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
  On macOS each image can flash a Chrome icon in the Dock. To avoid that,
  point `CHROME_BIN` at `chrome-headless-shell`, a build without windows
  (`npx @puppeteer/browsers install chrome-headless-shell@stable` prints
  its path). Another browser version can change a few pixels, so use one
  browser for a whole set.
- **Ruby 3** with Bundler, only for backup and upload (see section 5).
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

languages: [en-US, ja, ar-SA]   # App Store Connect names

style:                     # every key here reaches the template as {{UPPERCASED_KEY}}
  theme: light             # generic template: light | dark
  accent: "#3E63DD"        # generic template: any CSS color

screenshots:
  - id: screen1                  # links the panel to its captions
    iphone: "01_screen1.png"     # filename under screenshots/ (per device)
    ipad: "01_screen1.png"       # omit a device key to skip that device

  - id: screen2
    iphone: "02_screen2.png"
    ipad: "02_screen2.png"
```

Put the text in one file per language, such as
`apps/MyApp/captions/en-US.yaml`:

```yaml
screen1:
  headline: "Your [[headline]] here."
  subheadline: "Optional subheadline."

screen2:
  headline: "Two lines\nwork [[too]]."
  subheadline: null              # null means "none"
```

For an app in one language you can leave out `languages` and `captions/`.
Then write `headline` and `subheadline` in each `screenshots:` item, and the
images go to `output/MyApp/<device>/`.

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
make render APP=MyApp LOCALE=ja       # one language

# equivalent direct calls (any Python 3.9+ with PyYAML):
python3 render.py --app MyApp --device all
uv run render.py --app MyApp --device iphone --keep-html
```

### Step 4 — collect output

```
output/MyApp/
├── en-US/
│   ├── iphone/
│   │   ├── 01_screen1.png    ← 1284×2778, ready for App Store Connect
│   │   └── 02_screen2.png
│   └── ipad/
│       ├── 01_screen1.png    ← 2048×2732
│       └── 02_screen2.png
├── ja/ ...
└── ar-SA/ ...
```

With `languages`, a render first deletes the folders it is about to fill.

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

Edit `headline` / `subheadline` in `captions/<language>.yaml` and re-run
`make render` — nothing else to touch. Headlines auto-balance; prefer a manual `\n` when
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
     eyebrow: "MYAPP ORIGINALS"    # with `languages`, put it in captions/ instead
   ```

4. Render as usual: `make render APP=MyApp`.

---

## 4. Languages

### Add a language

1. Add its App Store Connect name to `languages` in `config.yaml`, for
   example `fr-FR`. Write Norwegian as `"no"`, in quotes.
2. Copy `captions/en-US.yaml` to `captions/fr-FR.yaml` and translate it.
3. If you upload store text, add the folder `fr-FR/` at `metadata_path`.
4. Run `make render APP=MyApp LOCALE=fr-FR` and look at the images. The tool
   does not notice a headline that is too long for its place.

Every language needs the same ids and the same keys. A missing file, id, key
or capture stops the command before Chrome starts, and all problems are
listed at once. Nothing falls back to English. With `LOCALE`, only that
language's captions file is checked, so you can look at a new panel in English
before the translations exist. `make upload` always checks every language.

All text belongs in the captions, `badge` and keys of your own included.
`headline`, `subheadline` and `badge` in `config.yaml` are an error, because the
text would have two sources. A key of your own there is an error only if a
captions file uses it too. Otherwise its text appears in every language.

Keys other than `headline` and `subheadline` reach the template as raw HTML, so
write `&amp;` for `&` there.

### Use languages in your own template

The built-in template is ready. In a template of your own:

1. Write `<html lang="{{LANG}}">`.
2. Put `dir="{{DIR}}"` on the element that holds the text, not on the page.
   Otherwise the device can end up on the other side.
3. Name a font per language. Chinese and Japanese share code points but not
   shapes, and the first font that has the character wins:

   ```css
   .canvas:lang(ja) { font-family: -apple-system, "Hiragino Sans", sans-serif; }
   .canvas:lang(zh-Hans) { font-family: -apple-system, "PingFang SC", sans-serif; }
   ```

4. Turn `letter-spacing` off for Arabic, because it pulls joined letters
   apart: `h1:lang(ar) { letter-spacing: 0; }`

---

## 5. Back up and upload

`make upload` sends images and store text to the version that you are
preparing in App Store Connect. It never submits the version for review.

### Set up once

1. Install fastlane into this folder. You need Ruby 3 with Bundler. The Ruby
   that comes with macOS is too old.

   ```bash
   make install-fastlane
   ```

2. In App Store Connect, open **Users and Access**, then **Integrations**,
   and create a team key for the App Store Connect API. The lowest role that
   works is not known yet, so start with App Manager. You can download the
   `.p8` file only once.

3. Save the key as `~/.appstoreconnect/api_key.json`. All apps share it.
   Replace the two IDs and the path in this command:

   ```bash
   mkdir -p ~/.appstoreconnect && (umask 077 && python3 -c '
   import json, sys
   key_id, issuer_id, p8 = sys.argv[1:]
   print(json.dumps({"key_id": key_id, "issuer_id": issuer_id, "key": open(p8).read()}))
   ' KEY_ID ISSUER_ID ~/Downloads/AuthKey_KEY_ID.p8 > ~/.appstoreconnect/api_key.json)
   ```

4. Add the upload settings to the app's `config.yaml`:

   ```yaml
   upload:
     app_id: com.example.MyApp      # bundle identifier
     metadata_path: ~/path/to/store # store text, one folder per language
     skip_text:                     # optional: fields that stay as they are
       ar-SA: [promotional_text]
   ```

`metadata_path` holds one folder per language, with these files:

| File | Limit in characters |
|---|---|
| `subtitle.txt` | 30 |
| `description.txt` | 4000 |
| `keywords.txt` | 100 |
| `promotional_text.txt` | 170 |
| `release_notes.txt` | 4000 |

No other text is ever sent. App name, URLs, category, copyright and review
contact stay as they are in the store. A missing or empty file stops the
upload. If a field is empty on purpose, list it under `skip_text`.

### First run

1. Save what the store has now. This is optional, but an upload replaces the
   images and text in the store, and nothing else keeps a copy of them:

   ```bash
   make backup APP=MyApp
   ```

   This saves the live version to `apps/MyApp/backups/<timestamp>/`. An app
   that was never released has none, so its editable version is saved. To start your store
   text from it, copy language folders from its `metadata/` to
   `metadata_path`. Copy nothing else into a repo, because
   `review_information/` can hold contact details and a demo password.

2. In App Store Connect, create the new version if there is none. Add every
   language of your config that it lacks, with its app name. Each language
   needs this only once per app.

3. Upload:

   ```bash
   make upload APP=MyApp                    # images and text
   make upload APP=MyApp ONLY=screenshots
   make upload APP=MyApp ONLY=text
   ```

   The command renders every image again and checks the set. It then prints
   what will change and opens a preview in the browser. Nothing is changed
   until you answer `y`.

   Afterwards it reads the version back and compares it with what was sent.
   "Uploaded." means that App Store Connect has all of it. App Store Connect
   can show changes late, so this may take a minute.

4. Look at the version in App Store Connect, and submit it there.

An upload replaces **every** image size of each language it sends, also sizes
that your config does not have. The list before the preview names them.
Languages that are not in your config stay untouched.

An upload makes no backup. Your captions, captures and text files are the
source of what it sends. Text or images that you changed by hand in the version
you are preparing are lost when an upload replaces them, and `make backup` does
not save them while the app has a live version. So make such changes in your
files.

### If something goes wrong

| What you see | What to do |
|---|---|
| "The upload did not finish" | Run the same command again. It replaces the incomplete set. If the same difference comes back, look at that field or image in App Store Connect. |
| "App Store Connect kept failing" | Apple's server has a problem. Wait a while, then run the same command again. Look at <https://developer.apple.com/system-status/>. Do not submit before you see "Uploaded.". |
| "the result could not be checked" | Look at the version in App Store Connect, or run the same command again. |
| "Nothing was changed" | Fix what is listed and run it again. |
| "no version that can be edited" | Create a new version in App Store Connect. |
| "is in the state ... and cannot be edited" | Take that version out of review, or finish its release. |
| "belong to one image set" | Two devices in `config.yaml` have sizes that Apple treats as one, such as 1284×2778 and 1242×2688. Keep one. |
| "is not in version ... yet" | Add the language to that version in App Store Connect and enter its app name. The tool never adds a language, because Apple wants a name for it. |
| "is already running" | Another backup or upload of this app is running. |

### Remove fastlane

Delete `vendor/`. Rendering does not need it. Delete
`~/.appstoreconnect/api_key.json` and revoke the key in App Store Connect if
you no longer use it.

---

## 6. Template contract (for template authors)

`render.py` substitutes these placeholders; unresolved ones are blanked,
so optional keys are safe:

| Placeholder | Value |
|---|---|
| `{{W}}` / `{{H}}` | canvas size in px |
| `{{DEVICE}}` | `iphone` \| `ipad` — put it on a root class and branch CSS on it |
| `{{LANG}}` / `{{DIR}}` | language of the text, and `rtl` (Arabic, Hebrew, Urdu) or `ltr`; without `languages` always `en` and `ltr` |
| `{{APP_NAME}}` | from `app.name` |
| `{{ROOT}}` | `file://` URL of the repo root (for local assets/fonts) |
| `{{SCREENSHOT_SRC}}` | `file://` URL of the panel's raw screenshot |
| `{{HEADLINE_HTML}}` | headline; `[[word]]` → `<em>`, `\n` → `<br>` (style `em` for the accent) |
| `{{SUBHEADLINE_HTML}}` | subheadline, may be empty (pair with a `:empty { display:none }`) |
| `{{PANEL_POS}}` | 0..1 position of this panel in the set (background drift) |
| `{{PANEL_INDEX}}` / `{{PANEL_COUNT}}` | 0-based index of this panel / panels in the set (artwork that runs across panels) |
| `{{ANY_KEY}}` | any other `style:`, screenshot-item or captions key, uppercased |

The Chrome window is exactly the canvas, so `100vw`/`100vh` = full canvas
and all geometry can be written in `vw`/`vh` (resolution-independent).

---

## 7. Repo model: what's tracked vs local

- **Tracked (generic):** engine (`render.py`), `store.py`,
  `templates/generic.html`, `scripts/`, `tests/`, the `MyApp` sample,
  this README.
- **Local only (gitignored):** every other `apps/<YourApp>/` folder —
  configs, captions, screenshots, brand templates, backups — plus
  `assets/fonts/` contents, `vendor/`, `staging/` and all of `output/`. Real product assets never enter the repo; the
  ignore rules already cover them, so a new app needs no gitignore edits.

> ⚠️ **Back up `apps/` yourself.** Git ignores your apps, so it cannot
> restore a config, a caption or a store backup that you delete.

```
appstore-screenshots/
├── render.py             # engine: config + captions + template → Chrome → PNG
├── store.py              # backup and upload: checks, staging, messages
├── Gemfile               # the fastlane version that store.py uses
├── templates/
│   └── generic.html      # built-in neutral template (light/dark × accent)
├── scripts/
│   ├── capture.sh        # iOS Simulator capture helper
│   └── app_store_connect.rb   # talks to App Store Connect through fastlane
├── tests/                # make test
├── assets/fonts/         # local fonts (gitignored)
├── apps/
│   ├── MyApp/            # tracked sample
│   └── YourApp/          # your real app — automatically local-only
├── staging/              # what the last upload sent (gitignored)
└── output/               # rendered PNGs (gitignored)
```

---

## 8. Tests

`make test` needs no key and never contacts Apple. Tests that look at real
images use `CHROME_BIN`, or a `chrome-headless-shell` from Playwright or
Puppeteer. Without one they are skipped. Set `TEST_WITH_CHROME_APP=1` to use
the Chrome app instead. Tests that run the real fastlane against a store in
memory are skipped until you run `make install-fastlane`.

---

## 9. Gotchas

- **DEBUG ribbon**: debug-build captures carry a baked-in DEBUG banner —
  re-capture from a release/profile build for real submissions.
- **Chrome not found**: set `CHROME_BIN=/path/to/chrome`. The path of
  Playwright's browser holds a version number, so an update changes it.
- **App Store sizes**: iPhone 6.7" `1284×2778`, iPhone 6.5" `1242×2688`,
  iPad Pro 12.9" `2048×2732`. The canvas is whatever `devices.*.size`
  says. Only `make upload` checks it against the App Store.
- **A device renders nothing**: each screenshot item needs a filename
  under that device's key (`iphone:` / `ipad:`); items without it are
  skipped for that device. Without `languages`, a missing file logs a
  warning and skips. With `languages`, it stops the command.
- **YAML line breaks**: `\n` only works in **double-quoted** strings.
- **Layout debugging**: re-run with `--keep-html` and open the
  `*.render.html` beside the PNG in a browser.
