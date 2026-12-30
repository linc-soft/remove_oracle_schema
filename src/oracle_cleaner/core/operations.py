"""执行层：删除计划的落地执行。

调用约定（UI 与未来的 CLI 都必须遵守）：
1. 先用 inspector 探查，用 safety.build_*_plan 构建计划；
2. 把 plan.preview() 展示给用户；
3. 用户确认后，以 dry_run=False + confirm_token 调用 execute_plan()。
   dry_run=True（默认）时本函数不会发送任何 SQL。
"""

from __future__ import annotations

from oracledb import Connection

from .models import DropPlan, PlanAction
from .safety import assert_confirmed


def execute_plan(
    conn: Connection,
    plan: DropPlan,
    confirm_token: str = "",
    dry_run: bool = True,
) -> list[str]:
    """
    执行删除计划，返回每个动作的执行结果描述。

    dry_run=True 时不发送任何 SQL，仅返回将要执行的动作清单。
    dry_run=False 时要求 confirm_token 校验通过，任一动作失败即中止。
    """
    if dry_run:
        return [f"[dry-run] {a.description}" for a in plan.actions]

    assert_confirmed(plan, confirm_token)

    results: list[str] = []
    with conn.cursor() as cur:
        for action in plan.actions:
            try:
                cur.execute(action.sql)
                results.append(f"[OK] {action.description}")
            except Exception as exc:
                results.append(f"[FAIL] {action.description} -> {exc}")
                conn.rollback()
                raise RuntimeError(
                    f"动作失败，已中止后续步骤: {action.sql}\n{exc}"
                ) from exc
    conn.commit()
    return results
