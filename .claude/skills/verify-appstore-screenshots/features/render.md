# Render

One capture set and one captions file per language become a PNG for every language, device and panel. A config without `languages` keeps its old output paths.

## Sub-features

- `render-all` renders every language and device.
- `render-one` renders one language or one device.
- `render-direction` sets Arabic right to left without mirroring the frame.
- `render-old` renders a config without `languages` as before, in the format of the capture's extension.

## How to get to it (user POV)

- `make render APP=MyApp`, with `DEVICE=iphone` or `LOCALE=ja`.
- `uv run render.py --app MyApp --locale ja --keep-html`.

## Driving it with sandbox.py

Preconditions: the baseline.

- **Everything.** `$V run $D render -- make render APP=MyApp`. Exit 0 and 12 files in `$D/tool/output/MyApp/<language>/<device>/`.
- **Look.** Read `ja/iphone/01_screen1.png` and `ar-SA/iphone/01_screen1.png`. Japanese has Japanese glyph forms, Arabic letters join and the lines run right to left, and the frame matches en-US.
- **One language.** `$V run $D one -- make render APP=MyApp LOCALE=ja DEVICE=ipad`. Exit 0 and two files are written.
- **Unknown language.** `$V run $D unknown -- make render APP=MyApp LOCALE=fr-FR`. Exit is not 0 and the output names `fr-FR`.
- **Old config.** `git show c1ac5aa:apps/MyApp/config.yaml > $D/tool/apps/MyApp/config.yaml`, then `$V run $D old -- make render APP=MyApp`. Exit 0 and files in `output/MyApp/iphone/` and `output/MyApp/ipad/`. With a capture and its config entry renamed to `.jpg`, `file` calls that output JPEG data.

## Gotchas

- Chrome versions differ by a few pixels. Compare bytes only between runs of the same browser, and expect the Chrome app to give one of two results for some images.
- `LANG` is a system variable; the option is `LOCALE`.
- A headline that is too long runs into the frame without a warning. Only looking shows it.
