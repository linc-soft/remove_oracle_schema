"""探查层测试：表空间占用汇总逻辑（用脚本化假连接，不需要真实数据库）。"""

from oracle_cleaner.core import inspector


class ScriptedCursor:
    """按 SQL 中的视图名返回预置行，模拟数据字典查询。"""

    def __init__(self, canned: dict[str, list[tuple]]):
        self.canned = canned
        self._rows: list[tuple] = []

    def execute(self, sql, **params):
        for fragment, rows in self.canned.items():
            if fragment in sql:
                self._rows = rows
                return
        raise AssertionError(f"未预期的 SQL: {sql}")

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class ScriptedConn:
    def __init__(self, canned: dict[str, list[tuple]]):
        self._canned = canned

    def cursor(self):
        return ScriptedCursor(self._canned)


def test_list_tablespace_occupants_merges_all_sources():
    conn = ScriptedConn(
        {
            "dba_segments": [("APP_USER", 12, 512.0)],
            "dba_ts_quotas": [("QUOTA_ONLY",)],
            "dba_users": [("APP_USER", 1, 0)],
        }
    )
    occupants = inspector.list_tablespace_occupants(conn, "app_ts")

    by_name = {o.username: o for o in occupants}
    assert by_name["APP_USER"].segment_count == 12
    assert by_name["APP_USER"].size_mb == 512.0
    assert by_name["APP_USER"].is_default_ts is True
    assert by_name["APP_USER"].is_default_temp_ts is False
    assert by_name["APP_USER"].has_quota is False
    assert by_name["QUOTA_ONLY"].has_quota is True
    assert by_name["QUOTA_ONLY"].segment_count == 0


def test_list_tablespace_occupants_detects_default_temp_tablespace():
    conn = ScriptedConn(
        {
            "dba_segments": [],
            "dba_ts_quotas": [],
            "dba_users": [("TEMP_USER", 0, 1)],
        }
    )
    occupants = inspector.list_tablespace_occupants(conn, "TEMP_TS")
    assert len(occupants) == 1
    assert occupants[0].is_default_temp_ts is True


def test_list_tablespace_occupants_is_sorted_by_username():
    conn = ScriptedConn(
        {
            "dba_segments": [("ZZ_USER", 1, 1.0), ("AA_USER", 2, 2.0)],
            "dba_ts_quotas": [],
            "dba_users": [],
        }
    )
    occupants = inspector.list_tablespace_occupants(conn, "SHARED_TS")
    assert [o.username for o in occupants] == ["AA_USER", "ZZ_USER"]


def test_list_user_tablespaces_returns_default_then_temp():
    conn = ScriptedConn({"dba_users": [("APP_DATA", "APP_TEMP")]})
    assert inspector.list_user_tablespaces(conn, "app_user") == ["APP_DATA", "APP_TEMP"]


def test_list_protected_tablespaces_merges_db_defaults_system_and_undo():
    conn = ScriptedConn(
        {
            "database_properties": [("USERS",), ("TEMP",)],
            "dba_tablespaces": [("UNDOTBS1",)],
        }
    )
    assert inspector.list_protected_tablespaces(conn) == {
        "USERS",
        "TEMP",
        "SYSTEM",
        "SYSAUX",
        "UNDOTBS1",
    }
