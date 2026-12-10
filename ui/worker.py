"""Background work without ever blocking Tk's mainloop.

Every yt_dlp call and network request runs on a small pool of daemon worker
threads. Each worker hands its result back by queueing a callback, and the
main thread runs those callbacks from a root.after() pump, so Tk is only
ever touched from the main thread. Daemon threads mean a slow network call
can never keep the app alive after the window is closed.
"""

from __future__ import annotations

import queue
import threading

POLL_MS = 30


class Worker:
    def __init__(self, root, threads: int = 6):
        self.root = root
        self._tasks: queue.Queue = queue.Queue()
        self._results: queue.Queue = queue.Queue()
        self._closed = False
        for i in range(threads):
            threading.Thread(target=self._run, name=f"worker-{i}", daemon=True).start()
        self.root.after(POLL_MS, self._pump)

    def submit(self, fn, *args, on_ok=None, on_err=None, group=None):
        """Queue fn(*args). `group` lets cancel_pending() drop only one
        page's jobs (e.g. a new search mustn't cancel home page thumbnails)."""
        self._tasks.put((fn, args, on_ok, on_err, group))

    def cancel_pending(self, group=None):
        """Drop queued (not yet started) jobs: all of them, or one group's."""
        keep = []
        try:
            while True:
                task = self._tasks.get_nowait()
                if group is not None and task[4] != group:
                    keep.append(task)
        except queue.Empty:
            pass
        for task in keep:
            self._tasks.put(task)

    def close(self):
        self._closed = True
        self.cancel_pending()

    def _run(self):
        while True:
            fn, args, on_ok, on_err, _group = self._tasks.get()
            if self._closed:
                continue
            try:
                result = fn(*args)
            except BaseException as exc:  # noqa: BLE001 - shown to the user
                if on_err:
                    self._results.put((on_err, exc))
            else:
                if on_ok:
                    self._results.put((on_ok, result))

    def _pump(self):
        if self._closed:
            return
        try:
            for _ in range(50):
                callback, value = self._results.get_nowait()
                try:
                    callback(value)
                except Exception as exc:  # noqa: BLE001
                    self.root.report_callback_exception(type(exc), exc, exc.__traceback__)
        except queue.Empty:
            pass
        self.root.after(POLL_MS, self._pump)
