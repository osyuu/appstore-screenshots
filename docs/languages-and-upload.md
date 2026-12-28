# Languages and store upload

One set of English captures becomes a full set of store images in every language; one command per app uploads them. Submitting for review stays manual.

Status: built 2026-12-28 and tested without a key. No real upload has been run yet; section 8 lists what only that can show. This repo is public: real app names, captions and store text do not belong in this file. Work on real local apps is listed in the git-ignored `design/local-apps.md`.

Origin of decisions: **(user)** marks a choice the user made. Everything else is a proposal that may change if the requirement behind it still holds.

## 1. Config and captions
- The upload lives in this tool, captures are taken once in English, and the setup serves later iOS apps too. (user)
- `config.yaml` gains `languages: [en-US, ja, ...]`, using App Store Connect names. Captures, order, sizes and style stay there, once.
- With `languages`, all text lives in `apps/<App>/captions/<language>.yaml`, English included: a map from screenshot `id` to `headline`, `subheadline`, `badge` and any other text key a template uses. Text keys left in `config.yaml` are then an error, so that no text has two sources.
- Every language must have the same ids and the same keys per id. "No subheadline" is an explicit `null`. A missing file, id or key, or an unknown id, is an error that names the language and the image. Never fall back to English.
- Ids must be unique. Adding a language needs only captions and store text, no code.
- **A config without `languages` behaves exactly as before**: same command, same output paths, same bytes, and a missing capture is still only a warning.

## 2. Render
- `make render APP=X` renders all languages; `LOCALE=ja` renders one and checks only that language's captions file, so a new panel can be looked at before every translation exists. A key that only another file uses cannot be noticed then. Do not call the variable `LANG`: make imports it from the shell environment.
- Output: `output/<App>/<language>/<device>/`. For a config with languages, clear the folders about to be rendered first.
- Check all captions, captures and the browser before clearing a folder or starting Chrome, and list every problem at once. Any problem ends the command with a non-zero status.
- Panels may render in parallel with a bounded worker count. Output must be identical to a serial run.
- Templates get `{{LANG}}` and `{{DIR}}` (`rtl` for Arabic, Hebrew and Urdu, otherwise `ltr`); configs without languages get `en` and `ltr`. This applies to app-local templates too, and the README says how to adopt it.
- The device frame and the capture are never mirrored.
- The built-in template picks fonts by language. Japanese must use Japanese glyph forms. Arabic gets no letter-spacing, which breaks joined letters.

## 3. Check before upload
- `make upload` always renders again into a fresh staging folder. It never collects from `output/`.
- Staged images lie directly in the language folder as `NN_<device>.png`. `NN` is the position in the config, zero-padded.
- Compare every language and device with the config: missing, extra, wrong size, or more than 10 images per device. List all problems at once and stop.
- Two devices whose sizes belong to one App Store image set (such as 1284x2778 and 1242x2688) are an error that names both: deliver would mix their images and stop at ten. deliver says which set a size belongs to, so this is checked after rendering.
- Store text is copied into staging before the preview, so what was previewed is what is uploaded, also when a file is edited meanwhile.

## 4. Upload
Per-app settings in `config.yaml`:

```yaml
upload:
  app_id: com.example.MyApp      # bundle identifier
  metadata_path: ~/path/to/store # text, one folder per language, in the app's own repo
  skip_text:                     # optional, see "Store text"
    ar-SA: [promotional_text]
```

- `make upload APP=X`, with `ONLY=screenshots` or `ONLY=text`. Default: both. No CI.
- fastlane is pinned in a `Gemfile` and run with `bundle exec`.
- Pass these explicitly, because fastlane also reads each of them from `DELIVER_*` environment variables: `submit_for_review: false`, `skip_binary_upload: true`, `overwrite_screenshots: true` and `force: false`. This tool has no option to change them.
- Turn precheck off: it runs without a submission too, and its in-app purchase check fails with an API key.
- Never leave `phased_release` and `reset_ratings` at deliver's default. `false` deletes what was set up in the store.
- Ask for confirmation ourselves. deliver goes on after any answer when it cannot build its preview.
- Send 3 images at a time, not 10: with 10, a real upload got error 500 for single images. With 3, the next one finished. One run does not prove that the number was the cause.
- Wait 2 minutes, not 20, for an image that the server refuses **(user)**. deliver then sends only the missing ones again. Stop the upload when five images in a row, or all of a round, waited in vain: that is an outage, and five rounds of it would take hours.
- Never pass `app_version`: deliver would create or rename a version.
- API key: `~/.appstoreconnect/api_key.json` (fastlane's JSON format), shared by all apps. If it is missing, say where it should be. Never print it.
- One upload per app at a time, by a lock that the system releases when the process ends.

**Before the preview**, ask App Store Connect, save a copy of the version that will change (section 5), and print: that version, where its copy is, images that could not be saved, languages in the store that stay untouched, and the image sets that will be deleted. deliver deletes *every* device size of an uploaded language, not only the sizes sent.

**After deliver ends without an error**, read the version and the app information back and compare them with what was sent. deliver logs a failed image and goes on, takes an equal image in another language for the lost one, and can leave out text. So its exit code is no proof.
- Compare every text field that was sent, except for whitespace at line ends and around the text, and every image set of the uploaded languages: file names in order, and the checksum once Apple has published it.
- An image that Apple is still processing has arrived. A failed one, or one whose file never came, has not.
- `release_notes` are not expected for an app's first version, because deliver does not send them.
- App Store Connect can show changes late, so look again for up to a minute before reporting a difference.
- Only when nothing differs, say "Uploaded.". Otherwise name each language and field or image set, and give the command that repairs it. If reading back fails, say that the result could not be checked. Both end with a non-zero status.

### Store text
- Only `subtitle`, `description`, `keywords`, `promotional_text` and `release_notes` are staged. Category, URLs, app name, copyright and review contact details are never sent.
- A missing or empty file stops the command and is named. `skip_text` is the way out for a field that is empty in the store on purpose; without it such a field would block every upload.
- Check Apple's length limits (30, 4000, 100, 170, 4000 characters) before the upload.

### When something goes wrong
| Case | Result |
|---|---|
| Stopped halfway, Ctrl-C included | Say that the store may hold an incomplete set, and that the same command repairs it |
| No editable version | Stop at once and say that a new version must be created. Check this ourselves: deliver retries for many minutes |
| No editable version, but one in review or not released yet | Stop and name that version and its state. "Create a new version" would be the wrong advice |
| The version or the app information lacks a language of the config | Stop before anything changes and say to add it in App Store Connect with its app name **(user)**. Apple requires a name for a new language and deliver sends none, so it would stop halfway each time |
| deliver reports success but the store has something else | Name each difference, and say that the upload did not finish and that the same command repairs it. It can, because a new run deletes every image of its languages first |
| The result cannot be read back | Say so. Never claim success or that nothing was changed |
| Preview declined | Nothing is changed |
| Version is waiting for review | Stop. deliver takes it for editable and fails halfway |
| Started twice | The second run stops and says that one is running |

## 5. Backup
- `make backup APP=X` saves text and screenshots of the live version to `apps/<App>/backups/<timestamp>/`. An app that was never released uses its editable version.
- Write to a temporary name and rename when complete, so a broken backup never counts. Never overwrite an earlier one.
- Compare every text file and image with the store: deliver leaves out an image without an address and says nothing. An image that Apple has not finished has no address. It is listed as not saved and does not make the backup incomplete, or an upload that broke off could never be repaired.
- Record the version in the backup, with all its texts and the name, checksum and state of each image. The upload needs a complete backup of the version that is live now, and otherwise says to run `make backup`.
- The upload also saves the editable version by itself, to the same place and with the same check, after every check has passed and before the question. If that fails, it stops and nothing was changed. It makes no second copy when a complete one has exactly the same texts and images. So a never released app needs no `make backup` first: that rule is gone, because it accepted an old backup of a version that had changed since.
- A backup contains review contact details and possibly a demo password. Only its language folders may be copied into an app's repo.

## 6. What stays local
- Everything under `apps/` except the sample is ignored already, backups included. Staging and fastlane's own files (`Preview.html`, `report.xml`) must be ignored too.
- The sample app gets English, Japanese and Arabic captions and made-up upload settings.
- The README covers: setup, the key's place, backup, first run, adding a language, how to remove fastlane, and that the user should back up `apps/`, because git cannot restore it.

## 7. Done when
- The sample renders in three languages from one capture set, and the images were looked at.
- An existing config without languages gives byte-identical images.
- Removing one capture or one caption stops `make upload` before fastlane starts.
- `git status` shows no real config, caption, capture or upload setting.
- Everything that needs no key is tested, with fastlane replaced by a stand-in. A real upload is run by the user only.

## 8. Open until the first real run
From the deliver 2.243.0 source, not from a run: 1284x2778 is accepted, images are sorted naturally by file name, and empty text is skipped. Still unknown: whether it runs outside an Xcode project in practice, and the lowest role that works for the key. Also unknown: whether Apple changes sent text in more than whitespace, and whether everything can be read back within the minute that we wait. Either would give a false "did not finish".

## 9. Known issues
- If only the app information lacks a language, the message still says that the version lacks it. A text upload also stops then when every subtitle is under `skip_text`. Apple refuses to submit such a version anyway.
- If one of the looks after an upload fails, the command ends with "could not be checked" and does not look again. The upload itself is not affected.
- Rare but severe: `kill -INT` or `kill -HUP` sent to the `store.py` process alone, not from a terminal, does not reach fastlane. It is killed 15 seconds later, possibly halfway through an upload. Running the same command again repairs the store.
- `LOCALE` and `DEVICE` have no effect on `make upload`. The plan shows the full set.
- An app folder with `[ ]` in its name sends nothing, because deliver reads the path as a pattern. The upload then reports that it did not finish, and running it again does not help. Rename the folder.
- A capture that is cut off after its header renders as a black screen.
- A text key of your own under `style:` or on an item is only noticed when a captions file uses the same key.
- Wrong types in `config.yaml` (`app:` empty, `template: 5`) print a traceback before anything is changed.
- `style: {lang:, dir:}` in an old config is replaced by the engine's own values.
- A headline that is too long overlaps the device without a warning. Only looking at the images shows it.
- A browser helper that starts at the moment of a stop is killed too, but the test for it catches a relapse only in a few percent of runs.

Not in scope: taking captures, other app languages inside captures, CI, submitting, prices, Android.
