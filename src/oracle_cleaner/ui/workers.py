"""后台工作线程：所有数据库调用都不能阻塞 UI 线程。"""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal


class Worker(QThread):
    """在后台线程执行一个函数，通过信号回传结果/错误。"""

    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, *args, parent=None):
        super().__init__(parent)
        self._fn = fn
        self._args = args

    def run(self):
        try:
            self.succeeded.emit(self._fn(*self._args))
        except Exception as exc:  # noqa: BLE001 - 后台线程统一兜底
            self.failed.emit(str(exc))
