"""Milestone AO — tool-selection eval harness (the Milestone P prerequisite).

Runs each case in tool_selection.jsonl through one *real* chat round — real tool
registry, real _select_tools keyword gating, tool_choice=auto — against the live
configured model, then scores the tool the model actually chose against the
case's expected tool. This is deliberately NOT a pytest (it needs the live model
and is slow); pytest covers only the model-free scorer in test_llm_metrics.py.

Run it to measure a model before/after a swap (Milestone P's GPU re-baseline):

    cd backend && python evals/run_evals.py

Prints a pass/fail table and writes a timestamped JSON to evals/results/ (which
is gitignored) so before/after is a plain file diff. The dataset is committed;
the results are not.
"""
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

# Run as `python evals/run_evals.py` from backend/ — put backend on the path so
# the app modules import.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agent  # noqa: E402
import llm  # noqa: E402
import memory  # noqa: E402
from config import get_settings  # noqa: E402

_DATASET = Path(__file__).resolve().parent / "tool_selection.jsonl"
_RESULTS_DIR = Path(__file__).resolve().parent / "results"


def load_cases(path: Path = _DATASET) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def chosen_tool(response) -> str | None:
    """First tool the model called in a completion response, or None for a
    text-only reply. Pure — the model-free scorer test drives it with canned
    FakeResponses."""
    msg = response.choices[0].message
    if not getattr(msg, "tool_calls", None):
        return None
    return msg.tool_calls[0].function.name


def grade(expected: str, chosen: str | None) -> bool:
    """A case passes when the model chose the expected tool — or chose no tool
    for an expected 'none' (small talk)."""
    if expected == "none":
        return chosen is None
    return chosen == expected


async def _run_case(prompt: str, settings) -> str | None:
    system = await agent._build_system_prompt("__evals__")
    kwargs: dict = {
        "model": agent._resolve_model(settings),
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "tools": agent._select_tools(agent._gate_text(prompt, [])),
        "tool_choice": "auto",
    }
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
        kwargs["keep_alive"] = agent._OLLAMA_KEEP_ALIVE
    response = await llm.acomplete(kwargs, "eval")
    return chosen_tool(response)


async def main() -> int:
    await memory.init_db()
    settings = get_settings()
    cases = load_cases()

    results = []
    passed = 0
    print(f"\nRunning {len(cases)} tool-selection cases on {agent._resolve_model(settings)}\n")
    print(f"{'':2} {'EXPECTED':<18} {'CHOSEN':<18} PROMPT")
    print("-" * 88)
    for case in cases:
        try:
            chosen = await _run_case(case["prompt"], settings)
        except Exception as e:
            chosen = f"<error: {e}>"
        ok = grade(case["expected"], chosen if not str(chosen).startswith("<error") else None)
        passed += ok
        mark = "OK" if ok else "XX"
        print(f"{mark:2} {case['expected']:<18} {str(chosen):<18} {case['prompt'][:44]}")
        results.append({**case, "chosen": chosen, "passed": ok})

    score = passed / len(cases) if cases else 0.0
    print("-" * 88)
    print(f"\n{passed}/{len(cases)} passed ({score:.0%})\n")

    _RESULTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = _RESULTS_DIR / f"tool_selection-{stamp}.json"
    out.write_text(
        json.dumps(
            {
                "model": agent._resolve_model(settings),
                "provider": settings.llm_provider,
                "ran_at": datetime.now().isoformat(timespec="seconds"),
                "passed": passed,
                "total": len(cases),
                "score": score,
                "cases": results,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
