#!/bin/sh
# Stand-in for bin/magpie that is slow and has a helper child: two progress lines, then a
# `sleep 300` grandchild whose pid is printed, then it waits. It leads its own process
# group, as the real `magpie ingest --json` does.
exec python3 - <<'PY'
import os, subprocess, sys, time
os.setpgrp()
print('{"event":"progress","stage":"queued","message":"Queued"}', flush=True)
child = subprocess.Popen(["sleep", "300"])
print('{"event":"progress","stage":"fetching","message":"grandchild %d"}' % child.pid, flush=True)
child.wait()
PY
