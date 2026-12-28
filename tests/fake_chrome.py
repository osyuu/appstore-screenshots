"""Stands in for Chrome: writes a PNG header of the requested size and then the
page it was given, so a test can read back exactly what Chrome received."""

import os
import subprocess
import sys
import time
import urllib.request

args = dict(a[2:].split("=", 1) for a in sys.argv
            if a.startswith("--") and "=" in a)
page = urllib.request.urlopen(sys.argv[-1]).read()
width, height = os.environ.get("FAKE_CHROME_SIZE",
                               args["window-size"]).split(",")

log = os.environ.get("FAKE_CHROME_LOG")
if log:
    with open(log, "a") as f:
        f.write("run\n")

hang = os.environ.get("FAKE_CHROME_HANGS")
if hang:
    # Like Chrome, start a helper that outlives a kill of its parent.
    helper = subprocess.Popen(["sleep", "60"])
    with open(hang, "a") as f:
        f.write(f"{os.getpid()} {helper.pid}\n")
    helper.wait()

once = os.environ.get("FAKE_CHROME_FAILS_ONCE")
if once and not os.path.exists(once):
    open(once, "w").close()
    sys.exit("chrome broke")

fails = os.environ.get("FAKE_CHROME_FAILS")
if fails and fails.encode() in page:
    sys.exit("chrome broke")

# "marker -> from -> to": while the page with the marker renders, an image that is
# already in place gets another name.
moves = os.environ.get("FAKE_CHROME_MOVES")
if moves and moves.split(" -> ")[0].encode() in page:
    _, source, target = moves.split(" -> ")
    deadline = time.time() + 10
    while not os.path.exists(source) and time.time() < deadline:
        time.sleep(0.02)
    os.rename(source, target)

with open(args["screenshot"], "wb") as f:
    f.write(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR")
    f.write(int(width).to_bytes(4, "big") + int(height).to_bytes(4, "big"))
    f.write(page)
