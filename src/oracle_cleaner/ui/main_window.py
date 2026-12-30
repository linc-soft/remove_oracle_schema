"""主窗口：连接表单 + 用户/表空间浏览 + 删除入口。"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

import oracledb

from ..core import inspector
from ..core.models import DbTarget
from ..core.safety import (
    OccupiedTablespaceError,
    assert_tablespace_not_in_use,
    build_drop_tablespace_plan,
    build_drop_user_plan,
    select_exclusive_tablespaces,
)
from .plan_dialog import PlanDialog
from .workers import Worker


class PlaceholderEntry(ttk.Entry):
    """未输入内容时显示灰色占位提示；get() 只返回用户真实输入。"""

    def __init__(self, master, placeholder: str, **kwargs):
        self._placeholder = placeholder
        self._empty = True
        super().__init__(master, **kwargs)
        self._show_placeholder()
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)

    def _show_placeholder(self):
        self._empty = True
        self.delete(0, "end")
        self.insert(0, self._placeholder)
        self.configure(foreground="grey")

    def _on_focus_in(self, _event):
        if self._empty:
            self._empty = False
            self.delete(0, "end")
            self.configure(foreground="")

    def _on_focus_out(self, _event):
        if not super().get():
            self._show_placeholder()

    def get(self) -> str:  # noqa: A003 - 与 ttk.Entry 同名，返回真实输入
        if self._empty:
            return ""
        return super().get()


class CellTooltip:
    """鼠标悬停 Treeview 单元格时，弹出完整内容的气泡（长数据文件路径）。"""

    _MIN_LEN = 20  # 短文本不提示，避免噪音

    def __init__(self, widget: ttk.Treeview):
        self._widget = widget
        self._tip: tk.Toplevel | None = None
        self._tip_text = ""
        widget.bind("<Motion>", self._on_motion)
        widget.bind("<Leave>", lambda _e: self._hide())

    def _on_motion(self, event):
        row = self._widget.identify_row(event.y)
        column = self._widget.identify_column(event.x)
        text = str(self._widget.set(row, column)) if row and column else ""
        if text == self._tip_text:
            return
        self._hide()
        if len(text) < self._MIN_LEN:
            return
        self._tip_text = text
        self._tip = tip = tk.Toplevel(self._widget)
        tip.wm_overrideredirect(True)
        tip.wm_geometry(f"+{event.x_root + 12}+{event.y_root + 12}")
        tk.Label(
            tip, text=text, background="#ffffe0", relief="solid",
            borderwidth=1, justify="left", wraplength=520, padx=4, pady=2,
        ).pack()

    def _hide(self):
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None
        self._tip_text = ""


class MainWindow:
    """组装根窗口并接管全部交互逻辑。"""

    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("Oracle Schema 清理工具")
        root.geometry("900x600")
        root.minsize(760, 480)

        self._conn = None
        self._worker: Worker | None = None
        self._target: DbTarget | None = None

        # ---- 状态栏（最先 pack，占住底部）----
        self._status_var = tk.StringVar(value="未连接")
        ttk.Label(
            root, textvariable=self._status_var, anchor="w", padding=(8, 3)
        ).pack(side="bottom", fill="x")
        ttk.Separator(root, orient="horizontal").pack(side="bottom", fill="x")

        # ---- 连接区 ----
        conn_box = ttk.LabelFrame(
            root, text="连接目标（删除动作会回显并核对以下信息）", padding=8
        )
        conn_box.columnconfigure(1, weight=1)
        conn_box.columnconfigure(3, weight=1)

        self._host_edit = ttk.Entry(conn_box)
        self._host_edit.insert(0, "localhost")
        self._port_spin = ttk.Spinbox(conn_box, from_=1, to=65535, width=8)
        self._port_spin.set(1521)
        self._service_edit = PlaceholderEntry(conn_box, "服务名或 SID，如 ORCLPDB1")
        self._user_edit = ttk.Entry(conn_box)
        self._user_edit.insert(0, "system")
        self._password_edit = ttk.Entry(conn_box, show="•")

        ttk.Label(conn_box, text="主机").grid(row=0, column=0, sticky="e", padx=(0, 4))
        self._host_edit.grid(row=0, column=1, sticky="we", padx=(0, 12))
        ttk.Label(conn_box, text="端口").grid(row=0, column=2, sticky="e", padx=(0, 4))
        self._port_spin.grid(row=0, column=3, sticky="w")

        ttk.Label(conn_box, text="服务名/SID").grid(row=1, column=0, sticky="e", padx=(0, 4), pady=4)
        self._service_edit.grid(row=1, column=1, columnspan=3, sticky="we", pady=4)

        ttk.Label(conn_box, text="用户").grid(row=2, column=0, sticky="e", padx=(0, 4))
        self._user_edit.grid(row=2, column=1, sticky="we", padx=(0, 12))
        ttk.Label(conn_box, text="密码").grid(row=2, column=2, sticky="e", padx=(0, 4))
        self._password_edit.grid(row=2, column=3, sticky="we")

        self._sysdba_var = tk.BooleanVar(value=False)
        self._sysdba_check = ttk.Checkbutton(
            conn_box, text="以 SYSDBA 身份连接", variable=self._sysdba_var
        )
        self._sysdba_check.grid(row=3, column=1, sticky="w", pady=(6, 0))

        btn_row = ttk.Frame(conn_box)
        self._connect_btn = ttk.Button(btn_row, text="连接", command=self._on_connect)
        self._disconnect_btn = ttk.Button(
            btn_row, text="断开", command=self._on_disconnect, state="disabled"
        )
        self._connect_btn.pack(side="left")
        self._disconnect_btn.pack(side="left", padx=(6, 0))
        btn_row.grid(row=3, column=2, columnspan=2, sticky="e", pady=(6, 0))

        conn_box.pack(side="top", fill="x", padx=8, pady=8)

        # ---- 操作按钮：只显示与当前标签页对应的删除入口 ----
        action_row = ttk.Frame(root)
        self._drop_user_btn = ttk.Button(
            action_row, text="删除选中用户", command=self._on_drop_user, state="disabled"
        )
        self._drop_ts_btn = ttk.Button(
            action_row, text="删除选中表空间", command=self._on_drop_ts, state="disabled"
        )
        self._drop_user_btn.pack(side="left")
        action_row.pack(side="bottom", fill="x", padx=8, pady=(0, 8))

        # ---- 标签页 ----
        self._tabs = ttk.Notebook(root)
        schema_frame = ttk.Frame(self._tabs)
        ts_frame = ttk.Frame(self._tabs)
        self._schema_tree = self._make_tree(
            schema_frame,
            ["username", "created", "objects", "size", "fk"],
            ["用户名", "创建时间", "对象数", "大小(MB)", "被引用外键"],
            widths=(200, 150, 80, 90, 100),
            stretch=(True, False, False, False, False),
            anchors=("w", "w", "e", "e", "e"),
        )
        self._ts_tree = self._make_tree(
            ts_frame,
            ["ts", "file", "size"],
            ["表空间", "数据文件", "大小(MB)"],
            widths=(170, 520, 90),
            stretch=(False, True, False),
            anchors=("w", "w", "e"),
        )
        self._tabs.add(schema_frame, text="用户")
        self._tabs.add(ts_frame, text="表空间")
        self._tabs.bind("<<NotebookTabChanged>>", lambda _e: self._sync_action_buttons())
        self._tabs.state(["disabled"])
        self._tabs.pack(side="top", fill="both", expand=True, padx=8, pady=(0, 8))

    # ---------- 表格 ----------
    @staticmethod
    def _make_tree(parent, columns, headers, widths, stretch, anchors) -> ttk.Treeview:
        """构建带纵/横滚动条与悬停提示的只读表格。"""
        tree = ttk.Treeview(parent, columns=columns, show="headings", selectmode="browse")
        for col, head, width, stretch_, anchor in zip(columns, headers, widths, stretch, anchors):
            tree.heading(col, text=head)
            tree.column(col, width=width, minwidth=40, anchor=anchor, stretch=stretch_)
        vsb = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
        hsb = ttk.Scrollbar(parent, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        parent.rowconfigure(0, weight=1)
        parent.columnconfigure(0, weight=1)
        CellTooltip(tree)
        return tree

    def _sync_action_buttons(self):
        on_user_tab = self._tabs.index(self._tabs.select()) == 0
        self._drop_user_btn.pack_forget()
        self._drop_ts_btn.pack_forget()
        (self._drop_user_btn if on_user_tab else self._drop_ts_btn).pack(side="left")

    def _set_busy(self, busy: bool, message: str = ""):
        self._connect_btn.configure(state="disabled" if busy else "normal")
        if message:
            self._status_var.set(message)

    def _current_target(self) -> DbTarget:
        try:
            port = int(self._port_spin.get())
        except ValueError:
            port = 0
        return DbTarget(
            host=self._host_edit.get().strip(),
            port=port,
            service_name=self._service_edit.get().strip(),
            user=self._user_edit.get().strip(),
            password=self._password_edit.get(),
            sysdba=self._sysdba_var.get(),
        )

    # ---------- 连接 ----------
    def _on_connect(self):
        target = self._current_target()
        if not target.host or not target.service_name or not target.user:
            messagebox.showwarning(
                "缺少参数", "主机、服务名/SID、用户名均为必填。", parent=self.root
            )
            return
        if not 1 <= target.port <= 65535:
            messagebox.showwarning("端口无效", "端口必须是 1-65535 之间的数字。", parent=self.root)
            return
        self._set_busy(True, f"正在连接 {target.display()} …")
        kwargs = {"mode": oracledb.AUTH_MODE_SYSDBA} if target.sysdba else {}
        self._worker = Worker(
            self.root,
            lambda: oracledb.connect(
                user=target.user,
                password=target.password,
                dsn=target.dsn(),
                **kwargs,
            ),
            on_success=self._on_connected,
            on_failure=self._on_connect_failed,
        )
        self._worker.start()

    def _on_connected(self, conn):
        self._conn = conn
        self._target = self._current_target()
        # 安全要求：连接后立即回显目标实例
        self._status_var.set(f"已连接：{self._target.display()}")
        self._tabs.state(["!disabled"])
        self._disconnect_btn.configure(state="normal")
        self._refresh()

    def _on_connect_failed(self, message: str):
        self._set_busy(False)
        messagebox.showerror("连接失败", message, parent=self.root)

    def _on_disconnect(self):
        if self._conn is not None:
            self._conn.close()
        self._conn = None
        self._tabs.state(["disabled"])
        self._disconnect_btn.configure(state="disabled")
        self._drop_user_btn.configure(state="disabled")
        self._drop_ts_btn.configure(state="disabled")
        self._status_var.set("已断开连接")

    # ---------- 数据刷新 ----------
    def _refresh(self):
        if self._conn is None:
            return
        self._set_busy(True, "正在读取数据字典…")
        self._worker = Worker(
            self.root, self._load_data, self._conn,
            on_success=self._on_data_loaded,
            on_failure=self._on_load_failed,
        )
        self._worker.start()

    @staticmethod
    def _load_data(conn):
        schemas = inspector.list_schemas(conn)
        tablespaces = inspector.list_tablespaces_with_datafiles(conn)
        return schemas, tablespaces

    def _on_data_loaded(self, payload):
        schemas, tablespaces = payload
        self._fill_schema_table(schemas)
        self._fill_ts_table(tablespaces)
        self._set_busy(False, "数据已刷新")
        self._drop_user_btn.configure(state="normal")
        self._drop_ts_btn.configure(state="normal")

    def _on_load_failed(self, message: str):
        self._set_busy(False)
        messagebox.showwarning("读取失败", message, parent=self.root)

    def _fill_schema_table(self, schemas):
        self._schema_tree.delete(*self._schema_tree.get_children())
        for s in schemas:
            self._schema_tree.insert(
                "", "end",
                values=(s.username, s.created, s.object_count, s.size_mb, s.inbound_fk_count),
            )

    def _fill_ts_table(self, tablespaces):
        self._ts_tree.delete(*self._ts_tree.get_children())
        for ts_name, files in sorted(tablespaces.items()):
            for f in files:
                self._ts_tree.insert("", "end", values=(ts_name, f.file_path, f.size_mb))

    # ---------- 删除入口 ----------
    def _set_drop_buttons(self, enabled: bool):
        state = "normal" if enabled else "disabled"
        self._drop_user_btn.configure(state=state)
        self._drop_ts_btn.configure(state=state)

    def _on_drop_user(self):
        selection = self._schema_tree.selection()
        if not selection:
            messagebox.showinfo("未选择", "请先在表格中选择一个用户。", parent=self.root)
            return
        username = self._schema_tree.set(selection[0], "username")
        self._set_drop_buttons(False)
        self._worker = Worker(
            self.root, self._load_user_plan_data, self._conn, username,
            on_success=self._user_plan_ready(username),
            on_failure=self._plan_load_failed,
        )
        self._worker.start()

    def _user_plan_ready(self, username: str):
        def handler(payload):
            self._set_drop_buttons(True)
            self._show_user_plan(username, payload)

        return handler

    @staticmethod
    def _load_user_plan_data(conn, username: str):
        objects = inspector.list_user_objects(conn, username)
        user_ts = inspector.list_user_tablespaces(conn, username)
        protected = inspector.list_protected_tablespaces(conn)
        occupants_by_ts = {
            ts: inspector.list_tablespace_occupants(conn, ts) for ts in user_ts
        }
        exclusive = select_exclusive_tablespaces(
            username, user_ts, protected, occupants_by_ts
        )
        files_by_ts = inspector.list_tablespaces_with_datafiles(conn)
        # 只保留确实存在（带数据文件）的表空间，临时表空间组名等伪名字自动排除
        tablespaces = {
            ts: [f.file_path for f in files_by_ts[ts]]
            for ts in exclusive
            if ts in files_by_ts
        }
        return objects, tablespaces

    def _show_user_plan(self, username: str, payload):
        objects, tablespaces = payload
        plan = build_drop_user_plan(
            target_display=self._target.display(),
            username=username,
            objects_by_type=objects,
            tablespaces=tablespaces,
        )
        self._run_plan_dialog(plan)

    def _on_drop_ts(self):
        selection = self._ts_tree.selection()
        if not selection:
            messagebox.showinfo("未选择", "请先在表格中选择一个表空间。", parent=self.root)
            return
        ts_name = self._ts_tree.set(selection[0], "ts")
        self._set_drop_buttons(False)
        self._worker = Worker(
            self.root, self._load_ts_plan_data, self._conn, ts_name,
            on_success=self._ts_plan_ready(ts_name),
            on_failure=self._plan_load_failed,
        )
        self._worker.start()

    def _ts_plan_ready(self, ts_name: str):
        def handler(payload):
            self._set_drop_buttons(True)
            self._show_ts_plan(ts_name, payload)

        return handler

    @staticmethod
    def _load_ts_plan_data(conn, ts_name: str):
        occupants = inspector.list_tablespace_occupants(conn, ts_name)
        files = inspector.list_tablespaces_with_datafiles(conn).get(ts_name, [])
        return occupants, files

    def _show_ts_plan(self, ts_name: str, payload):
        occupants, files = payload
        # 安全要求：表空间仍有 Schema 占用时必须阻断，不生成删除计划
        try:
            assert_tablespace_not_in_use(occupants)
        except OccupiedTablespaceError as exc:
            messagebox.showerror("已阻止删除", str(exc), parent=self.root)
            return
        plan = build_drop_tablespace_plan(
            target_display=self._target.display(),
            tablespace=ts_name,
            datafile_paths=[f.file_path for f in files],
        )
        self._run_plan_dialog(plan)

    def _plan_load_failed(self, message: str):
        self._set_drop_buttons(True)
        messagebox.showwarning("失败", message, parent=self.root)

    def _run_plan_dialog(self, plan):
        dialog = PlanDialog(self.root, self._conn, plan)
        self.root.wait_window(dialog)
        if dialog.result:
            self._refresh()
