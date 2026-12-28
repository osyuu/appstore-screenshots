# Backup

Saves text and images of the live version to a new folder, so that an upload can be undone by hand. An incomplete download is never kept.

## Sub-features

- `backup-save` saves the live version.
- `backup-keep` never replaces an earlier backup.
- `backup-incomplete` refuses a download with missing images.

## How to get to it (user POV)

- `make backup APP=MyApp`.

## Driving it with sandbox.py

Preconditions: the baseline, and doctor reports that fastlane is installed.

- **Save.** `$V run $D backup -- make backup APP=MyApp`. Exit 0, and `$D/tool/apps/MyApp/backups/<time>/` holds `backup.json` with version 1.0, `metadata/en-US/` and four images in `screenshots/en-US/`. `backup.store.json` has no changes, and `ls -A $D/tool/staging` shows no `.backup-MyApp`.
- **Again.** Run it a second time as `backup2`. There are two folders.
- **Never released.** `$V store $D live=null`, then `$V run $D backup-first -- make backup APP=MyApp`. Exit 0 and `Saved the editable version 1.1`.
- **Lost images.** `$V store $D lost_images=1`, then `$V run $D backup-lost -- make backup APP=MyApp`. Exit is not 0, the output names language, image set and image, and no folder is added. Undo with `$V store $D lost_images=0`.

## Gotchas

- Images are text files in the store in memory. Only their number and place mean something.
