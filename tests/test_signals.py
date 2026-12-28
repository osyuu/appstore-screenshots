"""Ctrl-C and `kill` on the whole of `make ... PYTHON="uv run"`. The terminal
signals every process, and make and uv pass the signal on, so it arrives more
than once."""

import contextlib
import fcntl
import os
import shutil
import signal
import subprocess
import sys
import time
import unittest

from support import StoreTest
from test_upload import UploadTest


def processes():
    """pid -> parent, without those that have ended and only wait for it."""
    out = subprocess.run(["ps", "-axo", "pid=,ppid=,stat="],
                         stdout=subprocess.PIPE, text=True).stdout
    rows = [line.split() for line in out.splitlines()]
    return {int(pid): int(parent) for pid, parent, stat in rows
            if not stat.startswith("Z")}


def descendants(root):
    parents, found = processes(), [root]
    for pid in found:
        found += [child for child, parent in parents.items() if parent == pid]
    return found


class Stopped(UploadTest):
    def setUp(self):
        super().setUp()
        if shutil.which("uv") is None:
            self.skipTest("needs uv")
        self.temp = self.home / "tmp"
        self.temp.mkdir()
        self.env.update(
            TMPDIR=str(self.temp), UV_PYTHON=sys.executable,
            UV_CACHE_DIR=subprocess.run(["uv", "cache", "dir"], text=True,
                                        stdout=subprocess.PIPE).stdout.strip())

    def stop(self, target, started, message):
        """Runs the target until `started` exists, then signals it, with INT
        and with TERM. Nothing may be left of it."""
        for number in (signal.SIGINT, signal.SIGTERM):
            if started.exists():
                started.unlink()
            process = subprocess.Popen(
                ["make", target, "APP=Demo", "PYTHON=uv run"], cwd=self.root,
                env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, start_new_session=True)
            self.wait_for(started)
            pids = descendants(process.pid)
            self.assertGreaterEqual(len(pids), 4)
            os.killpg(process.pid, number)
            time.sleep(0.01)
            # macOS answers PermissionError when all have ended by now.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, number)
            output, _ = process.communicate(timeout=30)
            self.assertNotEqual(process.returncode, 0)
            self.assertIn(message, output)
            self.assertNotIn("Traceback", output)
            deadline = time.time() + 5
            while set(pids) & set(processes()) and time.time() < deadline:
                time.sleep(0.05)
            self.assertEqual(set(pids) & set(processes()), set())
            self.assertEqual(list(self.temp.glob("appstore-*")), [])
            if target != "render":
                self.assertEqual(
                    list((self.root / "staging").glob(".backup-*")), [])
                with open(self.root / "staging/Demo.lock") as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_while_rendering(self):
        pids = self.root / "pids"
        self.env["FAKE_CHROME_HANGS"] = str(pids)
        self.stop("render", pids, "incomplete")
        self.stop("upload", pids, "Nothing was changed")

    def test_during_a_backup(self):
        self.use_real_fastlane()
        self.save_store(wait_on="download")
        before = self.files("apps/Demo/backups")
        self.stop("backup", self.home / "waiting", "No backup was saved")
        self.assertEqual(self.files("apps/Demo/backups"), before)
        self.assertEqual(len(list((self.app / "backups").iterdir())), 1)

    def real_upload(self, wait_on, message):
        self.config["devices"] = {"iphone": {"size": [1284, 2778]},
                                  "ipad": {"size": [2048, 2732]}}
        self.save()
        self.use_real_fastlane()
        self.save_store(wait_on=wait_on)
        self.stop("upload", self.home / "waiting", message)

    def test_at_the_preview(self):
        self.real_upload("preview", "You stopped it. Nothing was changed")

    def test_while_the_version_is_saved(self):
        before = self.files("apps/Demo/backups")
        self.real_upload("download", "Stopped. Nothing was changed")
        self.assertEqual(self.files("apps/Demo/backups"), before)

    def test_in_the_upload(self):
        self.real_upload("upload image", "run the same command again: "
                         "make upload APP=Demo")


class Timeout(StoreTest):
    def test_a_hanging_browser_is_killed_with_its_helpers(self):
        pids = self.root / "pids"
        self.env["FAKE_CHROME_HANGS"] = str(pids)
        script = self.root / "render.py"
        script.write_text(script.read_text().replace(
            "CHROME_TIMEOUT = 120", "CHROME_TIMEOUT = 1"))
        self.assertStops(self.make("render", APP="Demo"), "no answer after 1")
        started = {int(pid) for pid in pids.read_text().split()}
        self.assertGreaterEqual(len(started), 2)
        self.assertEqual(started & set(processes()), set())


if __name__ == "__main__":
    unittest.main()
