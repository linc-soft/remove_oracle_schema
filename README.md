# remove_oracle_schema

Oracle 数据库用户 / Schema / 数据文件清理工具（Windows 桌面程序）。

**高危破坏性工具**：所有删除操作默认 dry-run，必须输入确认文本并核对目标实例后才会执行。

## 技术栈

- Python 3.11+
- `oracledb`（thin 模式，无需 Oracle Client，支持 Oracle 12.1+）
- PySide6（Qt 桌面界面）
- pytest

## 安装与运行

```bash
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"

# 运行 GUI
.venv/Scripts/python -m oracle_cleaner

# 运行测试
.venv/Scripts/pytest

# 提升版本号（提交代码前）
.venv/Scripts/python tools/bump_version.py fix      # BUG 修复: v1.0 -> v1.1
.venv/Scripts/python tools/bump_version.py feature  # 新功能:   v1.1 -> v2.0
```

## 版本与发布（GitHub Actions）

- 版本号唯一来源：`src/oracle_cleaner/_version.py`。
- 推送到 `main` 触发 [.github/workflows/release.yml](.github/workflows/release.yml)：
  运行测试 → PyInstaller 打包单文件 EXE → 自动创建 tag `v{版本号}` 并发布到
  [Releases](https://github.com/lincsoft/remove_oracle_schema/releases)。
- **版本号提升规则**：BUG 修复提升次版本（1.0→1.1）；新功能提升主版本、次版本归 0（1.4→2.0）。
- 若推送时该版本的 Release 已存在，则只构建不发布——因此每次要发新 Release 必须先提升版本号。
- 不发布 Release 的构建产物可在 Actions 页面的 Artifacts 中下载。

## 架构

```text
UI 层（PySide6）
  └─ 安全层（core/safety.py）    删除计划构建 + 确认令牌校验
       └─ 执行层（core/operations.py）  dry-run / 逐动作执行，失败即中止
            └─ 探查层（core/inspector.py） 只读查询数据字典视图
```

- **版本无关**：只使用 12c+ 全系版本共有的数据字典视图（`DBA_USERS`、`DBA_OBJECTS`、`DBA_DATA_FILES`、`V$DATABASE` 等）；内部账号用 `ORACLE_MAINTAINED='N'` 过滤，不硬编码名单。
- **多租户**：连接后检测 `V$DATABASE.CDB`，可切换到目标 PDB（`inspector.switch_pdb`）。
- **数据文件**：由 `DROP TABLESPACE ... INCLUDING CONTENTS AND DATAFILES` 让数据库自行删除，OS 层残留清理仅作为后续扩展（必须校验路径属于目标表空间）。

## 安全机制（不可绕过）

1. 任何删除动作必须先构建 `DropPlan` 并展示 dry-run 预览；
2. 执行时必须输入与计划期望文本完全一致的确认文本（如 schema 名）；
3. 界面上必须勾选"我已核对目标实例"，目标实例信息（host/service/用户）始终回显；
4. dry-run 模式不向数据库发送任何 SQL；执行时任一动作失败立即中止。
