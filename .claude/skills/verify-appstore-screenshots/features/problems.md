# Problems before rendering

With `languages`, an incomplete set stops the command before a browser starts, and every problem is listed at once with its language and image. Nothing falls back to English.

## Sub-features

- `problem-caption` names a missing captions file, id or key.
- `problem-capture` names a missing capture.
- `problem-locale` checks only the captions of the `LOCALE` that is rendered.
- `problem-browser` names a `CHROME_BIN` that does not exist and deletes nothing.
- `problem-upload` stops an upload before fastlane starts.

## How to get to it (user POV)

- `make render APP=MyApp` or `make upload APP=MyApp` with something missing.

## Driving it with sandbox.py

Preconditions: the baseline.

- **Two problems at once.** Delete the `screen2` entry from `$D/tool/apps/MyApp/captions/ja.yaml` and the file `$D/tool/apps/MyApp/screenshots/ipad/01_screen1.png`. `$V run $D problems -- make render APP=MyApp`. Exit is not 0, the output says `2 problem(s)`, and it names `ja: screen2` and `screen1: ipad capture missing`.
- **The same in an upload.** `$V run $D problems-upload -- make upload APP=MyApp`. Exit is not 0, the output ends with nothing changed, and there is no `problems-upload.store.json`.

- **One language of an unfinished set.** Restore the capture and keep `ja.yaml` broken. `$V run $D one-finished -- make render APP=MyApp LOCALE=en-US`. Exit 0 and four files. `LOCALE=ja` still names `ja: screen2`.
- **Missing browser.** `$V run $D no-browser -- env CHROME_BIN=/nowhere/chrome make render APP=MyApp LOCALE=en-US`. Exit is not 0, the output names the path, and the four files are still there.

## Gotchas

- A config without `languages` still only warns about a missing capture. That is intended.
