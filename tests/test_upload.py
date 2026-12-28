import fcntl
import hashlib
import json
import os
import shutil
import signal
import unittest

from support import StoreTest

FIELDS = ("subtitle", "description", "keywords", "promotional_text",
          "release_notes")
# scripts/app_store_connect.rb fixes these itself.
FIXED = {
    "DELIVER_SUBMIT_FOR_REVIEW": "true", "DELIVER_FORCE": "true",
    "DELIVER_SKIP_BINARY_UPLOAD": "false", "DELIVER_APP_VERSION": "9.9",
    "DELIVER_OVERWRITE_SCREENSHOTS": "false", "DELIVER_EDIT_LIVE": "true",
    "DELIVER_RUN_PRECHECK_BEFORE_SUBMIT": "true",
    "DELIVER_REJECT_IF_POSSIBLE": "true", "DELIVER_METADATA_PATH": "/nowhere",
}
# These are stopped by store.py, which does not pass them on.
DANGEROUS = {
    **FIXED, "DELIVER_AUTOMATIC_RELEASE": "true", "DELIVER_COPYRIGHT": "x",
    "DELIVER_PHASED_RELEASE": "false", "DELIVER_PRIMARY_CATEGORY": "GAMES",
    "DELIVER_PRICE": "9.99", "DELIVER_IPA_PATH": "/nowhere.ipa",
}


class UploadTest(StoreTest):
    def setUp(self):
        super().setUp()
        self.texts = self.home / "texts"
        for language in ("en-US", "ja", "ar-SA"):
            (self.texts / language).mkdir(parents=True)
            for field in FIELDS:
                self.text(language, field).write_text(f"{language} new {field}\n")
        self.assertWorks(self.make("backup", APP="Demo"))
        (self.home / "calls.json").unlink()

    def text(self, language, field):
        return self.texts / language / f"{field}.txt"

    def upload(self, **variables):
        return self.make("upload", APP="Demo", **variables)

    def assertNeverStarted(self, result, *texts):
        """Stopped before fastlane was run at all."""
        self.assertStops(result, *texts, "Nothing was changed")
        self.assertEqual(self.calls(), [])

    def assertNotDelivered(self, result, *texts):
        """Stopped after asking the store, before the preview."""
        self.assertStops(result, *texts, "Nothing was changed")
        self.assertEqual(self.calls("deliver"), [])


class Works(UploadTest):
    def test_staged_files_and_plan(self):
        (self.root / "output/Demo/ja/iphone").mkdir(parents=True)
        (self.root / "output/Demo/ja/iphone/one.png").write_bytes(b"stale")
        (self.texts / "en-US/name.txt").write_text("Other name")
        (self.texts / "review_information").mkdir()
        (self.texts / "review_information/demo_password.txt").write_text("x")
        (self.texts / "copyright.txt").write_text("x")
        result = self.upload()
        self.assertWorks(result)
        for line in ("Version that will change: 1.1 (PREPARE_FOR_SUBMISSION)",
                     "stay untouched: de-DE",
                     "en-US: APP_IPHONE_65 (2), APP_IPAD_97 (1)",
                     "ja: 2 ipad, 2 iphone", "Nothing was submitted"):
            self.assertIn(line, result.stdout)
        languages = ("en-US", "ja", "ar-SA")
        self.assertEqual(self.files("staging/Demo/screenshots"), sorted(
            f"{language}/{n}_{device}.png" for language in languages
            for n in ("01", "02") for device in ("iphone", "ipad")))
        self.assertEqual(self.files("staging/Demo/metadata"), sorted(
            f"{language}/{field}.txt" for language in languages
            for field in FIELDS))
        self.assertIn(b"one <em>ja</em>", (
            self.root / "staging/Demo/screenshots/ja/01_iphone.png").read_bytes())
        self.assertFalse(list(self.root.glob("Preview.html")))

    def test_only_one_kind(self):
        self.save_store(editable=self.version(
            "1.1", "e", "PREPARE_FOR_SUBMISSION", ("en-US", "ja", "ar-SA")))
        shutil.move(str(self.texts), str(self.home / "elsewhere"))
        self.assertWorks(self.upload(ONLY="screenshots"))
        request = self.calls("deliver")[-1]["request"]
        self.assertEqual((request["images"], request["text"]), (True, False))
        self.assertEqual(self.files("staging/Demo/metadata"), [])

        shutil.move(str(self.home / "elsewhere"), str(self.texts))
        shutil.rmtree(self.app / "screenshots")
        self.assertWorks(self.upload(ONLY="text"))
        request = self.calls("deliver")[-1]["request"]
        self.assertEqual((request["images"], request["text"]), (False, True))
        self.assertEqual(self.files("staging/Demo/screenshots"), [])

        self.assertStops(self.upload(ONLY="pictures"), "ONLY=pictures")

    def test_skip_text_leaves_a_field_out(self):
        self.config["upload"]["skip_text"] = {"ar-SA": ["promotional_text"]}
        self.save()
        self.text("ar-SA", "promotional_text").write_text("")
        self.assertWorks(self.upload())
        staged = self.files("staging/Demo/metadata")
        self.assertNotIn("ar-SA/promotional_text.txt", staged)
        self.assertIn("ja/promotional_text.txt", staged)

    def test_fastlane_sees_no_dangerous_variable(self):
        self.env.update(DANGEROUS, SPACESHIP_CONNECT_API_KEY="x", FL_X="y",
                        APP_STORE_CONNECT_API_KEY="z", RUBYOPT="-W0")
        self.assertWorks(self.upload())
        for call in self.calls():
            for name in call["env"]:
                self.assertFalse(
                    name.startswith(("DELIVER_", "SPACESHIP_", "FL_",
                                     "APP_STORE_CONNECT", "RUBYOPT")), name)


class StopsBeforeFastlane(UploadTest):
    def test_all_problems_at_once(self):
        (self.app / "screenshots/iphone/one.png").unlink()
        del self.captions["ja"]["two"]
        self.save()
        self.text("ar-SA", "keywords").unlink()
        self.key.unlink()
        self.assertNeverStarted(
            self.upload(), "4 problem(s)", "one: iphone capture missing",
            "ja: two: caption missing", "ar-SA: keywords", str(self.key))

    def test_missing_browser_keeps_the_last_staged_images(self):
        self.assertWorks(self.upload())
        (self.home / "calls.json").unlink()
        before = self.files("staging/Demo/screenshots")
        self.env["CHROME_BIN"] = "/nowhere/chrome-1234"
        self.assertNeverStarted(self.upload(), "1 problem(s)", "/nowhere/chrome-1234")
        self.assertEqual(self.files("staging/Demo/screenshots"), before)
        self.assertWorks(self.upload(ONLY="text"))

    def test_config_without_languages(self):
        del self.config["languages"]
        self.save()
        self.assertNeverStarted(self.upload(), "needs `languages`")

    def test_empty_and_whitespace_only_text(self):
        self.text("ja", "subtitle").write_text("")
        self.text("ja", "keywords").write_text(" \n\u3000\n")
        self.assertNeverStarted(
            self.upload(), "ja: subtitle", "ja: keywords", "is empty", "skip_text")

    def test_length_limits(self):
        limits = {"subtitle": 30, "description": 4000, "keywords": 100,
                  "promotional_text": 170, "release_notes": 4000}
        for field, limit in limits.items():
            self.text("ja", field).write_text("海" * limit + "\n")
        self.assertWorks(self.upload(ONLY="text"))
        (self.home / "calls.json").unlink()
        for field, limit in limits.items():
            self.text("ja", field).write_text("海" * (limit + 1))
        self.assertNeverStarted(self.upload(ONLY="text"), *[
            f"has {limit + 1} characters; Apple allows {limit}"
            for limit in limits.values()])

    def test_settings_this_tool_does_not_have(self):
        self.config["upload"].update(
            submit_for_review=True, skip_text={"fr-FR": ["name"]})
        self.save()
        self.assertNeverStarted(
            self.upload(), "unknown setting `submit_for_review`",
            "fr-FR is not in `languages`", "unknown field `name`")

    def test_wrong_size(self):
        self.env["FAKE_CHROME_SIZE"] = "31,60"
        self.assertNeverStarted(
            self.upload(), "12 problem(s)",
            "ja/02_iphone.png is 31x60; config.yaml says 30x60")

    def test_missing_and_extra_image(self):
        folder = self.root / "staging/Demo/screenshots/en-US"
        self.env["FAKE_CHROME_MOVES"] = (
            f"iphone|two <em>ar-SA -> {folder}/01_iphone.png -> "
            f"{folder}/09_iphone.png")
        self.assertNeverStarted(
            self.upload(), "image missing: en-US/01_iphone.png",
            "image not in config.yaml: en-US/09_iphone.png")

    def test_more_than_ten_images(self):
        shutil.rmtree(self.app)
        self.add_app(panels=[f"p{i}" for i in range(11)],
                     upload=self.config["upload"])
        self.assertNeverStarted(
            self.upload(), "6 problem(s)", "ja: 11 iphone images; Apple allows 10")

    def test_second_run_while_one_is_running(self):
        with open(self.root / "staging/Demo.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertNeverStarted(self.upload(), "already running")
        self.assertWorks(self.upload())


class StopsBeforeThePreview(UploadTest):
    def test_no_backup(self):
        shutil.rmtree(self.app / "backups")
        self.assertNotDelivered(self.upload(), "No complete backup of the live "
                                "version 1.0", "make backup APP=Demo")

    def test_backup_of_an_older_version(self):
        self.save_store(live=self.version("1.0.5", "newer", "READY_FOR_DISTRIBUTION"))
        self.assertNotDelivered(self.upload(), "live version 1.0.5",
                                "the last one is of 1.0")

    def test_incomplete_backup(self):
        folder, = (self.app / "backups").iterdir()
        next((folder / "screenshots/de-DE").iterdir()).unlink()
        self.assertNotDelivered(self.upload(), "is incomplete", "de-DE: APP_")

    def test_backup_from_before_the_release_does_not_count(self):
        """The same version can have changed after that backup."""
        folder, = (self.app / "backups").iterdir()
        saved = json.loads((folder / "backup.json").read_text())
        (folder / "backup.json").write_text(json.dumps({**saved, "kind": "editable"}))
        self.assertNotDelivered(self.upload(), "No complete backup")

    def test_no_editable_version(self):
        self.save_store(editable=None)
        self.assertNotDelivered(self.upload(), "Create a new version")

    def test_version_waiting_for_review(self):
        """deliver takes such a version for editable and fails halfway."""
        self.store["editable"]["state"] = "WAITING_FOR_REVIEW"
        self.save_store()
        self.assertNotDelivered(self.upload(), "waiting for review")

    def test_language_that_the_store_lacks(self):
        self.save_store(editable=self.version(
            "1.1", "edit-id", "PREPARE_FOR_SUBMISSION", ("en-US", "ar-SA")))
        for only in ("", "screenshots", "text"):
            result = self.upload(ONLY=only)
            self.assertNotDelivered(result, "1 problem(s)",
                                    "ja is not in version 1.1", "app name")

    def test_language_that_only_the_app_information_lacks(self):
        self.save_store(app_info_languages=["en-US", "ar-SA"])
        self.assertNotDelivered(self.upload(), "1 problem(s)",
                                "ja is not in version 1.1", "app name")
        self.assertWorks(self.upload(ONLY="screenshots"))

    def test_app_information_that_cannot_be_edited(self):
        self.save_store(app_info_languages=None)
        self.assertNotDelivered(self.upload(), "1 problem(s)",
                                "app information", "cannot be edited")

    def test_language_apple_does_not_know(self):
        self.save_store(unsupported_languages=["ja"])
        self.assertNotDelivered(self.upload(), "has no language ja")


class GoesWrong(UploadTest):
    REPAIR = "run the same command again: make upload APP=Demo"

    def test_declined_preview(self):
        self.save_store(deliver="declined")
        result = self.upload()
        self.assertStops(result, "You declined", "Nothing was changed")
        self.assertNotIn("incomplete", result.stdout)

    def test_failure_before_the_first_change(self):
        self.save_store(deliver="fails early")
        self.assertStops(self.upload(), "no preview", "Nothing was changed")

    def test_failure_halfway(self):
        for ending, reason in (("fails late", "Apple said no"),
                               ("killed", "ended unexpectedly")):
            self.save_store(deliver=ending)
            result = self.upload(ONLY="text")
            self.assertStops(result, reason, "incomplete set",
                             self.REPAIR + " ONLY=text")
            self.assertNotIn("Nothing was changed", result.stdout)

    def test_killed_before_the_first_change(self):
        self.save_store(deliver="killed early")
        self.assertStops(self.upload(), "ended unexpectedly", "Nothing was changed")

    def test_lock_outlives_a_killed_parent_while_the_upload_goes_on(self):
        self.save_store(deliver="waits in upload")
        process = self.start("upload", "--app", "Demo")
        child = int(self.wait_for(self.home / "waiting"))
        process.kill()
        process.wait()
        self.assertStops(self.upload(), "already running")
        os.kill(child, signal.SIGKILL)
        process.stdout.close()
        self.save_store(deliver="works")
        for _ in range(50):
            result = self.upload(ONLY="text")
            if "already running" not in result.stdout:
                break
        self.assertWorks(result)


class ChecksTheResult(UploadTest):
    """What the store has after deliver ended without an error."""
    IPHONE, IPAD = "APP_IPHONE_65", "APP_IPAD_PRO_3GEN_129"

    def sent(self, language, device, **changes):
        folder = self.root / "staging/Demo/screenshots" / language
        return [{"name": path.name, "state": "COMPLETE", "checksum": hashlib.md5(
                    path.read_bytes()).hexdigest(), **changes}
                for path in sorted(folder.glob(f"*_{device}.png"))]

    def test_waits_for_what_apple_shows_late(self):
        self.save_store(late=2)
        result = self.upload()
        self.assertWorks(result)
        self.assertEqual(result.stdout.count("Looking again"), 2)
        self.assertEqual(len(self.calls("deliver")), 1)

    def test_accepts_what_apple_may_change(self):
        self.text("ja", "description").write_text("one  \ntwo\n\nthree")
        self.assertWorks(self.upload())
        self.save_store(tamper=[
            ["texts", "ja", "description", "one\r\ntwo\r\n\r\nthree\n"],
            ["texts", "de-DE", "description", "somebody edits this one"],
            ["images", "ja", self.IPHONE, self.sent(
                "ja", "iphone", state="UPLOAD_COMPLETE", checksum=None)],
            ["images", "ja", "APP_IPAD_97", []]])
        result = self.upload()
        self.assertWorks(result)
        self.assertIn("Uploaded.", result.stdout)

    def test_names_every_language_and_field_or_set(self):
        self.assertWorks(self.upload())
        first, second = self.sent("en-US", "iphone")
        self.save_store(tamper=[
            ["texts", "ja", "subtitle", None],
            ["texts", "ar-SA", "keywords", "ar-SA new keyword"],
            ["images", "en-US", self.IPHONE, [second, first]],
            ["images", "en-US", self.IPAD, self.sent("en-US", "ipad", state="FAILED")],
            ["images", "ja", self.IPHONE, [first, second]],
            ["images", "ja", self.IPAD, self.sent("ja", "ipad")[:1]],
            ["images", "ar-SA", self.IPAD, self.sent(
                "ar-SA", "ipad", state="AWAITING_UPLOAD", checksum=None)],
            ["images", "ar-SA", "APP_IPAD_97", [first]]])
        result = self.upload()
        self.assertStops(
            result, "The upload did not finish", "8 difference(s)",
            "ja: subtitle is missing", "ar-SA: keywords is another text",
            f"en-US: image set {self.IPHONE} has 02_iphone.png, 01_iphone.png",
            f"en-US: image set {self.IPAD} has 01_ipad.png (FAILED)",
            f"ja: image set {self.IPHONE} has 01_iphone.png (another image)",
            f"ja: image set {self.IPAD} has 01_ipad.png instead of 01_ipad.png, 02_ipad.png",
            f"ar-SA: image set {self.IPAD} has 01_ipad.png (AWAITING_UPLOAD)",
            "ar-SA: image set APP_IPAD_97 has 01_iphone.png instead of none",
            "run the same command again: make upload APP=Demo")
        self.assertNotIn("Uploaded.", result.stdout)

    def test_looks_only_at_what_was_sent(self):
        self.save_store(tamper=[["texts", "en-US", "subtitle", None],
                                ["images", "en-US", self.IPHONE, []]])
        self.assertStops(self.upload(ONLY="text"), "1 difference(s)", "subtitle",
                         "make upload APP=Demo ONLY=text")
        self.store["editable"]["languages"].update({"ja": {}, "ar-SA": {}})
        self.save_store()
        self.assertStops(self.upload(ONLY="screenshots"), "1 difference(s)",
                         self.IPHONE)

    def test_result_that_cannot_be_read(self):
        self.save_store(check="fails")
        result = self.upload()
        self.assertStops(result, "could not be checked: Apple does not answer",
                         "make upload APP=Demo")
        self.assertNotIn("Uploaded.", result.stdout)
        self.assertNotIn("Nothing was changed", result.stdout)

    def test_stopped_during_the_check(self):
        self.save_store(check="waits")
        process = self.start("upload", "--app", "Demo")
        self.wait_for(self.home / "waiting")
        os.killpg(process.pid, signal.SIGINT)
        output, _ = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 130)
        self.assertIn("could not be checked: you stopped the check", output)
        self.assertNotIn("Nothing was changed", output)

    def test_first_version_has_no_release_notes(self):
        shutil.rmtree(self.app / "backups")
        self.save_store(live=None)
        self.assertWorks(self.make("backup", APP="Demo"))
        self.assertWorks(self.upload())


class WithRealFastlane(UploadTest):
    """The real deliver against a store in memory."""

    def setUp(self):
        super().setUp()
        self.config["devices"] = {"iphone": {"size": [1284, 2778]},
                                  "ipad": {"size": [2048, 2732]}}
        self.save()

    def changes(self, kind):
        return [c[1:] for c in self.store_after()["changes"] if c[0] == kind]

    def test_broken_images_of_another_language_stay(self):
        self.use_real_fastlane()
        self.save_store(broken_images="de-DE")
        self.assertWorks(self.upload())
        self.assertEqual(self.changes("delete image"), [])
        self.assertNotIn("de-DE", str(self.store_after()["changes"]))

    def test_replaces_images_and_text_and_nothing_else(self):
        self.use_real_fastlane(**FIXED)
        self.env.update(DANGEROUS)
        self.config["upload"]["skip_text"] = {"ar-SA": ["description"]}
        self.save()
        self.assertWorks(self.upload())
        after = self.store_after()
        # Images are uploaded in parallel, so deliver may have to sort ours.
        self.assertNotIn("de-DE", [c[0] for c in self.changes("reorder images")])
        self.assertEqual({c[0] for c in after["changes"]} - {"reorder images"},
                         {"text", "delete images", "upload image"})
        self.assertEqual(sorted(self.changes("delete images")),
                         [["en-US", "APP_IPAD_97"], ["en-US", "APP_IPHONE_65"]])
        store = after["editable"]
        for language in ("en-US", "ja", "ar-SA"):
            self.assertEqual(store[language]["images"], {
                "APP_IPHONE_65": ["01_iphone.png", "02_iphone.png"],
                "APP_IPAD_PRO_3GEN_129": ["01_ipad.png", "02_ipad.png"]})
            self.assertEqual(store[language]["texts"]["keywords"],
                             f"{language} new keywords")
            self.assertEqual(after["subtitles"][language],
                             f"{language} new subtitle")
        self.assertEqual(store["de-DE"]["images"],
                         {"APP_IPHONE_65": ["old1.png", "old0.png"],
                          "APP_IPAD_97": ["old0.png"]})
        self.assertEqual(store["en-US"]["texts"]["support_url"],
                         "en-US support_url of 1.1")
        self.assertEqual(store["ar-SA"]["texts"]["description"],
                         "ar-SA description of 1.1")
        preview = (self.home / "preview").read_text()
        for language in ("en-US", "ja", "ar-SA"):
            self.assertIn(f"screenshots/{language}/01_iphone.png", preview)

    def test_declined_preview_changes_nothing(self):
        self.use_real_fastlane(**FIXED)
        self.env.update(DANGEROUS)
        self.save_store(confirm=False)
        self.assertStops(self.upload(), "You declined", "Nothing was changed")
        self.assertEqual(self.store_after()["changes"], [])

    def test_failure_halfway(self):
        self.use_real_fastlane()
        self.save_store(fail_on="text")
        self.assertStops(self.upload(ONLY="text"), "Apple said no",
                         "incomplete set")

    def test_missing_language_changes_nothing(self):
        self.use_real_fastlane()
        self.save_store(editable=self.version(
            "1.1", "e", "PREPARE_FOR_SUBMISSION", ("en-US", "ar-SA")))
        self.assertStops(self.upload(), "ja is not in version 1.1",
                         "Nothing was changed")
        self.assertEqual(self.store_after()["changes"], [])

    def without_waiting(self):
        script = self.root / "scripts/app_store_connect.rb"
        limit = "GIVE_UP_MINUTES = 2"
        self.assertIn(limit, script.read_text())
        script.write_text(script.read_text().replace(limit, "GIVE_UP_MINUTES = 0"))

    def test_gives_up_when_apple_keeps_failing(self):
        self.use_real_fastlane()
        self.without_waiting()
        self.save_store(server_error=True)
        self.assertStops(self.upload(), "kept failing", "Server error got 500",
                         "The upload did not finish", "make upload APP=Demo")
        # One round: deliver on its own would go on for four more.
        self.assertEqual(len(self.changes("upload image")), 12)
        self.save_store(server_error=None)
        self.assertWorks(self.upload())

    def test_one_failed_image_is_sent_again_alone(self):
        self.use_real_fastlane()
        self.without_waiting()
        self.save_store(server_error=["ja", "02_ipad.png"])
        result = self.upload()
        self.assertWorks(result)
        self.assertIn("Server error got 500", result.stdout)
        self.assertEqual(len(self.changes("upload image")), 13)

    def test_lost_image_that_another_language_has_too(self):
        """deliver looks for a lost image in every language, finds the other
        one and is content."""
        self.use_real_fastlane()
        (self.app / "t.html").write_text("{{DEVICE}}|{{HEADLINE_HTML}}")
        self.captions["ja"] = self.captions["en-US"]
        self.save()
        self.save_store(lose_image=["ja", "01_iphone.png"])
        result = self.upload()
        self.assertStops(result, "The upload did not finish", "1 difference",
                         "ja: image set APP_IPHONE_65", "make upload APP=Demo")
        self.assertNotIn("Uploaded.", result.stdout)
        self.save_store(lose_image=None)
        self.assertWorks(self.upload())
        self.assertEqual(
            self.store_after()["editable"]["ja"]["images"]["APP_IPHONE_65"],
            ["01_iphone.png", "02_iphone.png"])

    def test_app_name_that_deliver_reads_as_a_pattern(self):
        self.use_real_fastlane()
        self.app.rename(self.app.parent / "Demo [1]")
        result = self.make("upload", APP="Demo [1]")
        self.assertStops(result, "The upload did not finish", "en-US: keywords",
                         "en-US: image set APP_IPHONE_65")
        self.assertNotIn("Uploaded.", result.stdout)

    def test_two_devices_of_one_image_set(self):
        self.use_real_fastlane()
        for panel in self.config["screenshots"]:
            panel["other"] = panel["iphone"]
        shutil.copytree(self.app / "screenshots/iphone", self.app / "screenshots/other")
        for size, other in (([1284, 2778], [1242, 2688]),
                            ([1290, 2796], [1320, 2868]),
                            ([2048, 2732], [2064, 2752])):
            self.config["devices"] = {"iphone": {"size": size},
                                      "other": {"size": other}}
            self.save()
            self.assertStops(self.upload(), "iphone and other", "Nothing was changed")
        self.config["devices"] = {"iphone": {"size": [1000, 2000]}}
        self.save()
        self.assertStops(self.upload(), "iphone", "1000x2000", "Nothing was changed")
        self.assertEqual(self.store_after()["changes"], [])

    def test_version_that_cannot_be_edited_is_named(self):
        self.use_real_fastlane()
        for state in ("IN_REVIEW", "PENDING_DEVELOPER_RELEASE", "READY_FOR_REVIEW"):
            self.save_store(editable=self.version("1.1", "edit-id", state))
            result = self.upload(ONLY="text")
            self.assertStops(result, "Version 1.1", state, "Nothing was changed")
            self.assertNotIn("Create a new version", result.stdout)

    def copies(self):
        """version, kind and folder of every backup, oldest first."""
        found = []
        for folder in sorted((self.app / "backups").iterdir()):
            saved = json.loads((folder / "backup.json").read_text())
            found.append((saved["version"]["version"], saved["kind"], folder))
        return found

    def test_saves_the_version_that_it_replaces(self):
        self.use_real_fastlane()
        self.save_store(confirm=False)
        result = self.upload()
        (_, live, _), (number, kind, folder) = self.copies()
        self.assertEqual((live, number, kind), ("live", "1.1", "editable"))
        self.assertStops(result, "You declined", str(folder))
        self.assertEqual((folder / "metadata/en-US/keywords.txt").read_text(),
                         "en-US keywords of 1.1\n")
        self.assertEqual((folder / "metadata/en-US/subtitle.txt").read_text(),
                         "en-US subtitle of 1.1\n")
        self.assertEqual(len(list((folder / "screenshots").rglob("*.png"))), 6)
        # The same content is not saved twice, but a broken copy does not count.
        self.assertStops(self.upload(), "You declined", str(folder))
        self.assertEqual(len(self.copies()), 2)
        next((folder / "screenshots/en-US").iterdir()).unlink()
        self.save_store(confirm=True)
        self.assertWorks(self.upload())
        self.assertEqual(len(self.copies()), 3)
        # Now the version has other content, under the same id.
        self.assertWorks(self.upload())
        self.assertEqual((self.copies()[-1][2] / "metadata/ja/subtitle.txt").read_text(),
                         "ja new subtitle\n")

    def test_never_released_app_needs_no_backup_of_its_own(self):
        self.use_real_fastlane()
        shutil.rmtree(self.app / "backups")
        self.save_store(live=None)
        result = self.upload()
        self.assertWorks(result)
        self.assertEqual([c[:2] for c in self.copies()], [("1.1", "editable")])
        self.assertEqual(
            self.store_after()["editable"]["ja"]["texts"]["whats_new"],
            "ja whats_new of 1.1")

    def test_unfinished_images_are_listed_and_do_not_block_the_repair(self):
        self.use_real_fastlane()
        self.save_store(broken_images="en-US")
        result = self.upload()
        self.assertWorks(result)
        self.assertIn("en-US: APP_IPAD_97: old0.png (FAILED)", result.stdout)
        self.assertEqual(self.copies()[-1][1], "editable")

    def test_stops_when_the_version_cannot_be_saved(self):
        self.use_real_fastlane()
        self.save_store(lost_images=1)
        self.assertStops(self.upload(), "not saved: en-US: APP_IPHONE_65: old1.png",
                         "Nothing was changed")
        self.assertEqual(self.store_after()["changes"], [])
        self.assertEqual(len(self.copies()), 1)

    def test_only_screenshots_sends_no_text(self):
        self.use_real_fastlane()
        self.save_store(editable=self.version(
            "1.1", "e", "PREPARE_FOR_SUBMISSION", ("en-US", "ja", "ar-SA")))
        self.assertWorks(self.upload(ONLY="screenshots"))
        self.assertEqual(self.changes("text"), [])
        self.assertEqual(len(self.changes("upload image")), 12)


if __name__ == "__main__":
    unittest.main()
