"""Background job executor with live progress tracking for heavy 1-Px Line Studio tasks (Q1)."""

from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, Optional


@dataclass
class JobState:
    job_id: str
    status: str = "queued"   # queued | running | done | error
    progress: int = 0
    message: str = "Queued…"
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        return payload


class OnePxJobManager:
    """Thread-pool worker queue keeping Flask UI responsive for 6000x20000 grids."""

    def __init__(self, max_workers: int = 2) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="onepx")
        self._lock = threading.Lock()
        self._jobs: Dict[str, JobState] = {}

    def submit(self, fn: Callable[[Callable[[int, str], None]], Dict[str, Any]]) -> str:
        job_id = uuid.uuid4().hex[:12]
        state = JobState(job_id=job_id, status="queued", progress=0, message="Queued…")
        with self._lock:
            self._jobs[job_id] = state
            if len(self._jobs) > 40:
                oldest = next(iter(self._jobs))
                if oldest != job_id:
                    self._jobs.pop(oldest, None)

        def _update(pct: int, msg: str) -> None:
            with self._lock:
                st = self._jobs.get(job_id)
                if st:
                    st.progress = max(0, min(100, int(pct)))
                    st.message = str(msg)

        def _run() -> None:
            with self._lock:
                state.status = "running"
                state.message = "Processing…"
            try:
                res = fn(_update)
                with self._lock:
                    state.status = "done"
                    state.progress = 100
                    state.message = "Complete"
                    state.result = res
            except Exception as exc:  # pragma: no cover - surfaced to API caller
                with self._lock:
                    state.status = "error"
                    state.error = str(exc)
                    state.message = f"Failed: {exc}"

        self._executor.submit(_run)
        return job_id

    def get(self, job_id: str) -> JobState:
        with self._lock:
            if job_id not in self._jobs:
                raise KeyError(f"Job '{job_id}' not found.")
            return self._jobs[job_id]
