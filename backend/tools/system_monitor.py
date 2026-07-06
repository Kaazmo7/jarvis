import asyncio

import psutil

_TOP_PROCESSES = 5


def _format_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _get_stats() -> str:
    # Prime per-process CPU counters — the first cpu_percent() call always
    # returns 0.0; the real value is measured over the interval until the next.
    procs = [p for p in psutil.process_iter(["name", "memory_info"]) if p.pid != 0]
    for p in procs:
        try:
            p.cpu_percent()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    cpu = psutil.cpu_percent(interval=0.5)  # doubles as the per-process sampling window
    mem = psutil.virtual_memory()
    lines = [
        f"CPU: {cpu}%",
        f"RAM: {_format_bytes(mem.used)} / {_format_bytes(mem.total)} ({mem.percent}%)",
    ]
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue  # e.g. empty CD-ROM drive
        lines.append(
            f"Disk {part.device} {_format_bytes(usage.used)} / {_format_bytes(usage.total)} ({usage.percent}%)"
        )
    entries = []
    for p in procs:
        try:
            entries.append((p.cpu_percent(), p.info["name"] or "?", p.info["memory_info"]))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    entries.sort(key=lambda e: e[0], reverse=True)
    lines.append(f"Top {_TOP_PROCESSES} processes by CPU:")
    for cpu_pct, name, mem_info in entries[:_TOP_PROCESSES]:
        rss = mem_info.rss if mem_info else 0
        lines.append(f"  {name}: {cpu_pct:.1f}% CPU, {_format_bytes(rss)} RAM")
    return "\n".join(lines)


async def get_stats() -> str:
    return await asyncio.to_thread(_get_stats)
