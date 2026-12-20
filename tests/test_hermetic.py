import ast
import re
import sys
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent / "magpie"
FILES = sorted(PKG.rglob("*.py"))

FALLBACK_STDLIB = {
    "__future__", "argparse", "ast", "atexit", "collections", "dataclasses", "datetime",
    "json", "os", "pathlib", "re", "shutil", "subprocess", "sys", "tempfile", "time",
    "traceback", "typing", "unicodedata", "urllib", "uuid", "io", "textwrap", "hashlib",
    "html", "enum", "functools", "itertools", "contextlib", "string", "random", "math",
    "email", "http", "ipaddress", "socket", "ssl", "errno", "fcntl",
    "shlex", "signal", "sqlite3", "statistics", "difflib", "threading",
}
STDLIB = set(getattr(sys, "stdlib_module_names", FALLBACK_STDLIB))
BANNED = ("urllib.request", "http.client", "socket", "ssl", "smtplib")


def imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            yield node.module
            for a in node.names:
                yield "%s.%s" % (node.module, a.name)


class HermeticTests(unittest.TestCase):
    def test_files_found(self):
        self.assertGreaterEqual(len(FILES), 10)

    def test_future_import_first(self):
        for f in FILES:
            tree = ast.parse(f.read_text(encoding="utf-8"))
            body = list(tree.body)
            if body and isinstance(body[0], ast.Expr) and isinstance(
                    getattr(body[0], "value", None), ast.Constant) and isinstance(body[0].value.value, str):
                body = body[1:]
            ok = (body and isinstance(body[0], ast.ImportFrom) and body[0].module == "__future__"
                  and body[0].names[0].name == "annotations")
            self.assertTrue(ok, "%s lacks the __future__ import" % f)

    def test_parses_as_python_39(self):
        for f in FILES:
            ast.parse(f.read_text(encoding="utf-8"), feature_version=(3, 9))

    def test_imports_only_stdlib_or_magpie(self):
        for f in FILES:
            for name in imports(ast.parse(f.read_text(encoding="utf-8"))):
                top = name.split(".")[0]
                self.assertTrue(top == "magpie" or top in STDLIB,
                                "%s imports %s" % (f, name))

    def test_only_tools_imports_subprocess(self):
        for f in FILES:
            names = {n.split(".")[0] for n in imports(ast.parse(f.read_text(encoding="utf-8")))}
            if f.name == "tools.py":
                self.assertIn("subprocess", names)
            else:
                self.assertNotIn("subprocess", names, str(f))

    def test_no_network_modules_outside_fetch(self):
        # fetch.py is the one door to the network (a guarded, capped page fetch).
        for f in FILES:
            if f.name == "fetch.py":
                continue
            for name in imports(ast.parse(f.read_text(encoding="utf-8"))):
                for banned in BANNED:
                    self.assertFalse(name == banned or name.startswith(banned + "."),
                                     "%s imports %s" % (f, name))

    def test_no_cookie_file_flag(self):
        for f in FILES:
            self.assertIsNone(re.search(r"--cookies ", f.read_text(encoding="utf-8")), str(f))


if __name__ == "__main__":
    unittest.main()
