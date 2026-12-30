# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概述

针对 Oracle 数据库的清理工具：删除用户（User）、Schema 以及数据文件（Datafile）。

## 当前状态

已选定技术栈并搭建骨架：**Python 3.11+ / `oracledb`（thin 模式）/ tkinter（标准库 GUI）/ pytest**，src 布局。
（v4.0 起从 PySide6 换为 tkinter：打包体积从 ~50MB 降至 ~15MB，核心层不受影响。）

### 构建/测试命令

```bash
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"        # 安装依赖
.venv/Scripts/pytest                          # 运行测试
.venv/Scripts/python -m oracle_cleaner        # 启动 GUI
.venv/Scripts/python tools/bump_version.py fix|feature  # 提升版本号（提交前）
```

### 版本与发布

版本号唯一来源 `src/oracle_cleaner/_version.py`；推送到 main 触发 GitHub Actions
（`.github/workflows/release.yml`）测试 + PyInstaller 打包并发布 Release `v{版本号}`。
规则：BUG 修复次版本 +1；新功能主版本 +1、次版本归 0。该版本 Release 已存在时只构建不发布。

### 代码结构

- `src/oracle_cleaner/core/models.py` — 数据模型（DbTarget / DropPlan 等）
- `src/oracle_cleaner/core/inspector.py` — 只读数据字典查询（版本无关）
- `src/oracle_cleaner/core/safety.py` — 删除计划构建 + 确认令牌校验
- `src/oracle_cleaner/core/operations.py` — 计划执行（dry_run 默认 True）
- `src/oracle_cleaner/ui/` — tkinter 界面（连接表单 / 计划确认对话框 / 后台 Worker：线程 + after 轮询回传主线程）

- 远程仓库：`git@github.com:lincsoft/remove_oracle_schema.git`（分支 `main`）

## 领域背景（Oracle 特有）

- **User 与 Schema**：在 Oracle 中 schema 本质上是用户所拥有对象的集合，通常与 user 一一对应。删除 schema 即删除该用户及其全部对象（`DROP USER ... CASCADE`）。
- **数据文件**：数据文件属于表空间，不能直接删除处于在线状态的文件。正确顺序是先删除表空间（`DROP TABLESPACE ... INCLUDING CONTENTS AND DATAFILES`），再清理操作系统层面的文件残留。
- **删除顺序**：必须先处理依赖对象（外键、物化视图、作业、dblink 等），否则 DROP 会失败或留下孤儿对象。

## 安全性要求（本项目为高危破坏性工具）

- 任何执行 DROP / 删除数据文件的代码路径，必须先经过明确的确认机制（如 dry-run 预览、二次确认参数），禁止默认直接执行。
- 连接目标必须可校验：防止将删除操作误导向生产实例（例如要求显式传入 SID/服务名并在输出中回显）。
- 涉及数据文件路径的操作要校验路径确实属于目标表空间，避免误删无关文件。
