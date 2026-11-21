import asyncio
import json
import unittest

from lite import quality

EVIDENCE = {"web": [{"source_id": 1, "title": "What’s New", "url": "https://docs.example/new",
                     "text": "PEP 701 lifts some restrictions:\nf\"This is the playlist: {\", \".join(songs)}\""}]}


def check(reply: dict, output):
    async def provider(*_args):
        return {"content": json.dumps(reply)}
    return asyncio.run(quality.review(provider, None, "key", "model", "Compare versions [1]", EVIDENCE, output))


class QualityTests(unittest.TestCase):
    def test_exact_quote_passes_after_quote_and_space_normalization(self):
        claim = {"claim": "Quotes can be reused", "supported": True,
                 "quote": "f“This is the playlist: {“, ”.join(songs)}”"}
        self.assertEqual(check({"passed": True, "issues": [], "claims": [claim]}, "Quotes can be reused [1]."), [])

    def test_a_quote_missing_from_the_sources_fails_even_when_the_reviewer_passed_it(self):
        claim = {"claim": "Before 3.12 you wrote def f[T]", "quote": "def f[T] was the old syntax", "supported": True}
        issues = check({"passed": True, "issues": [], "claims": [claim]}, "Old syntax was def f[T] [1].")
        self.assertEqual(issues, ["No exact supporting quote was found in the sources for: Before 3.12 you wrote def f[T]"])

    def test_unsupported_claims_and_empty_claim_lists_fail(self):
        claim = {"claim": "A heart suit is U+2764", "quote": "", "supported": False}
        self.assertEqual(check({"passed": True, "issues": [], "claims": [claim]}, "U+2764 [1]."),
                         ["Not supported by the sources: A heart suit is U+2764"])
        self.assertEqual(check({"passed": True, "issues": []}, "Fine [1]."),
                         ["The evidence check listed no claims, so nothing was verified against the sources."])

    def test_citation_issues_name_the_problem_and_the_opened_sources(self):
        self.assertIsNone(quality.citation_issue("Shown [1].", EVIDENCE))
        self.assertEqual(quality.citation_issue("See [the docs](https://docs.example/new).", EVIDENCE),
                         "The text has no [n] citations. Cite inline after each sourced claim, not only in a link "
                         "or footer. Opened sources: [1] What’s New.")
        self.assertEqual(quality.citation_issue("Shown [1] and [3].", EVIDENCE),
                         "These citation IDs match no opened source: [3]. Opened sources: [1] What’s New.")

    def test_a_broken_example_is_shown_the_matching_source_line(self):
        brief = '```python\nf"This is the playlist: {\\", \\".join(songs)}"\n```\n'
        issues = quality.code_issues(brief, EVIDENCE)
        self.assertEqual(len(issues), 1)
        self.assertTrue(issues[0].endswith('The source writes it exactly as: f"This is the playlist: {", ".join(songs)}"'))

    def test_python_examples_that_do_not_parse_are_reported(self):
        brief = ("Example [1]:\n\n  ```python\n  f\"{f\"{1+1}\"}}\"\n  ```\n\n"
                 "```python\nprint('ok')\n```\n\n```python\nx = (  # SyntaxError in 3.11\n```\n")
        issues = quality.code_issues({"brief": {"content": brief, "name": "b.md"}})
        self.assertEqual(len(issues), 1)
        self.assertTrue(issues[0].startswith("Python example 1 does not parse"))
