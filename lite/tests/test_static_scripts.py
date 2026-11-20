"""The browser modules are not exercised by the Python tests, so at least parse them."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "static"


@unittest.skipIf(shutil.which("node") is None, "Node.js is not installed")
class StaticScriptTests(unittest.TestCase):
    def test_every_module_parses(self):
        with tempfile.TemporaryDirectory() as folder:
            for script in sorted(STATIC.glob("*.js")):
                with self.subTest(script=script.name):
                    # .mjs so node parses the file as an ES module, like the browser does.
                    module = Path(folder) / (script.stem + ".mjs")
                    module.write_bytes(script.read_bytes())
                    result = subprocess.run(["node", "--check", str(module)], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
