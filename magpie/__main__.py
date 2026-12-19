from __future__ import annotations

import os
import sys

from magpie import cli

if "ingest" in sys.argv[1:2] and "--json" in sys.argv:
    # The app runs this with --json and cancels by signalling the whole group, so the
    # download and transcription tools stop with it. A terminal run keeps its Ctrl-C.
    try:
        os.setpgrp()
    except OSError:
        pass

raise SystemExit(cli.main())
