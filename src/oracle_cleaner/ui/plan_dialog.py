"""删除计划确认对话框：展示 dry-run 预览，要求二次确认后才可执行。"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from ..core.models import DbTarget, DropPlan
from ..core.operations import execute_plan
from .workers import Worker


class PlanDialog(QDialog):
    """展示一个 DropPlan；只有输入确认文本并勾选目标核对后才能执行。"""

    def __init__(self, conn, plan: DropPlan, parent=None):
        super().__init__(parent)
        self._conn = conn
        self._plan = plan
        self._worker: Worker | None = None
        self.setWindowTitle("删除计划确认")
        self.setMinimumWidth(640)

        layout = QVBoxLayout(self)

        warning = QLabel(plan.confirm_prompt)
        warning.setWordWrap(True)
        warning.setStyleSheet("color: #b00020; font-weight: bold;")
        layout.addWidget(warning)

        preview = QPlainTextEdit(plan.preview())
        preview.setReadOnly(True)
        layout.addWidget(preview, 1)

        self._target_check = QCheckBox(f"我已核对目标实例：{plan.target_display}")
        layout.addWidget(self._target_check)

        row = QHBoxLayout()
        row.addWidget(QLabel(f"输入 {plan.expected_confirm_text} 以确认："))
        self._token_edit = QLineEdit()
        self._token_edit.setPlaceholderText(plan.expected_confirm_text)
        row.addWidget(self._token_edit, 1)
        layout.addLayout(row)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self._execute_btn = QPushButton("执行删除")
        self._execute_btn.setEnabled(False)
        cancel = QPushButton("取消")
        buttons.addWidget(cancel)
        buttons.addWidget(self._execute_btn)
        layout.addLayout(buttons)

        self._token_edit.textChanged.connect(self._update_enabled)
        self._target_check.toggled.connect(self._update_enabled)
        cancel.clicked.connect(self.reject)
        self._execute_btn.clicked.connect(self._on_execute)

    def _update_enabled(self):
        token_ok = (
            self._token_edit.text().strip().upper()
            == self._plan.expected_confirm_text
        )
        self._execute_btn.setEnabled(token_ok and self._target_check.isChecked())

    def _on_execute(self):
        self._execute_btn.setEnabled(False)
        self._worker = Worker(
            execute_plan, self._conn, self._plan,
            self._token_edit.text(), False,
        )
        self._worker.succeeded.connect(self._on_success)
        self._worker.failed.connect(self._on_failure)
        self._worker.start()

    def _on_success(self, results):
        QMessageBox.information(self, "执行完成", "\n".join(results))
        self.accept()

    def _on_failure(self, message: str):
        QMessageBox.critical(self, "执行失败", message)
        self._execute_btn.setEnabled(True)
