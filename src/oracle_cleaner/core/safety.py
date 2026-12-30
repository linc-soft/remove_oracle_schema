"""安全层：删除计划的确认机制。

本项目为高危破坏性工具（见 CLAUDE.md）：
- 任何 DROP 路径必须先经过 dry-run 预览；
- 执行时必须显式传入 confirm_token，且与计划期望文本完全一致；
- 禁止提供任何"跳过确认"的快捷方式。
"""

from __future__ import annotations

from .models import DropPlan, PlanAction, TablespaceOccupant


class ConfirmationError(Exception):
    """确认令牌不匹配或计划为空。"""


class OccupiedTablespaceError(Exception):
    """表空间仍有 Schema 占用，拒绝删除。"""


def assert_tablespace_not_in_use(occupants: list[TablespaceOccupant]) -> None:
    """删除表空间前的占用校验：任何 Schema 仍在使用即拒绝。

    Oracle 不拦截用户级占用（默认表空间、配额、跨表空间引用），
    INCLUDING CONTENTS 会静默清空占用者的全部数据，
    因此宁可保守：只要查出占用就阻断，并列出占用清单。
    """
    if occupants:
        detail = "\n".join(f"  - {o.summary()}" for o in occupants)
        raise OccupiedTablespaceError(
            "以下 Schema 仍在使用该表空间，已阻止删除：\n" + detail
        )


def build_drop_user_plan(
    target_display: str,
    username: str,
    objects_by_type: dict[str, int] | None = None,
    inbound_fk_count: int = 0,
    dependent_summary: str = "",
) -> DropPlan:
    """构建 DROP USER 计划（仅构建，不执行）。"""
    name = username.upper()  # Oracle 未加引号的用户名一律按大写处理
    plan = DropPlan(
        target_display=target_display,
        expected_confirm_text=name,
        confirm_prompt=f"此操作将删除用户 {name} 及其全部对象，且不可恢复。",
    )
    detail = ""
    if objects_by_type:
        detail = "对象: " + ", ".join(f"{k}×{v}" for k, v in sorted(objects_by_type.items()))
    plan.actions.append(
        PlanAction(
            description=f"DROP USER {name} CASCADE（{detail or '含全部对象'}）",
            sql=f"DROP USER {name} CASCADE",
        )
    )
    return plan


def build_drop_tablespace_plan(
    target_display: str,
    tablespace: str,
    datafile_paths: list[str],
) -> DropPlan:
    """构建 DROP TABLESPACE 计划。

    INCLUDING CONTENTS AND DATAFILES 由数据库自己删除文件，
    避免工具直接操作 OS 文件。
    """
    ts = tablespace.upper()
    plan = DropPlan(
        target_display=target_display,
        expected_confirm_text=ts,
        confirm_prompt=(
            f"此操作将删除表空间 {ts} 及其全部内容与数据文件，且不可恢复。"
        ),
    )
    paths = "\n".join(f"    - {p}" for p in datafile_paths) or "    （无数据文件）"
    plan.actions.append(
        PlanAction(
            description=f"DROP TABLESPACE {ts} INCLUDING CONTENTS AND DATAFILES\n数据文件:\n{paths}",
            sql=f"DROP TABLESPACE {ts} INCLUDING CONTENTS AND DATAFILES",
        )
    )
    return plan


def assert_confirmed(plan: DropPlan, confirm_token: str) -> None:
    """执行前的最后一道校验：令牌必须与计划期望文本一致。"""
    if not plan.actions:
        raise ConfirmationError("删除计划为空，拒绝执行。")
    if not confirm_token or confirm_token.strip().upper() != plan.expected_confirm_text:
        raise ConfirmationError(
            f"确认失败：请输入 {plan.expected_confirm_text!r} 以确认。"
        )
