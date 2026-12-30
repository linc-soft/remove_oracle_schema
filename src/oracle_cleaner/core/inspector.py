"""探查层：只读查询 Oracle 数据字典视图。

版本无关性策略：只使用 12c+ 全系版本都存在的标准视图，
唯一的版本相关逻辑是 CDB/PDB 多租户检测。
"""

from __future__ import annotations

from oracledb import Connection

from .models import DatafileInfo, SchemaInfo


def fetch_one(conn: Connection, sql: str):
    with conn.cursor() as cur:
        cur.execute(sql)
        return cur.fetchone()


def fetch_all(conn: Connection, sql: str) -> list[tuple]:
    with conn.cursor() as cur:
        cur.execute(sql)
        return cur.fetchall()


def is_cdb(conn: Connection) -> bool:
    """是否为多租户容器库（12c+）。老版本单机库该查询返回 'NO'。"""
    row = fetch_one(conn, "SELECT cdb FROM v$database")
    return str(row[0]).upper() == "YES"


def list_pdbs(conn: Connection) -> list[str]:
    """列出所有可插入数据库（PDB），仅在 CDB 连接下有效。"""
    rows = fetch_all(conn, "SELECT pdb_name FROM dba_pdbs ORDER BY pdb_name")
    return [r[0] for r in rows]


def switch_pdb(conn: Connection, pdb_name: str) -> None:
    """将当前会话切换到指定 PDB（普通用户都是 PDB 级别的）。"""
    with conn.cursor() as cur:
        cur.execute(f"ALTER SESSION SET CONTAINER = {pdb_name}")


def list_schemas(conn: Connection) -> list[SchemaInfo]:
    """
    列出业务用户（排除 Oracle 维护的内部账号）。

    ORACLE_MAINTAINED 列自 12.1 起存在，用它过滤内部账号即可跨版本，
    无需硬编码系统用户名单。
    """
    rows = fetch_all(
        conn,
        """
        SELECT u.username,
               TO_CHAR(u.created, 'YYYY-MM-DD'),
               NVL(o.cnt, 0),
               NVL(s.mb, 0),
               NVL(fk.cnt, 0)
          FROM dba_users u
          LEFT JOIN (SELECT owner, COUNT(*) cnt FROM dba_objects GROUP BY owner) o
                 ON o.owner = u.username
          LEFT JOIN (SELECT owner, ROUND(SUM(bytes)/1048576, 1) mb
                       FROM dba_segments GROUP BY owner) s
                 ON s.owner = u.username
          LEFT JOIN (SELECT r_owner, COUNT(*) cnt
                       FROM dba_constraints
                      WHERE constraint_type = 'R'
                      GROUP BY r_owner) fk
                 ON fk.r_owner = u.username
         WHERE u.oracle_maintained = 'N'
         ORDER BY u.username
        """,
    )
    return [
        SchemaInfo(
            username=r[0],
            created=r[1],
            object_count=int(r[2]),
            size_mb=float(r[3]),
            inbound_fk_count=int(r[4]),
        )
        for r in rows
    ]


def list_user_objects(conn: Connection, username: str) -> dict[str, int]:
    """按类型统计该 schema 的对象（带绑定变量版本）。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT object_type, COUNT(*)
              FROM dba_objects
             WHERE owner = :u
             GROUP BY object_type
             ORDER BY object_type
            """,
            u=username.upper(),
        )
        return {r[0]: int(r[1]) for r in cur.fetchall()}


def list_tablespaces_with_datafiles(conn: Connection) -> dict[str, list[DatafileInfo]]:
    """
    表空间 -> 数据文件列表（含临时文件）。

    用于删除表空间前的路径校验：确保 OS 层要清理的文件路径
    确实属于目标表空间。
    """
    result: dict[str, list[DatafileInfo]] = {}
    rows = fetch_all(
        conn,
        """
        SELECT d.file_name, d.tablespace_name,
               ROUND(d.bytes/1048576, 1), 0
          FROM dba_data_files d
        """,
    )
    for file_path, ts, size_mb, is_temp in rows:
        result.setdefault(ts, []).append(
            DatafileInfo(str(file_path), str(ts), float(size_mb), bool(is_temp))
        )
    rows = fetch_all(
        conn,
        """
        SELECT t.name, ROUND(t.bytes/1048576, 1), 1
          FROM v$tempfile t
        """,
    )
    # 临时文件的表空间名需另查
    temp_ts = fetch_all(conn, "SELECT tablespace_name FROM dba_tablespaces WHERE contents = 'TEMPORARY'")
    temp_names = {r[0] for r in temp_ts}
    for name, size_mb, _ in rows:
        ts = next((n for n in temp_names if n.upper() == str(name).upper()), str(name))
        result.setdefault(ts, []).append(DatafileInfo(str(name), ts, float(size_mb), True))
    return result
