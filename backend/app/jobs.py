"""Long runs in a background thread, with progress and a cancel button. Kept in memory only."""
import logging
import secrets
import threading
import time


class Cancelled(Exception):
    pass


class TooLong(Cancelled):
    pass


class Job:
    def __init__(self, kind: str, owner: str = "", seconds: float | None = None):
        # unguessable, so nobody can look at or stop a run by counting
        self.id = f"{kind}-{secrets.token_urlsafe(12)}"
        self.kind, self.state, self.done, self.total, self.message = kind, "running", 0, 0, "Starting…"
        self.result, self.error, self.started = None, None, time.time()
        self.owner, self.seconds = owner, seconds
        self._cancel = threading.Event()

    def progress(self, done: int, total: int, message: str = "") -> None:
        """Called by the work as it goes. Stops the work if the user pressed cancel or it ran too long."""
        if self._cancel.is_set():
            raise Cancelled()
        if self.seconds and time.time() - self.started > self.seconds:
            raise TooLong()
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


_jobs: dict[str, Job] = {}
_lock = threading.Lock()
KEEP = 20


def running(owner: str | None = None) -> int:
    """Runs still going (of one owner, or of everyone)."""
    with _lock:
        return sum(j.state == "running" and (owner is None or j.owner == owner) for j in _jobs.values())


def start(kind: str, work, owner: str = "", seconds: float | None = None, internal: str | None = None) -> Job:
    """Run work(job) in the background. work returns the result or raises ValueError for user errors."""
    job = Job(kind, owner, seconds)
    with _lock:
        _jobs[job.id] = job
        for old in sorted(_jobs.values(), key=lambda j: j.started)[:-KEEP]:
            if old.state != "running":
                _jobs.pop(old.id, None)

    def run():
        try:
            job.result = work(job)
            job.state, job.message = "done", "Finished"
        except TooLong:
            job.state, job.message = "cancelled", (f"Stopped after {round(job.seconds / 60)} minutes, the most one run "
                                                    "may take here. Try fewer days or stocks.")
        except Cancelled:
            job.state, job.message = "cancelled", "Stopped. Nothing was saved."
        except ValueError as e:
            job.state, job.error = "error", str(e)
        except Exception as e:  # noqa: BLE001 - shown to the user as one plain sentence
            logging.getLogger("tradelab").exception("Job failed")
            job.state = "error"
            job.error = str(e) if e.__class__.__name__ == "DataError" else internal or (
                "Something went wrong while testing. Try again; if it keeps happening, check the terminal running start.sh.")

    threading.Thread(target=run, daemon=True).start()
    return job


def get(job_id: str, owner: str | None = None) -> Job:
    """The run with this id. With an owner (the public demo), only that owner's runs exist."""
    job = _jobs.get(job_id)
    if job is None or (owner is not None and job.owner != owner):
        raise ValueError("That run is not known (it may have finished long ago, or the server restarted). Start it again.")
    return job
