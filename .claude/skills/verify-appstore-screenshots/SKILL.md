---
name: verify-appstore-screenshots
description: Drives the real make commands of this repo (render, languages, backup, upload to App Store Connect) in a throw-away copy with the sample app and an App Store Connect in memory, and keeps the evidence. Use before a review, after changing render.py, store.py, scripts/app_store_connect.rb, the Makefile or templates/generic.html, or when asked to check that this tool really works.
---

# Verify appstore-screenshots

The surface is a command line: `make render`, `make backup` and `make upload`. The result is PNG files, messages, exit codes, and changes in App Store Connect. The last is replaced by a store in memory; the fastlane that talks to it is real.

`V` below is `.claude/skills/verify-appstore-screenshots/scripts/sandbox.py`, run from the repo root.

## Launch

```bash
D=$(.claude/skills/verify-appstore-screenshots/scripts/sandbox.py start)
```

It copies tracked and new files, never git-ignored ones, so no real app is inside. Ready means that `doctor` passes. Any number of sandboxes can exist at once.

Needs `uv`, a `chrome-headless-shell` (Playwright's is found, or set `CHROME_BIN`) and, for backup and upload, `make install-fastlane` once in the repo.

## Doctor

```bash
$V doctor $D
```

Read-only. It fails when the checkout has moved on since `start`: make a new sandbox then.

## Drive

```bash
$V run $D NAME -- make render APP=MyApp          # type the command as a user would
$V store $D confirm=false                        # change the store in memory
```

`run` uses the sandbox's HOME, prints the output and exits with the command's code. Edit files under `$D/tool` and `$D/home` freely; they are copies. Start with the [feature map](features/README.md).

## Evidence

- `$D/evidence/NAME.txt`: command, output, exit code. `NAME.store.json`: every change made in the store, and its content afterwards. `preview.html`: what the user is asked to confirm. Copy images there that prove something.
- Look at rendered images with the Read tool. An exit code does not show a broken headline.
- For "nothing was changed", check that `changes` in `NAME.store.json` is `[]`, not only the message.
- Report a path that was not driven as not driven. The store in memory cannot prove that Apple accepts an upload, a key or a size.

## Cleanup

```bash
$V stop $D
```

Removes the copy and keeps `$D/evidence`. Run it after a failed attempt too. Stop only processes that you started, by PID.

## Never

- Never run `make backup` or `make upload` outside a sandbox: with a key in place they reach the real store.
- Never open the Google Chrome app from a check, and never change HOME for it: the user sees an icon for every image, and macOS may offer to reset the keychain.
