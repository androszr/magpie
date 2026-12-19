"""Point every path Magpie writes at a throwaway folder before any magpie import."""
import atexit
import os
import shutil
import tempfile

_TMP = tempfile.mkdtemp(prefix="magpie-tests-")
os.environ["MAGPIE_SETTINGS"] = os.path.join(_TMP, "settings.json")
os.environ["MAGPIE_ANALYTICS_LOG"] = os.path.join(_TMP, "analytics", "events.jsonl")
os.environ.pop("MAGPIE_ANALYTICS", None)
atexit.register(shutil.rmtree, _TMP, True)
