"""Minimal worker process scaffold for Phase 1.

Full arq queue & validation tasks are implemented starting in Phase 5.
"""

import asyncio
import os
import signal
import tempfile
from pathlib import Path


def get_heartbeat_path() -> Path:
    """Return path for the container liveness heartbeat file."""
    configured = os.getenv("WORKER_HEARTBEAT_PATH")
    if configured:
        return Path(configured)
    return Path(tempfile.gettempdir()) / "worker-healthy"


async def run_worker(
    stop_event: asyncio.Event | None = None,
    interval_seconds: float = 5.0,
) -> None:
    """Keep the worker container alive and refresh a local health marker."""
    heartbeat_file = get_heartbeat_path()
    heartbeat_file.parent.mkdir(parents=True, exist_ok=True)

    active_stop = stop_event or asyncio.Event()
    if stop_event is None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, active_stop.set)

    while not active_stop.is_set():
        heartbeat_file.write_text("ok", encoding="utf-8")
        try:
            await asyncio.wait_for(active_stop.wait(), timeout=interval_seconds)
        except TimeoutError:
            continue

    heartbeat_file.unlink(missing_ok=True)


def main() -> None:  # pragma: no cover
    """Entrypoint for the Phase 1 worker container."""
    asyncio.run(run_worker())


if __name__ == "__main__":  # pragma: no cover
    main()
