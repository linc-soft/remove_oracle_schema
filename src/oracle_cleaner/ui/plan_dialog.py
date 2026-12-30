"""删除计划确认对话框：展示 dry-run 预览，要求二次确认后才可执行。"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from ..core.models import DropPlan
from ..core.operations import execute_plan
from .workers import Worker


class PlanDialog(tk.Toplevel):
    """展示一个 DropPlan；只有输入确认文本并勾选目标核对后才能执行。

    模态对话框：调用方用 wait_window() 等待关闭，读取 self.result
    判断是否已执行删除（True 表示执行成功，需刷新列表）。
    """

    def __init__(self, parent, conn, plan: DropPlan):
        super().__init__(parent)
        self._conn = conn
        self._plan = plan
        self._worker: Worker | None = None
        self.result = False
        self.title("删除计划确认")
        self.minsize(640, 420)

        frame = ttk.Frame(self, padding=10)
        frame.pack(fill="both", expand=True)

        warning = ttk.Label(
            frame, text=plan.confirm_prompt,
            wraplength=600, foreground="#b00020", font=("", 10, "bold"),
        )
        warning.pack(fill="x")

        # 预览文本固定只读，用灰色背景与可编辑输入区分
        preview_box = ttk.Frame(frame)
        preview_box.pack(fill="both", expand=True, pady=(8, 8))
        preview = tk.Text(
            preview_box, height=14, wrap="none", state="disabled",
            background="#f5f5f5",
        )
        preview_scroll = ttk.Scrollbar(preview_box, orient="vertical", command=preview.yview)
        preview.configure(yscrollcommand=preview_scroll.set)
        preview_scroll.pack(side="right", fill="y")
        preview.pack(side="left", fill="both", expand=True)
        preview.insert("1.0", plan.preview())
        preview.configure(state="disabled")

        self._target_check_var = tk.BooleanVar(value=False)
        self._target_check = ttk.Checkbutton(
            frame,
            text=f"我已核对目标实例：{plan.target_display}",
            variable=self._target_check_var,
        )
        self._target_check_var.trace_add("write", lambda *_: self._update_enabled())
        self._target_check.pack(anchor="w", pady=(0, 6))

        token_row = ttk.Frame(frame)
        token_row.pack(fill="x")
        ttk.Label(token_row, text=f"输入 {plan.expected_confirm_text} 以确认：").pack(side="left")
        self._token_var = tk.StringVar()
        self._token_var.trace_add("write", lambda *_: self._update_enabled())
        self._token_edit = ttk.Entry(token_row, textvariable=self._token_var)
        self._token_edit.pack(side="left", fill="x", expand=True, padx=(6, 0))

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(10, 0))
        self._execute_btn = ttk.Button(
            buttons, text="执行删除", command=self._on_execute, state="disabled"
        )
        cancel_btn = ttk.Button(buttons, text="取消", command=self._cancel)
        # 主操作（执行删除）靠窗口最右，取消在其左侧
        self._execute_btn.pack(side="right")
        cancel_btn.pack(side="right", padx=(0, 6))

        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda _e: self._cancel())

        self.transient(parent)
        if parent.winfo_viewable():
            # 父窗口可见时才设为模态；wait_visibility 在父窗口隐藏时会永久阻塞
            self.wait_visibility()
            self.grab_set()
        self._token_edit.focus_set()

    def _update_enabled(self):
        token_ok = (
            self._token_var.get().strip().upper() == self._plan.expected_confirm_text
        )
        state = "normal" if token_ok and self._target_check_var.get() else "disabled"
        self._execute_btn.configure(state=state)

    def _on_execute(self):
        self._execute_btn.configure(state="disabled")
        self._worker = Worker(
            self, execute_plan, self._conn, self._plan,
            self._token_var.get(), False,
            on_success=self._on_success,
            on_failure=self._on_failure,
        )
        self._worker.start()

    def _on_success(self, results):
        messagebox.showinfo("执行完成", "\n".join(results), parent=self)
        self.result = True
        self.destroy()

    def _on_failure(self, message: str):
        messagebox.showerror("执行失败", message, parent=self)
        self._execute_btn.configure(state="normal")

    def _cancel(self):
        if self._worker is not None:
            return  # 删除执行中不允许取消关闭
        self.destroy()
