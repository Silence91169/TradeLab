"""Long runs in a background thread, with progress and a cancel button. Kept in memory only."""
import itertools
import logging
import threading
import time


class Cancelled(Exception):
    pass


class Job:
    def __init__(self, kind: str):
        self.id = f"{kind}-{next(_ids)}"
        self.kind, self.state, self.done, self.total, self.message = kind, "running", 0, 0, "Starting…"
        self.result, self.error, self.started = None, None, time.time()
        self._cancel = threading.Event()

    def progress(self, done: int, total: int, message: str = "") -> None:
        """Called by the work as it goes. Stops the work if the user pressed cancel."""
        if self._cancel.is_set():
            raise Cancelled()
        self.done, self.total = done, total
        if message:
            self.message = message

    def cancel(self) -> None:
        self._cancel.set()
        if self.state == "running":
            self.message = "Stopping…"

    def view(self) -> dict:
        return {"id": self.id, "kind": self.kind, "state": self.state, "done": self.done, "total": self.total,
                "message": self.message, "result": self.result, "error": self.error,
                "seconds": round(time.time() - self.started, 1)}


_ids = itertools.count(1)
_jobs: dict[str, Job] = {}
_lock = threading.Lock()
KEEP = 20


def start(kind: str, work) -> Job:
    """Run work(job) in the background. work returns the result or raises ValueError for user errors."""
    job = Job(kind)
    with _lock:
        _jobs[job.id] = job
        for old in sorted(_jobs.values(), key=lambda j: j.started)[:-KEEP]:
            if old.state != "running":
                _jobs.pop(old.id, None)

    def run():
        try:
            job.result = work(job)
            job.state, job.message = "done", "Finished"
        except Cancelled:
            job.state, job.message = "cancelled", "Stopped. Nothing was saved."
        except ValueError as e:
            job.state, job.error = "error", str(e)
        except Exception as e:  # noqa: BLE001 - shown to the user as one plain sentence
            logging.getLogger("tradelab").exception("Job failed")
            job.state = "error"
            job.error = str(e) if e.__class__.__name__ == "DataError" else (
                "Something went wrong while testing. Try again; if it keeps happening, check the terminal running start.sh.")

    threading.Thread(target=run, daemon=True).start()
    return job


def get(job_id: str) -> Job:
    job = _jobs.get(job_id)
    if job is None:
        raise ValueError("That run is not known (it may have finished long ago, or the server restarted). Start it again.")
    return job
