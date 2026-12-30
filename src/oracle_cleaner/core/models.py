"""核心数据模型：连接目标、探查结果、删除计划。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class DbTarget:
    """连接目标。删除动作执行前必须回显这些信息，防止误连生产实例。"""

    host: str
    port: int
    service_name: str  # 服务名或 SID
    user: str = ""
    password: str = ""
    sysdba: bool = False

    def dsn(self) -> str:
        return f"{self.host}:{self.port}/{self.service_name}"

    def display(self) -> str:
        """供界面/日志回显的目标描述（不含密码）。"""
        mode = "SYSDBA" if self.sysdba else "NORMAL"
        return f"{self.user}@{self.dsn()} [{mode}]"


@dataclass
class SchemaInfo:
    """一个待清理的用户/Schema 及其规模摘要。"""

    username: str
    created: str | None = None
    object_count: int = 0
    size_mb: float = 0.0
    inbound_fk_count: int = 0  # 引用该 schema 表的外键数量（依赖方）


@dataclass
class DatafileInfo:
    """数据文件及其所属表空间。"""

    file_path: str
    tablespace: str
    size_mb: float
    is_temp: bool = False


@dataclass
class TablespaceOccupant:
    """仍占用某个表空间的 Schema 及占用方式。"""

    username: str
    segment_count: int = 0
    size_mb: float = 0.0
    is_default_ts: bool = False  # 默认永久表空间指向它
    is_default_temp_ts: bool = False  # 默认临时表空间指向它
    has_quota: bool = False  # 拥有配额（尚未写入也算）

    def summary(self) -> str:
        """一行式占用描述，用于阻断提示。"""
        parts = []
        if self.segment_count:
            parts.append(f"存储 {self.segment_count} 个对象约 {self.size_mb:g} MB")
        if self.is_default_ts:
            parts.append("默认永久表空间")
        if self.is_default_temp_ts:
            parts.append("默认临时表空间")
        if self.has_quota:
            parts.append("拥有配额")
        return f"{self.username}（{'；'.join(parts) or '未知占用方式'}）"


@dataclass
class PlanAction:
    """删除计划中的一个原子动作。"""

    description: str
    sql: str


@dataclass
class DropPlan:
    """
    删除计划：执行任何破坏性 SQL 前必须先构建并展示本计划。

    安全规则：
    - dry_run 默认 True，只预览不执行；
    - execute() 要求 confirm_token 与 expected_confirm_text 完全一致；
    - 计划中必须包含目标回显字符串。
    """

    target_display: str
    actions: list[PlanAction] = field(default_factory=list)
    expected_confirm_text: str = ""
    confirm_prompt: str = ""

    def preview(self) -> str:
        """渲染给人看的 dry-run 预览文本。"""
        lines = [
            "=== 删除计划（dry-run 预览） ===",
            f"目标实例: {self.target_display}",
            f"动作数量: {len(self.actions)}",
            "",
        ]
        for i, action in enumerate(self.actions, 1):
            lines.append(f"[{i}] {action.description}")
            lines.append(f"    SQL: {action.sql}")
        lines.append("")
        lines.append(f"确认方式: 输入 {self.expected_confirm_text!r} 以执行。")
        return "\n".join(lines)
