"""后台工作线程：所有数据库调用都不能阻塞 UI 线程。

Tkinter 只允许主线程操作控件，因此 Worker 在后台线程执行函数，
把结果放入队列，由主线程通过 after 轮询取出后再回调——
跨线程不直接触碰任何控件。
"""

from __future__ import annotations

import queue
import threading


class Worker:
    """在后台线程执行一个函数，结果/错误回传到 Tk 主线程的回调。"""

    _POLL_MS = 100

    def __init__(self, widget, fn, *args, on_success=None, on_failure=None):
        self._widget = widget
        self._fn = fn
        self._args = args
        self._on_success = on_success
        self._on_failure = on_failure
        self._events: queue.Queue = queue.Queue()

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="db-worker").start()
        self._poll()

    def _run(self):
        try:
            result = self._fn(*self._args)
        except Exception as exc:  # noqa: BLE001 - 后台线程统一兜底
            self._events.put(("failed", str(exc)))
        else:
            self._events.put(("succeeded", result))

    def _poll(self):
        try:
            kind, payload = self._events.get_nowait()
        except queue.Empty:
            self._widget.after(self._POLL_MS, self._poll)
            return
        if kind == "succeeded":
            if self._on_success is not None:
                self._on_success(payload)
        elif self._on_failure is not None:
            self._on_failure(payload)
