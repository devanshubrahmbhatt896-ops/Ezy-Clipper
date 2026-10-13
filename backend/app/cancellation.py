import logging
import os
import signal
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional, Set

logger = logging.getLogger("clipper.cancellation")


class JobCancelledError(Exception):
    """Raised when a running job is cancelled by the user."""

    def __init__(self, job_id: str, message: str = "Job was cancelled by user request."):
        self.job_id = job_id
        self.message = message
        super().__init__(f"Job {job_id} cancelled: {message}")


class CancellationRegistry:
    """Thread-safe registry of cancellation events and active subprocesses keyed by job_id."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cancel_events: Dict[str, threading.Event] = {}
        self._active_processes: Dict[str, Set[subprocess.Popen]] = {}
        self._cancelled_jobs: Set[str] = set()

    def get_or_create_cancel_event(self, job_id: str) -> threading.Event:
        with self._lock:
            if job_id not in self._cancel_events:
                self._cancel_events[job_id] = threading.Event()
            return self._cancel_events[job_id]

    def is_cancelled(self, job_id: str) -> bool:
        with self._lock:
            if job_id in self._cancelled_jobs:
                return True
            event = self._cancel_events.get(job_id)
            return event.is_set() if event else False

    def check_cancelled(self, job_id: str):
        if self.is_cancelled(job_id):
            raise JobCancelledError(job_id)

    def register_process(self, job_id: str, proc: subprocess.Popen):
        with self._lock:
            if job_id not in self._active_processes:
                self._active_processes[job_id] = set()
            self._active_processes[job_id].add(proc)

    def unregister_process(self, job_id: str, proc: subprocess.Popen):
        with self._lock:
            procs = self._active_processes.get(job_id)
            if procs and proc in procs:
                procs.discard(proc)

    def request_cancellation(self, job_id: str) -> bool:
        """
        Signal cancellation for job_id, terminate any active subprocesses,
        and mark as cancelled.
        """
        procs_to_terminate: List[subprocess.Popen] = []
        with self._lock:
            self._cancelled_jobs.add(job_id)
            if job_id not in self._cancel_events:
                self._cancel_events[job_id] = threading.Event()
            self._cancel_events[job_id].set()

            procs = self._active_processes.get(job_id, set())
            procs_to_terminate = list(procs)

        logger.info("Cancellation signalled for job %s. Terminating %d owned processes.", job_id, len(procs_to_terminate))

        # Terminate owned child processes safely
        for proc in procs_to_terminate:
            try:
                if proc.poll() is None:
                    proc.terminate()
            except Exception as exc:
                logger.warning("Error terminating process for job %s: %exc", job_id, exc)

        # Brief grace period, then force kill if still alive
        if procs_to_terminate:
            time.sleep(0.3)
            for proc in procs_to_terminate:
                try:
                    if proc.poll() is None:
                        proc.kill()
                except Exception:
                    pass

        return True

    def clear_job(self, job_id: str):
        with self._lock:
            self._cancel_events.pop(job_id, None)
            self._active_processes.pop(job_id, None)


cancellation_registry = CancellationRegistry()


def run_cancellable_subprocess(
    cmd: List[str],
    job_id: Optional[str] = None,
    timeout: Optional[float] = None,
    cwd: Optional[str] = None,
    check: bool = False,
    **kwargs,
) -> subprocess.CompletedProcess:
    """
    Execute subprocess with cooperative cancellation and process tracking.
    Periodically checks if job_id was cancelled.
    """
    if job_id:
        cancellation_registry.check_cancelled(job_id)

    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **kwargs,
    )

    if job_id:
        cancellation_registry.register_process(job_id, proc)

    start_time = time.monotonic()
    poll_interval = 0.5

    try:
        while True:
            if job_id and cancellation_registry.is_cancelled(job_id):
                try:
                    proc.terminate()
                    time.sleep(0.2)
                    if proc.poll() is None:
                        proc.kill()
                except Exception:
                    pass
                raise JobCancelledError(job_id)

            remaining_timeout = None
            if timeout is not None:
                elapsed = time.monotonic() - start_time
                if elapsed >= timeout:
                    try:
                        proc.terminate()
                        time.sleep(0.2)
                        if proc.poll() is None:
                            proc.kill()
                    except Exception:
                        pass
                    raise subprocess.TimeoutExpired(cmd, timeout)
                remaining_timeout = min(poll_interval, timeout - elapsed)
            else:
                remaining_timeout = poll_interval

            try:
                stdout, stderr = proc.communicate(timeout=remaining_timeout)
                ret = proc.returncode
                res = subprocess.CompletedProcess(
                    args=cmd,
                    returncode=ret,
                    stdout=stdout,
                    stderr=stderr,
                )
                if check and ret != 0:
                    raise subprocess.CalledProcessError(ret, cmd, output=stdout, stderr=stderr)
                return res
            except subprocess.TimeoutExpired:
                # Timed out during this slice: continue loop to check cancellation
                continue
    finally:
        if job_id:
            cancellation_registry.unregister_process(job_id, proc)
