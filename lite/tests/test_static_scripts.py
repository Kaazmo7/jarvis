"""Smoke checks for the Lite browser modules."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "static"


@unittest.skipIf(shutil.which("node") is None, "Node.js is not installed")
class StaticScriptTests(unittest.TestCase):
    def test_direct_launch_detection_keeps_other_excel_questions_in_chat(self):
        cases = {
            "Can you open excel for me?": ["excel", "Microsoft Excel"],
            "Please launch File Explorer.": ["explorer", "File Explorer"],
            "How do I open Excel?": None,
            "Open Excel and email the file.": None,
        }
        with tempfile.TemporaryDirectory() as folder:
            shutil.copyfile(STATIC / "computer-use.js", Path(folder, "computer-use.mjs"))
            result = subprocess.run(
                ["node", "--input-type=module"], cwd=folder, capture_output=True, text=True,
                input='import { appLaunchRequest } from "./computer-use.mjs";\n'
                      + "console.log(JSON.stringify(" + json.dumps(list(cases)) + ".map(appLaunchRequest)));",
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), list(cases.values()))

    def test_assistant_markdown_formats_prose_without_active_content(self):
        source = """**Summary** and *details*

- First
- Second with `code`

```html
<button>Example</button>
```

| Item | Count |
| --- | --- |
| A | 2 |

<button>Raw HTML</button>
[source](https://example.org) ![photo](/image.png) <https://example.org>
"""
        with tempfile.TemporaryDirectory() as folder:
            # The browser loads .js as ES modules. Set the same mode for Node.
            Path(folder, "package.json").write_text('{"type":"module"}')
            shutil.copy(STATIC / "markdown.js", folder)
            shutil.copytree(STATIC / "vendor", Path(folder, "vendor"))
            result = subprocess.run(
                ["node", "--input-type=module"], cwd=folder, capture_output=True, text=True,
                input='import { renderMarkdown } from "./markdown.js";\n'
                      + "console.log(renderMarkdown(" + json.dumps(source) + "));",
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        html = result.stdout
        for fragment in ("<strong>Summary</strong>", "<em>details</em>", "<li>First</li>",
                         "<code>code</code>", "<pre><code", "<th>Item</th>", "<td>2</td>",
                         "&lt;button&gt;Example&lt;/button&gt;", "&lt;button&gt;Raw HTML&lt;/button&gt;"):
            self.assertIn(fragment, html)
        self.assertNotRegex(html, r"<(?:a|img|button)\b")
        self.assertIn("https://example.org", html)
        self.assertIn("/image.png", html)

    def test_every_module_parses(self):
        with tempfile.TemporaryDirectory() as folder:
            for script in sorted(STATIC.glob("*.js")):
                with self.subTest(script=script.name):
                    # .mjs so node parses the file as an ES module, like the browser does.
                    module = Path(folder) / (script.stem + ".mjs")
                    module.write_bytes(script.read_bytes())
                    result = subprocess.run(["node", "--check", str(module)], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
