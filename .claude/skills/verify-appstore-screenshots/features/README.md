# Verification map

The maintained source for checking what a user of this tool can observe. Read the matching file before driving.

## Baseline preconditions

- A fresh sandbox `$D` from `$V start`, and `$V doctor $D` without FAIL.
- `apps/MyApp` has two panels, two devices and the languages en-US, ja and ar-SA.
- The store holds live version 1.0 and editable version 1.1, both with en-US and de-DE and two images per device. Version 1.1 also has ja and ar-SA, without images. It keeps what an upload changed.
- Store text for the three languages is in `$D/home/texts`.

## Driving conventions

- Every command goes through `$V run $D NAME -- ...`, with a new NAME for each.
- Undo an edit before the next journey, or start a new sandbox.
- A journey that expects a stop needs a non-zero exit code *and* the message.

## Feature entry contract

One H1 with a paragraph, then the H2 sections `Sub-features`, `How to get to it (user POV)`, `Driving it with sandbox.py` and `Gotchas`.

## Features

- [Render](./render.md): images for every language and device, one language, old configs.
- [Problems before rendering](./problems.md): missing captions and captures.
- [Backup](./backup.md): saving the live store version.
- [Upload](./upload.md): plan, confirmation, replacing text and images, every way to stop.
