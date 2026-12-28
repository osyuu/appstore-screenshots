import json
import subprocess
import unittest
from pathlib import Path

from support import REPO, StoreTest


class Backup(StoreTest):
    def saved(self):
        folder = self.app / "backups"
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []

    def test_saves_the_live_version(self):
        result = self.make("backup", APP="Demo")
        self.assertWorks(result)
        name, = self.saved()
        folder = self.app / "backups" / name
        saved = json.loads((folder / "backup.json").read_text())
        self.assertEqual((saved["kind"], saved["version"]["version"]),
                         ("live", "1.0"))
        self.assertEqual(
            (folder / "metadata/de-DE/description.txt").read_text(), "de-DE description of 1.0\n")
        self.assertEqual(len(list((folder / "screenshots").rglob("*.png"))), 6)
        self.assertEqual(folder.stat().st_mode & 0o077, 0)

    def test_runs_inside_the_repo_and_cleans_up(self):
        """rbenv and asdf look for the repo's .ruby-version from there."""
        self.assertWorks(self.make("backup", APP="Demo"))
        call, = self.calls()
        folder = Path(call["folder"])
        self.assertIn((self.root / "staging").resolve(), folder.parents)
        self.assertFalse(folder.exists())
        # A killed backup leaves its folder. deliver would read a Deliverfile.
        folder.mkdir()
        (folder / "Deliverfile").write_text("")
        self.assertWorks(self.make("backup", APP="Demo"))
        self.assertNotIn("Deliverfile", self.calls()[-1]["files"])
        self.assertEqual([p.name for p in (self.root / "staging").iterdir()],
                         ["Demo.lock"])

    def test_never_replaces_an_earlier_one(self):
        for _ in range(3):
            self.assertWorks(self.make("backup", APP="Demo"))
        self.assertEqual(len(self.saved()), 3)

    def test_never_released_app_uses_its_editable_version(self):
        self.save_store(live=None)
        self.assertWorks(self.make("backup", APP="Demo"))
        name, = self.saved()
        saved = json.loads((self.app / "backups" / name / "backup.json").read_text())
        self.assertEqual((saved["kind"], saved["version"]["version"]),
                         ("editable", "1.1"))

    def test_fewer_images_than_in_the_store_is_no_backup(self):
        self.save_store(lost_images=1)
        self.assertStops(self.make("backup", APP="Demo"),
                         "not saved: en-US: APP_IPHONE_65: old1.png",
                         "No backup was saved")
        self.assertEqual(self.saved(), [])

    def test_unfinished_image_is_named_and_the_rest_is_saved(self):
        self.use_real_fastlane()
        self.save_store(live=None, broken_images="en-US")
        result = self.make("backup", APP="Demo")
        self.assertWorks(result)
        self.assertIn("en-US: APP_IPAD_97: old0.png (FAILED)", result.stdout)
        self.assertEqual(len(self.saved()), 1)

    def test_works_before_the_app_has_languages(self):
        del self.config["languages"]
        self.save()
        self.assertWorks(self.make("backup", APP="Demo"))

    def test_missing_key_names_the_path(self):
        self.key.unlink()
        self.assertStops(self.make("backup", APP="Demo"), str(self.key))
        self.assertEqual(self.calls(), [])

    def test_a_broken_key_file_is_never_quoted(self):
        for content in (self.KEY, json.dumps({"key": self.KEY}),
                        json.dumps([self.KEY]), '{"key": "' + self.KEY):
            self.key.write_text(content)
            self.assertStops(self.make("backup", APP="Demo"), str(self.key))
        self.assertEqual(self.calls(), [])

    def test_fastlane_not_installed(self):
        (self.root / "vendor/bundle").rmdir()
        self.assertStops(self.make("backup", APP="Demo"), "make install-fastlane")

    def test_unknown_app(self):
        self.assertStops(self.make("backup", APP="demo"), "There is: Demo")
        self.assertStops(self.make("backup", APP="../apps/Demo"), "No app")


class WithRealFastlane(StoreTest):
    def test_text_and_images_are_saved(self):
        self.use_real_fastlane()
        self.store["live"]["review"] = {"demo_account_password": "hunter2"}
        self.save_store()
        self.assertWorks(self.make("backup", APP="Demo"))
        folder, = (self.app / "backups").iterdir()
        self.assertEqual((folder / "metadata/en-US/keywords.txt").read_text(),
                         "en-US keywords of 1.0\n")
        self.assertEqual((folder / "metadata/de-DE/subtitle.txt").read_text(),
                         "de-DE subtitle of 1.0\n")
        self.assertEqual(len(list((folder / "screenshots/de-DE").iterdir())), 3)
        self.assertEqual(self.store_after()["changes"], [])

    def test_an_image_without_an_address_is_noticed(self):
        """deliver leaves such an image out and says nothing."""
        self.use_real_fastlane()
        self.save_store(lost_images=1)
        self.assertStops(self.make("backup", APP="Demo"),
                         "not saved: en-US: APP_IPHONE_65: old1.png")

    def test_an_unusable_key_is_not_quoted(self):
        self.use_real_fastlane()
        self.key.write_text(json.dumps({"key_id": "K", "key": self.KEY}))
        self.assertStops(self.make("backup", APP="Demo"), "cannot be used")


class Ignored(unittest.TestCase):
    def test_nothing_private_can_be_committed(self):
        paths = ["apps/MyApp/backups/x/metadata/a.txt", "apps/Real/config.yaml",
                 "apps/Real/captions/ja.yaml", "apps/Real/screenshots/a.png",
                 "staging/MyApp/request.json", "staging/MyApp.lock",
                 "Preview.html", "report.xml", "vendor/bundle/x"]
        ignored = subprocess.run(["git", "check-ignore", "--no-index", *paths],
                                 cwd=REPO, stdout=subprocess.PIPE, text=True)
        self.assertEqual(ignored.stdout.split(), paths)


if __name__ == "__main__":
    unittest.main()
