"""安全层测试：确认机制与 dry-run 行为（不需要真实数据库）。"""

import pytest

from oracle_cleaner.core.models import DbTarget, PlanAction, TablespaceOccupant
from oracle_cleaner.core.operations import execute_plan
from oracle_cleaner.core.safety import (
    ConfirmationError,
    OccupiedTablespaceError,
    assert_confirmed,
    assert_tablespace_not_in_use,
    build_drop_tablespace_plan,
    build_drop_user_plan,
    select_exclusive_tablespaces,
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


def test_drop_user_plan_appends_exclusive_tablespaces_after_user():
    plan = build_drop_user_plan(
        TARGET.display(),
        "app_user",
        tablespaces={
            "APP_DATA": ["D:/ORADATA/app01.dbf"],
            "APP_TEMP": ["D:/ORADATA/apptmp01.dbf"],
        },
    )
    assert [a.sql for a in plan.actions] == [
        "DROP USER APP_USER CASCADE",
        "DROP TABLESPACE APP_DATA INCLUDING CONTENTS AND DATAFILES",
        "DROP TABLESPACE APP_TEMP INCLUDING CONTENTS AND DATAFILES",
    ]
    assert "D:/ORADATA/app01.dbf" in plan.actions[1].description
    assert "APP_DATA" in plan.confirm_prompt
    assert "APP_TEMP" in plan.confirm_prompt
    # 确认令牌仍是用户名
    assert plan.expected_confirm_text == "APP_USER"


def test_drop_user_plan_without_exclusive_tablespaces_only_drops_user():
    plan = build_drop_user_plan(TARGET.display(), "app_user", tablespaces={})
    assert [a.sql for a in plan.actions] == ["DROP USER APP_USER CASCADE"]


def test_select_exclusive_tablespaces_keeps_only_user_owned_unprotected():
    selected = select_exclusive_tablespaces(
        "app_user",
        ["APP_DATA", "SHARED_TS", "USERS"],
        protected={"USERS", "TEMP"},
        occupants_by_ts={
            "APP_DATA": [TablespaceOccupant("APP_USER", segment_count=3)],
            "SHARED_TS": [
                TablespaceOccupant("APP_USER", is_default_ts=True),
                TablespaceOccupant("OTHER", has_quota=True),
            ],
            "USERS": [TablespaceOccupant("APP_USER")],
        },
    )
    assert selected == ["APP_DATA"]


def test_select_exclusive_tablespaces_accepts_temp_tablespace_with_single_user():
    selected = select_exclusive_tablespaces(
        "APP_USER",
        ["APP_TEMP"],
        protected=set(),
        occupants_by_ts={
            "APP_TEMP": [TablespaceOccupant("APP_USER", is_default_temp_ts=True)]
        },
    )
    assert selected == ["APP_TEMP"]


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


def test_tablespace_blocked_when_schema_still_uses_it():
    occupants = [
        TablespaceOccupant(
            "APP_USER", segment_count=12, size_mb=512, is_default_ts=True
        )
    ]
    with pytest.raises(OccupiedTablespaceError) as exc:
        assert_tablespace_not_in_use(occupants)
    assert "APP_USER" in str(exc.value)


def test_tablespace_allowed_when_no_occupants():
    assert_tablespace_not_in_use([])  # 无占用时不抛异常


def test_blocked_message_lists_every_occupant_and_reason():
    occupants = [
        TablespaceOccupant("APP_USER", segment_count=3, size_mb=1.5),
        TablespaceOccupant("QUOTA_ONLY", has_quota=True),
        TablespaceOccupant("TEMP_USER", is_default_temp_ts=True),
    ]
    with pytest.raises(OccupiedTablespaceError) as exc:
        assert_tablespace_not_in_use(occupants)
    message = str(exc.value)
    for name in ("APP_USER", "QUOTA_ONLY", "TEMP_USER"):
        assert name in message
    assert "默认临时表空间" in message
    assert "拥有配额" in message
