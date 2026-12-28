#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml"]
# ///
"""Runs every test, several at once. Usage: run.py [test_render[.Class] ...]"""

import contextlib
import subprocess
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
real_chrome = threading.Lock()


def test_ids(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from test_ids(test)
        else:
            yield test.id()


def run(name):
    # Each of these starts several Chromes itself.
    with real_chrome if "real_chrome" in name else contextlib.nullcontext():
        return name, subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "-v", name], cwd=HERE,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


loader = unittest.defaultTestLoader
names = sorted(test_ids(loader.loadTestsFromNames(sys.argv[1:]) if sys.argv[1:]
                        else loader.discover(str(HERE))))
failed = skipped = 0
with ThreadPoolExecutor(6) as pool:
    for name, result in pool.map(run, names):
        skip = "skipped=" in result.stdout
        status = "FAIL" if result.returncode else "skip" if skip else "ok"
        failed += status == "FAIL"
        skipped += status == "skip"
        print(f"{status:4} {name}", flush=True)
        if status != "ok":
            print(result.stdout)
print(f"{len(names)} tests, {failed} failed, {skipped} skipped")
sys.exit(1 if failed or not names else 0)
