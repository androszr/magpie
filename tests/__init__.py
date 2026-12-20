"""Point every path Magpie writes at a throwaway folder before any magpie import."""
import atexit
import os
import shutil
import tempfile

_TMP = tempfile.mkdtemp(prefix="magpie-tests-")
os.environ["MAGPIE_SETTINGS"] = os.path.join(_TMP, "settings.json")
os.environ["MAGPIE_ANALYTICS_LOG"] = os.path.join(_TMP, "analytics", "events.jsonl")
os.environ["MAGPIE_INDEX_DIR"] = os.path.join(_TMP, "index")
# No test (in-process or a CLI child, which inherits this) compiles or runs the slide reader.
os.environ["MAGPIE_SLIDE_OCR"] = "off"
os.environ.pop("MAGPIE_FORCE_SCAN", None)
os.environ.pop("MAGPIE_ANALYTICS", None)
atexit.register(shutil.rmtree, _TMP, True)
