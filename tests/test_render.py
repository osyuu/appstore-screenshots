import shutil
import subprocess
import unittest

from support import REPO, ToolTest, page, png


class Languages(ToolTest):
    def test_every_language_and_device_from_one_capture_set(self):
        self.add_app()
        self.captions["ja"]["one"] = {"headline": "海を\n[[直す]]",
                                      "subheadline": "骨 & 角"}
        self.save()
        self.assertWorks(self.make("render", APP="Demo"))
        self.assertEqual(self.files("output/Demo"), sorted(
            f"{language}/{device}/{name}.png"
            for language in ("en-US", "ja", "ar-SA")
            for device in ("iphone", "ipad") for name in ("one", "two")))
        out = self.root / "output/Demo"
        self.assertEqual(page(out / "ja/iphone/one.png"),
                         "ja|ltr|iphone|海を<br><em>直す</em>|骨 &amp; 角||0/2")
        self.assertEqual(page(out / "ar-SA/ipad/two.png"),
                         "ar-SA|rtl|ipad|two <em>ar-SA</em>|||1/2")

    def test_locale_renders_one_and_clears_only_that_folder(self):
        self.add_app()
        self.assertWorks(self.make("render", APP="Demo"))
        out = self.root / "output/Demo"
        (out / "ja/iphone/old.png").write_bytes(b"old")
        (out / "en-US/iphone/old.png").write_bytes(b"old")
        self.assertWorks(self.make("render", APP="Demo", LOCALE="ja"))
        self.assertFalse((out / "ja/iphone/old.png").exists())
        self.assertTrue((out / "en-US/iphone/old.png").exists())
        self.assertStops(self.make("render", APP="Demo", LOCALE="fr-FR"),
                         "LOCALE=fr-FR")

    def test_locale_works_while_another_language_is_unfinished(self):
        self.add_app(languages=("en-US", "ja"))
        self.captions["en-US"]["one"]["eyebrow"] = "x"
        del self.captions["ja"]["two"]
        self.save()
        self.assertWorks(self.make("render", APP="Demo", LOCALE="en-US"))
        self.assertEqual(len(self.files("output/Demo")), 4)
        self.assertStops(self.make("render", APP="Demo"), "ja: two: caption missing",
                         "ja: one: `eyebrow` missing")
        self.assertStops(self.make("render", APP="Demo", LOCALE="ja"),
                         "1 problem(s)", "ja: two: caption missing")

    def test_chrome_gets_a_second_try(self):
        self.add_app(panels=("one",))
        self.env["FAKE_CHROME_FAILS_ONCE"] = str(self.root / "failed")
        self.assertWorks(self.make("render", APP="Demo"))
        self.assertTrue((self.root / "failed").exists())
        self.assertEqual(len(self.files("output/Demo")), 6)

    def test_a_language_needs_no_code(self):
        self.add_app(languages=("en-US", "xx-YY"))
        self.assertWorks(self.make("render", APP="Demo"))
        self.assertIn("xx-YY/iphone/one.png", self.files("output/Demo"))

    def test_failed_chrome_names_the_image_and_fails(self):
        self.add_app()
        self.env["FAKE_CHROME_FAILS"] = "two <em>ja"
        self.assertStops(self.make("render", APP="Demo"), "two.render.html",
                         "chrome broke")

    def test_shell_characters_in_a_variable_are_not_run(self):
        self.add_app()
        self.make("render", APP="x; touch pwned", LOCALE="`touch pwned`")
        self.assertFalse((self.root / "pwned").exists())


class Problems(ToolTest):
    def stops(self, *texts):
        """Nothing may be rendered, and what was there must survive."""
        self.save()
        keep = self.root / "output/Demo/ja/iphone/keep.png"
        keep.parent.mkdir(parents=True, exist_ok=True)
        keep.write_bytes(b"keep")
        log = self.root / "chrome.log"
        self.env["FAKE_CHROME_LOG"] = str(log)
        result = self.make("render", APP="Demo")
        self.assertStops(result, *texts)
        self.assertFalse(log.exists(), "Chrome was started")
        self.assertTrue(keep.exists())
        return result

    def test_all_problems_are_listed_at_once(self):
        self.add_app()
        del self.captions["ja"]["one"]["subheadline"]
        del self.captions["ar-SA"]["two"]
        self.captions["en-US"]["three"] = {"headline": "x", "subheadline": None}
        (self.app / "screenshots/ipad/one.png").unlink()
        self.stops("4 problem(s)", "ja: one: `subheadline` missing",
                   "ar-SA: two: caption missing", "en-US: three: no screenshot",
                   "one: ipad capture missing")

    def test_missing_captions_file(self):
        self.add_app()
        del self.captions["ja"]
        (self.app / "captions/ja.yaml").unlink()
        self.stops("ja: file missing: captions/ja.yaml")

    def test_extra_text_key_is_needed_in_every_language(self):
        self.add_app()
        self.captions["ja"]["one"]["eyebrow"] = "x"
        self.stops("en-US: one: `eyebrow` missing", "ar-SA: one: `eyebrow` missing")

    def test_missing_browser(self):
        """Its path holds a version number, so an update can remove it."""
        self.add_app()
        self.env["CHROME_BIN"] = "/nowhere/chrome-1234"
        self.stops("1 problem(s)", "CHROME_BIN", "/nowhere/chrome-1234")

    def test_duplicate_ids(self):
        self.add_app()
        self.config["screenshots"][1]["id"] = "one"
        self.stops("`id` used twice: one")

    def test_duplicate_id_in_captions(self):
        self.add_app()
        self.save()
        path = self.app / "captions/ja.yaml"
        text = path.read_text()
        path.write_text(text + text)
        self.captions = {}
        self.stops("ja: cannot read", "key used twice: one")

    def test_text_left_in_config(self):
        self.add_app()
        self.config["screenshots"][0]["headline"] = "x"
        self.config["screenshots"][1]["subheadline"] = None
        self.config["style"]["eyebrow"] = "x"
        for entries in self.captions.values():
            entries["one"]["eyebrow"] = "x"
            entries["two"]["eyebrow"] = None
        self.stops("one: `headline` is text", "two: `subheadline` is text",
                   "style: `eyebrow` is text")

    def test_values_that_yaml_or_a_typo_turned_into_something_else(self):
        self.add_app()
        self.captions["ja"]["one"]["headline"] = True
        self.captions["ja"]["two"]["headline"] = "  "
        (self.app / "screenshots/iphone/two.png").write_bytes(b"")
        self.stops("ja: one: `headline` must be text",
                   "ja: two: `headline` must be text",
                   "two: iphone capture is not a PNG")

    def test_names_that_would_leave_the_output_folder(self):
        self.add_app()
        self.config["languages"] = ["en-US", "..", False, "EN-us"]
        self.config["screenshots"][0]["iphone"] = "../one.png"
        self.stops("not a language name: '..'", "quotes for Norwegian",
                   "not a language name: 'EN-us'", "without folders")

    def test_two_panels_with_one_capture(self):
        self.add_app()
        self.config["screenshots"][1]["ipad"] = "one.png"
        self.stops("another ipad panel already uses one.png")

    def test_empty_language_list_is_not_an_old_config(self):
        self.add_app()
        self.config["languages"] = []
        self.stops("`languages` must be a list")


class WithoutLanguages(ToolTest):
    """Configs without `languages` must give the bytes the old code gave."""
    OLD = "c1ac5aa"

    def setUp(self):
        super().setUp()
        self.old = self.root.parent / "old"
        (self.old / "templates").mkdir(parents=True)
        for name in ("render.py", "templates/generic.html"):
            shown = subprocess.run(["git", "show", f"{self.OLD}:{name}"],
                                   cwd=REPO, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL)
            if shown.returncode:
                self.skipTest(f"commit {self.OLD} is not in this clone")
            (self.old / name).write_bytes(shown.stdout)

    def both(self, **variables):
        shutil.rmtree(self.old / "apps", ignore_errors=True)
        shutil.copytree(self.root / "apps", self.old / "apps")
        shutil.copy(REPO / "Makefile", self.old)
        new = self.make("render", **variables)
        here, self.root = self.root, self.old
        # The old script has no --locale option.
        makefile = self.old / "Makefile"
        makefile.write_text(makefile.read_text().replace(
            ' --locale="$$LOCALE"', ""))
        for _ in range(3):  # the old code has no second try for Chrome
            old = self.make("render", **variables)
            if old.returncode == 0:
                break
        self.root = here
        self.assertWorks(old)
        self.assertWorks(new)
        names = self.files("output")
        self.assertTrue(names)
        self.assertEqual(names, sorted(
            str(p.relative_to(self.old / "output"))
            for p in (self.old / "output").rglob("*") if p.is_file()))
        for name in names:
            self.assertEqual(
                (self.root / "output" / name).read_bytes().replace(
                    str(self.root).encode(), b""),
                (self.old / "output" / name).read_bytes().replace(
                    str(self.old).encode(), b""), name)
        return new

    def test_same_paths_and_pages_and_a_missing_capture_only_warns(self):
        app = self.add_app()
        del self.config["languages"]
        shutil.rmtree(app / "captions")
        self.captions = {}
        (app / "t.html").write_text(
            "{{W}}{{H}}{{DEVICE}}{{APP_NAME}}{{ROOT}}{{SCREENSHOT_SRC}}"
            "{{HEADLINE_HTML}}{{SUBHEADLINE_HTML}}{{PANEL_POS}}{{PANEL_INDEX}}"
            "{{PANEL_COUNT}}{{THEME}}{{EYEBROW}}{{NOTHING}}")
        panels = self.config["screenshots"]
        panels[0].update(headline="a [[b]]\n<c>", subheadline=None, theme="dark")
        panels[1].update(headline="d", subheadline="e", eyebrow="f")
        panels.append({"id": "one", "iphone": "one.png", "headline": "again"})
        self.save()
        (app / "screenshots/ipad/one.png").unlink()
        result = self.both(APP="Demo")
        self.assertIn("missing, skipped: one.png", result.stdout)
        self.assertEqual(self.files("output/Demo"),
                         ["ipad/two.png", "iphone/one.png", "iphone/two.png"])

    def test_real_chrome_gives_the_same_bytes(self):
        self.use_real_browser()
        app = self.root / "apps/Old"
        shutil.copytree(REPO / "apps/MyApp/screenshots", app / "screenshots")
        config = subprocess.run(["git", "show", f"{self.OLD}:apps/MyApp/config.yaml"],
                                cwd=REPO, stdout=subprocess.PIPE, text=True).stdout
        # Chrome picks the image format by the extension of its output file.
        jpg = 'ipad: "02_screen2.jpg"'
        config = config.replace('ipad: "02_screen2.png"', jpg)
        self.assertIn(jpg, config)
        (app / "config.yaml").write_text(config)
        (app / "screenshots/ipad/02_screen2.png").rename(
            app / "screenshots/ipad/02_screen2.jpg")
        # Only iPad: Chrome itself returns one of two images for the sample's
        # iPhone panels, with the old code too.
        self.both(APP="Old", DEVICE="ipad")
        image = self.root / "output/Old/ipad/02_screen2.jpg"
        self.assertEqual(image.read_bytes()[:3], b"\xff\xd8\xff")


class Images(ToolTest):
    def test_sample_in_real_chrome(self):
        self.use_real_browser()
        shutil.copytree(REPO / "apps/MyApp", self.root / "apps/MyApp")
        self.assertWorks(self.make("render", APP="MyApp"))
        images = {}
        for language in ("en-US", "ja", "ar-SA"):
            for device, size in (("iphone", (1284, 2778)), ("ipad", (2048, 2732))):
                for name in ("01_screen1.png", "02_screen2.png"):
                    data = (self.root / "output/MyApp" / language / device
                            / name).read_bytes()
                    self.assertEqual(data[:24], png(*size))
                    images[language, device, name] = data
        self.assertEqual(len(set(images.values())), 12)

    def test_japanese_does_not_use_chinese_glyphs_in_real_chrome(self):
        """The same text must look different once the language is Japanese."""
        self.use_real_browser()
        self.add_app(languages=("ja", "zh-Hant"), panels=("one",),
                     template="generic")
        for entries in self.captions.values():
            entries["one"]["headline"] = "直骨海"
        self.config["devices"] = {"iphone": {"size": [600, 800]}}
        del self.config["screenshots"][0]["ipad"]
        self.save()
        self.assertWorks(self.make("render", APP="Demo"))
        out = self.root / "output/Demo"
        self.assertNotEqual((out / "ja/iphone/one.png").read_bytes(),
                            (out / "zh-Hant/iphone/one.png").read_bytes())


if __name__ == "__main__":
    unittest.main()
