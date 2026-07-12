"""Milestone AS — task-planning eval: does the update_plan checklist raise
multi-step task-completion enough to earn its extra rounds/tokens on CPU?

Each case in task_planning.jsonl is a compound goal plus the set of tools that
must all be called for it to count as complete. We run the REAL autonomous task
loop (real registry, real model, real _select_tools-free ungated tool set) twice
per case — once with task_planning_enabled off, once on — and score completion
as `expected_tools ⊆ tools the model actually called`.

Tools are STUBBED to return "OK": we are measuring the model's step sequencing
and follow-through, not real side effects, so the eval is safe to run
unattended and can't send email / write files / hit the network. update_plan is
handled inside the loop (not via _run_tool), so the stub leaves planning intact.

Like run_evals.py this is deliberately NOT a pytest — it needs the live model
and is slow (each round is minutes on CPU). Run it to decide whether AS ships on
CPU or waits for Milestone P's GPU re-baseline:

    cd backend && python evals/run_task_planning_evals.py

Prints an off-vs-on completion table and writes a timestamped JSON to
evals/results/ (gitignored). The dataset is committed; results are not.
"""
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agent  # noqa: E402
import memory  # noqa: E402
from config import get_settings  # noqa: E402

_DATASET = Path(__file__).resolve().parent / "task_planning.jsonl"
_RESULTS_DIR = Path(__file__).resolve().parent / "results"


def load_cases(path: Path = _DATASET) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


async def _stub_tool(name: str, args: dict) -> str:
    """Stand in for every real tool so the loop runs without side effects — the
    model's sequencing is what we score, not whether the tool truly succeeded."""
    return "OK"


def complete(expected: list[str], trace: list[str]) -> bool:
    """A run completes when the model called every expected tool at least once."""
    return set(expected) <= set(trace)


async def _run_case(prompt: str, settings) -> list[str]:
    trace: list[str] = []
    await agent._autonomous_task_loop(prompt, settings, trace)
    return trace


async def main() -> int:
    await memory.init_db()
    agent._run_tool = _stub_tool  # loop looks the name up in module globals at call time

    base = get_settings()
    off = base.model_copy(update={"task_planning_enabled": False})
    on = base.model_copy(update={"task_planning_enabled": True})
    cases = load_cases()

    model = agent._resolve_model(base)
    print(f"\nRunning {len(cases)} task-planning cases on {model} (off vs on)\n")
    print(f"{'OFF':>4} {'ON':>4}  {'CALLS off/on':<14} GOAL")
    print("-" * 88)

    results = []
    off_done = on_done = 0
    for case in cases:
        try:
            off_trace = await _run_case(case["prompt"], off)
            on_trace = await _run_case(case["prompt"], on)
        except Exception as e:  # a case erroring shouldn't abort the batch
            off_trace, on_trace = [f"<error: {e}>"], [f"<error: {e}>"]
        off_ok = complete(case["expected_tools"], off_trace)
        on_ok = complete(case["expected_tools"], on_trace)
        off_done += off_ok
        on_done += on_ok
        print(
            f"{'OK' if off_ok else 'XX':>4} {'OK' if on_ok else 'XX':>4}  "
            f"{f'{len(off_trace)}/{len(on_trace)}':<14} {case['prompt'][:52]}"
        )
        results.append(
            {**case, "off_trace": off_trace, "on_trace": on_trace, "off_complete": off_ok, "on_complete": on_ok}
        )

    n = len(cases) or 1
    print("-" * 88)
    print(f"\nplanning OFF: {off_done}/{len(cases)} complete ({off_done / n:.0%})")
    print(f"planning ON:  {on_done}/{len(cases)} complete ({on_done / n:.0%})")
    print(f"delta: {on_done - off_done:+d} cases\n")

    _RESULTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = _RESULTS_DIR / f"task_planning-{stamp}.json"
    out.write_text(
        json.dumps(
            {
                "model": model,
                "provider": base.llm_provider,
                "ran_at": datetime.now().isoformat(timespec="seconds"),
                "off_complete": off_done,
                "on_complete": on_done,
                "total": len(cases),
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
