"""主窗口：连接表单 + Schema/表空间浏览 + 删除入口。"""

from __future__ import annotations

import oracledb

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import inspector
from ..core.models import DbTarget
from ..core.safety import (
    OccupiedTablespaceError,
    assert_tablespace_not_in_use,
    build_drop_tablespace_plan,
    build_drop_user_plan,
)
from .plan_dialog import PlanDialog
from .workers import Worker


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Oracle Schema 清理工具")
        self.resize(900, 600)
        self._conn = None
        self._worker: Worker | None = None
        self._target: DbTarget | None = None

        central = QWidget()
        root = QVBoxLayout(central)

        # ---- 连接区 ----
        conn_box = QGroupBox("连接目标（删除动作会回显并核对以下信息）")
        form = QFormLayout(conn_box)
        self._host_edit = QLineEdit("localhost")
        self._port_spin = QSpinBox()
        self._port_spin.setRange(1, 65535)
        self._port_spin.setValue(1521)
        self._service_edit = QLineEdit()
        self._service_edit.setPlaceholderText("服务名或 SID，如 ORCLPDB1")
        self._user_edit = QLineEdit("system")
        self._password_edit = QLineEdit()
        self._password_edit.setEchoMode(QLineEdit.Password)
        self._sysdba_check = QCheckBox("以 SYSDBA 身份连接")
        self._connect_btn = QPushButton("连接")
        self._disconnect_btn = QPushButton("断开")
        self._disconnect_btn.setEnabled(False)

        row = QHBoxLayout()
        row.addWidget(self._connect_btn)
        row.addWidget(self._disconnect_btn)
        form.addRow("主机", self._host_edit)
        form.addRow("端口", self._port_spin)
        form.addRow("服务名/SID", self._service_edit)
        form.addRow("用户", self._user_edit)
        form.addRow("密码", self._password_edit)
        form.addRow("", self._sysdba_check)
        form.addRow("", row)
        root.addWidget(conn_box)

        # ---- 标签页 ----
        self._tabs = QTabWidget()
        self._schema_table = self._make_table(
            ["用户名", "创建时间", "对象数", "大小(MB)", "被引用外键"]
        )
        self._ts_table = self._make_table(["表空间", "数据文件", "大小(MB)"])
        self._tabs.addTab(self._schema_table, "用户 / Schema")
        self._tabs.addTab(self._ts_table, "表空间 / 数据文件")
        self._tabs.setEnabled(False)
        root.addWidget(self._tabs, 1)

        # ---- 操作按钮 ----
        action_row = QHBoxLayout()
        self._drop_user_btn = QPushButton("删除选中 Schema…")
        self._drop_ts_btn = QPushButton("删除选中表空间…")
        for btn in (self._drop_user_btn, self._drop_ts_btn):
            btn.setEnabled(False)
            action_row.addWidget(btn)
        action_row.addStretch(1)
        root.addLayout(action_row)

        self.setCentralWidget(central)
        self.setStatusBar(QStatusBar())

        self._connect_btn.clicked.connect(self._on_connect)
        self._disconnect_btn.clicked.connect(self._on_disconnect)
        self._drop_user_btn.clicked.connect(self._on_drop_user)
        self._drop_ts_btn.clicked.connect(self._on_drop_ts)

    # ---------- 工具 ----------
    @staticmethod
    def _make_table(headers: list[str]) -> QTableWidget:
        table = QTableWidget()
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setStretchLastSection(True)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.setSelectionMode(QTableWidget.SingleSelection)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        return table

    def _set_busy(self, busy: bool, message: str = ""):
        self._connect_btn.setEnabled(not busy)
        if message:
            self.statusBar().showMessage(message)

    def _current_target(self) -> DbTarget:
        return DbTarget(
            host=self._host_edit.text().strip(),
            port=self._port_spin.value(),
            service_name=self._service_edit.text().strip(),
            user=self._user_edit.text().strip(),
            password=self._password_edit.text(),
            sysdba=self._sysdba_check.isChecked(),
        )

    # ---------- 连接 ----------
    def _on_connect(self):
        target = self._current_target()
        if not target.host or not target.service_name or not target.user:
            QMessageBox.warning(self, "缺少参数", "主机、服务名/SID、用户名均为必填。")
            return
        self._set_busy(True, f"正在连接 {target.display()} …")
        kwargs = {"mode": oracledb.AUTH_MODE_SYSDBA} if target.sysdba else {}
        self._worker = Worker(
            lambda: oracledb.connect(
                user=target.user,
                password=target.password,
                dsn=target.dsn(),
                **kwargs,
            )
        )
        self._worker.succeeded.connect(self._on_connected)
        self._worker.failed.connect(self._on_connect_failed)
        self._worker.start()

    def _on_connected(self, conn):
        self._conn = conn
        self._target = self._current_target()
        # 安全要求：连接后立即回显目标实例
        self.statusBar().showMessage(f"已连接：{self._target.display()}")
        self._tabs.setEnabled(True)
        self._disconnect_btn.setEnabled(True)
        self._refresh()

    def _on_connect_failed(self, message: str):
        self._set_busy(False)
        QMessageBox.critical(self, "连接失败", message)

    def _on_disconnect(self):
        if self._conn is not None:
            self._conn.close()
        self._conn = None
        self._tabs.setEnabled(False)
        self._disconnect_btn.setEnabled(False)
        for btn in (self._drop_user_btn, self._drop_ts_btn):
            btn.setEnabled(False)
        self.statusBar().showMessage("已断开连接")

    # ---------- 数据刷新 ----------
    def _refresh(self):
        if self._conn is None:
            return
        self._set_busy(True, "正在读取数据字典…")
        self._worker = Worker(self._load_data, self._conn)
        self._worker.succeeded.connect(self._on_data_loaded)
        self._worker.failed.connect(self._on_load_failed)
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
        self._drop_user_btn.setEnabled(True)
        self._drop_ts_btn.setEnabled(True)

    def _on_load_failed(self, message: str):
        self._set_busy(False)
        QMessageBox.warning(self, "读取失败", message)

    def _fill_schema_table(self, schemas):
        self._schema_table.setRowCount(len(schemas))
        for r, s in enumerate(schemas):
            for c, value in enumerate(
                (s.username, s.created, s.object_count, s.size_mb, s.inbound_fk_count)
            ):
                self._set_cell(self._schema_table, r, c, str(value))

    def _fill_ts_table(self, tablespaces):
        rows = []
        for ts_name, files in sorted(tablespaces.items()):
            for f in files:
                rows.append((ts_name, f.file_path, f.size_mb))
        self._ts_table.setRowCount(len(rows))
        for r, row_values in enumerate(rows):
            for c, value in enumerate(row_values):
                self._set_cell(self._ts_table, r, c, str(value))

    @staticmethod
    def _set_cell(table: QTableWidget, row: int, column: int, text: str):
        item = QTableWidgetItem(text)
        item.setToolTip(text)
        table.setItem(row, column, item)
        table.resizeColumnToContents(column)
        # 超长路径按上限截断，完整内容通过悬停提示查看
        if table.columnWidth(column) > 480:
            table.setColumnWidth(column, 480)

    # ---------- 删除入口 ----------
    def _on_drop_user(self):
        row = self._schema_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "未选择", "请先在表格中选择一个 Schema。")
            return
        username = self._schema_table.item(row, 0).text()
        self._worker = Worker(
            inspector.list_user_objects, self._conn, username
        )
        self._worker.succeeded.connect(
            lambda objects: self._show_user_plan(username, objects)
        )
        self._worker.failed.connect(lambda m: QMessageBox.warning(self, "失败", m))
        self._worker.start()

    def _show_user_plan(self, username: str, objects: dict[str, int]):
        plan = build_drop_user_plan(
            target_display=self._target.display(),
            username=username,
            objects_by_type=objects,
        )
        if PlanDialog(self._conn, plan, parent=self).exec() == QDialog.Accepted:
            self._refresh()

    def _on_drop_ts(self):
        row = self._ts_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "未选择", "请先在表格中选择一个表空间。")
            return
        ts_name = self._ts_table.item(row, 0).text()
        self._worker = Worker(self._load_ts_plan_data, self._conn, ts_name)
        self._worker.succeeded.connect(
            lambda payload: self._show_ts_plan(ts_name, payload)
        )
        self._worker.failed.connect(lambda m: QMessageBox.warning(self, "失败", m))
        self._worker.start()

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
            QMessageBox.critical(self, "已阻止删除", str(exc))
            return
        plan = build_drop_tablespace_plan(
            target_display=self._target.display(),
            tablespace=ts_name,
            datafile_paths=[f.file_path for f in files],
        )
        if PlanDialog(self._conn, plan, parent=self).exec() == QDialog.Accepted:
            self._refresh()
