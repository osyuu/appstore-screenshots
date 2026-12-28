# Upload

Renders again, checks the set, saves a copy of the editable version, shows what will change, asks, replaces text and images, and reads the result back. It never submits for review.

## Sub-features

- `upload-all` sends text and images; `ONLY=text` or `ONLY=screenshots` sends one kind.
- `upload-decline` changes nothing.
- `upload-needs-backup` refuses without a backup of the live version.
- `upload-copy` saves the version that will change, once per content, and names what it cannot save.
- `upload-check` says "Uploaded." only when the store has everything that was sent.
- `upload-sets` refuses two devices of one App Store image set.
- `upload-no-version` stops when no version can be edited, and names one that is in review.
- `upload-others` leaves languages outside the config alone, order and unfinished images included.
- `upload-halfway` says that the store may be incomplete and how to repair it.

## How to get to it (user POV)

- `make upload APP=MyApp`, then answer the question after the preview opens.

## Driving it with sandbox.py

Preconditions: the baseline, and doctor reports that fastlane is installed.

- **No backup.** `$V run $D no-backup -- make upload APP=MyApp`. Exit is not 0 and the output says to run `make backup APP=MyApp`. Then make one: `$V run $D backup -- make backup APP=MyApp`.
- **Missing language.** Remove `ja` from the editable version's `languages` in `$D/home/store.json`, then `$V run $D no-language -- make upload APP=MyApp`. Exit is not 0, the output says to add ja with its app name, and `changes` is `[]`. Put `"ja": {}` back.
- **Decline.** `$V store $D confirm=false`, then `$V run $D decline -- make upload APP=MyApp`. The plan names version 1.1, leaves de-DE untouched, and gives the folder of the copy. Its `backup.json` has `"kind": "editable"`. Exit is not 0, `Nothing was changed`, and `changes` in `decline.store.json` is `[]`. Undo with `confirm=true`. The next upload names the same folder.
- **Fail halfway.** `$V store $D 'fail_on="upload image"'`, then `$V run $D halfway -- make upload APP=MyApp`. Exit is not 0, and the output says `incomplete set` and gives the command to run again. Undo with `fail_on=null`.
- **Repair.** `$V run $D repair -- make upload APP=MyApp`. Exit 0 and `Uploaded.`. The store kept what the broken run left behind, so this is the repair, and `apps/MyApp/backups/` has one more copy.
- **Upload.** `$V run $D upload -- make upload APP=MyApp`. Exit 0. In `upload.store.json` each of the three languages has `01_iphone.png`, `02_iphone.png` and the iPad pair in that order, de-DE keeps its images as `old1.png`, `old0.png` (sorted by hand, so not by name), and no change is a submission, a version or a category.
- **Lost image that another language has too.** Copy `captions/en-US.yaml` over `captions/ja.yaml`, write `en` in place of `{{LANG}}` in `$D/tool/templates/generic.html`, and `$V store $D 'lose_image=["ja", "01_ipad.png"]'`. `$V run $D twin -- make upload APP=MyApp`. deliver ends without an error, but exit is not 0, there is no `Uploaded.`, and the output names `ja: image set APP_IPAD_PRO_3GEN_129`. With `lose_image=null` the same command ends with `Uploaded.`.
- **Two devices of one set.** Add a device `other` with size `[1242, 2688]` to the config, with a capture on one item. `$V run $D sets -- make upload APP=MyApp`. Exit is not 0, the output names `iphone and other`, and nothing was changed.
- **Unfinished image in another language.** `$V store $D 'broken_images="de-DE"'`, then `$V run $D others -- make upload APP=MyApp`. Exit 0, and no entry of `changes` in `others.store.json` names de-DE. Undo with `broken_images=null`.
- **No editable version.** `$V store $D editable=null`, then `$V run $D no-version -- make upload APP=MyApp ONLY=text`. Exit is not 0 at once, and the output says to create a new version.
- **Version in review.** `$V store $D 'other=[{"id": "r", "version": "1.1", "state": "IN_REVIEW", "languages": {}}]'`, then `$V run $D review -- make upload APP=MyApp ONLY=text`. Exit is not 0 and the output names version 1.1 and `IN_REVIEW`.

## Gotchas

- The answer to the question comes from `confirm` in the store, because a sandbox has no terminal. The real question needs a real terminal; say so when it was not driven.
- The store keeps its content between runs. It starts afresh when `live`, `editable`, `other` or `broken_images` in store.json changes.
- `fail_on` breaks the first change of that kind, and deliver retries images five times before it gives up.
- `reorder images` in `changes` is fine for the three uploaded languages: images are sent in parallel and deliver sorts them afterwards.
- Two uploads of one app at a time are refused; two sandboxes do not share that lock.
