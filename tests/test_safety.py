"""安全层测试：确认机制与 dry-run 行为（不需要真实数据库）。"""

import pytest

from oracle_cleaner.core.models import DbTarget, PlanAction
from oracle_cleaner.core.operations import execute_plan
from oracle_cleaner.core.safety import (
    ConfirmationError,
    assert_confirmed,
    build_drop_tablespace_plan,
    build_drop_user_plan,
)


class FakeCursor:
    def __init__(self, executed):
        self.executed = executed

    def execute(self, sql):
        self.executed.append(sql)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeConn:
    def __init__(self):
        self.executed = []
        self.committed = False

    def cursor(self):
        return FakeCursor(self.executed)

    def commit(self):
        self.committed = True

    def rollback(self):
        pass


TARGET = DbTarget(
    host="prod-db", port=1521, service_name="ORCL", user="system", sysdba=True
)


def test_drop_user_plan_requires_schema_name_as_token():
    plan = build_drop_user_plan(TARGET.display(), "app_user")
    assert plan.expected_confirm_text == "APP_USER"
    assert plan.actions[0].sql == "DROP USER APP_USER CASCADE"
    assert "prod-db" in plan.preview()
    assert "ORCL" in plan.preview()


def test_drop_tablespace_plan_includes_datafile_paths():
    plan = build_drop_tablespace_plan(
        TARGET.display(), "app_ts", ["D:/ORADATA/app01.dbf"]
    )
    assert plan.expected_confirm_text == "APP_TS"
    assert "D:/ORADATA/app01.dbf" in plan.actions[0].description


def test_assert_confirmed_rejects_wrong_token():
    plan = build_drop_user_plan(TARGET.display(), "app_user")
    with pytest.raises(ConfirmationError):
        assert_confirmed(plan, "wrong")
    with pytest.raises(ConfirmationError):
        assert_confirmed(plan, "")


def test_assert_confirmed_accepts_case_insensitive_match():
    plan = build_drop_user_plan(TARGET.display(), "app_user")
    assert_confirmed(plan, " app_user ")


def test_assert_confirmed_rejects_empty_plan():
    from oracle_cleaner.core.models import DropPlan

    plan = DropPlan(target_display=TARGET.display(), expected_confirm_text="X")
    with pytest.raises(ConfirmationError):
        assert_confirmed(plan, "X")


def test_execute_plan_dry_run_sends_nothing():
    conn = FakeConn()
    plan = build_drop_user_plan(TARGET.display(), "app_user")
    results = execute_plan(conn, plan, dry_run=True)
    assert conn.executed == []  # dry-run 不发送任何 SQL
    assert len(results) == 1
    assert results[0].startswith("[dry-run]")


def test_execute_plan_requires_token_even_when_not_dry_run():
    conn = FakeConn()
    plan = build_drop_user_plan(TARGET.display(), "app_user")
    with pytest.raises(ConfirmationError):
        execute_plan(conn, plan, confirm_token="nope", dry_run=False)
    assert conn.executed == []  # 校验失败则不发送 SQL


def test_execute_plan_executes_and_commits():
    conn = FakeConn()
    plan = build_drop_user_plan(TARGET.display(), "app_user")
    results = execute_plan(conn, plan, confirm_token="APP_USER", dry_run=False)
    assert conn.executed == ["DROP USER APP_USER CASCADE"]
    assert conn.committed
    assert results[0].startswith("[OK]")
