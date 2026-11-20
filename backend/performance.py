"""Small, dependency-free rolling latency telemetry for interactive services."""
from collections import defaultdict, deque
from time import perf_counter

_SAMPLES: dict[str, deque[int]] = defaultdict(lambda: deque(maxlen=120))


def started() -> float:
    return perf_counter()


def record(kind: str, start: float) -> None:
    _SAMPLES[kind].append(round((perf_counter() - start) * 1000))


def snapshot() -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    for kind, samples in _SAMPLES.items():
        values = sorted(samples)
        if values:
            result[kind] = {"calls": len(values), "last_ms": samples[-1], "avg_ms": round(sum(values) / len(values)), "p95_ms": values[min(len(values) - 1, round((len(values) - 1) * 0.95))]}
    return result
