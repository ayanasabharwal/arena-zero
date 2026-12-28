"""Background jobs for the lab: one at a time, run in a worker thread, polled by the UI."""

from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from fastapi import HTTPException

from app.surveillance.adaptive import LAB_DIR, LATEST_MODEL_PATH, SuspicionModel

HERE = Path(__file__).parent
SAMPLE_PATH = HERE / "sample_results.json"
SAMPLES = {
    "arms_race": (LAB_DIR / "latest.json", SAMPLE_PATH),
    "evaluation": (LAB_DIR / "evaluation_latest.json", HERE / "sample_evaluation.json"),
    "execution": (LAB_DIR / "execution_latest.json", HERE / "sample_execution.json"),
    "rl": (LAB_DIR / "rl_latest.json", HERE / "sample_rl.json"),
    "allcosts": (LAB_DIR / "allcosts_latest.json", HERE / "sample_allcosts.json"),
    "memory": (LAB_DIR / "memory_latest.json", HERE / "sample_memory.json"),
}

# A job function takes a progress callback and returns (results, saved_path).
JobFn = Callable[[Callable[[float, str], None]], dict]


class LabJobs:
    """Tracks jobs in memory; finished results are also written to ``data/lab``."""

    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def running(self) -> dict | None:
        """The job currently running, if any."""
        return next((j for j in self.jobs.values() if j["status"] == "running"), None)

    def start_job(self, kind: str, params: dict, fn: JobFn) -> dict:
        """Start ``fn`` in the background unless another job is running."""
        if self.running() is not None:
            raise HTTPException(409, "A lab job is already running. Wait for it to finish.")
        job_id = uuid.uuid4().hex[:8]
        job = {
            "id": job_id,
            "kind": kind,
            "status": "running",
            "progress": 0.0,
            "message": "Starting…",
            "config": params,
            "started": time.time(),
            "results": None,
            "error": None,
        }
        self.jobs[job_id] = job

        def progress(frac: float, msg: str) -> None:
            with self._lock:
                job["progress"] = round(min(1.0, frac), 4)
                job["message"] = msg

        def work() -> None:
            try:
                results = fn(progress)
                with self._lock:
                    job["results"] = results
                    job["status"] = "done"
                    job["progress"] = 1.0
                    job["message"] = f"Finished in {results.get('elapsed_s', 0):.0f}s"
            except Exception as exc:  # report any failure to the UI instead of dying silently
                with self._lock:
                    job["status"] = "error"
                    job["error"] = f"{type(exc).__name__}: {exc}"

        asyncio.get_event_loop().run_in_executor(None, work)
        return {"id": job_id, "status": "running", "kind": kind}

    def start(self, params: dict) -> dict:
        """Start an arms race (kept for the original endpoint)."""
        from app.lab.armsrace import ArmsRaceConfig, run_arms_race, save_results

        cfg = ArmsRaceConfig(**params)
        problem = cfg.validate()
        if problem:
            raise HTTPException(422, problem)

        def fn(progress: Callable[[float, str], None]) -> dict:
            results = run_arms_race(cfg, progress)
            save_results(results)
            return results

        return self.start_job("arms_race", params, fn)

    def get(self, job_id: str) -> dict:
        """A job's state (results included once done)."""
        job = self.jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "No such job (jobs are forgotten when the server restarts).")
        with self._lock:
            out = dict(job)
        out["elapsed_s"] = round(time.time() - job["started"], 1)
        return out

    def latest(self, kind: str = "arms_race") -> dict:
        """The newest saved results of a kind, or the example run that ships with the code."""
        if kind not in SAMPLES:
            raise HTTPException(404, f"Unknown lab result kind: {kind}")
        for path in SAMPLES[kind]:
            if path.exists():
                return json.loads(path.read_text())
        raise HTTPException(404, "Nothing has been run yet.")

    def model_summary(self) -> dict:
        """Which surveillance model live sessions load, and its key settings."""
        model = SuspicionModel.load()
        source = "latest benchmark" if LATEST_MODEL_PATH.exists() else "shipped default"
        return {
            "source": source,
            "version": model.version,
            "threshold": round(model.threshold, 4),
            "critical": round(model.critical, 4),
            "guards": model.guards,
            "weights": {k: round(v, 3) for k, v in model.weights.items()},
            "trained_on": model.trained_on,
        }
