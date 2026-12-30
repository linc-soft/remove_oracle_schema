# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概述

针对 Oracle 数据库的清理工具：删除用户（User）、Schema 以及数据文件（Datafile）。

## 当前状态

仓库为全新项目（greenfield）：尚无任何源代码、构建脚本或测试。技术栈与构建工具尚未选定。首次添加代码时，应将实际的构建/测试命令补充到本文件。

- 远程仓库：`git@github.com:lincsoft/remove_oracle_schema.git`（分支 `main`）

## 领域背景（Oracle 特有）

- **User 与 Schema**：在 Oracle 中 schema 本质上是用户所拥有对象的集合，通常与 user 一一对应。删除 schema 即删除该用户及其全部对象（`DROP USER ... CASCADE`）。
- **数据文件**：数据文件属于表空间，不能直接删除处于在线状态的文件。正确顺序是先删除表空间（`DROP TABLESPACE ... INCLUDING CONTENTS AND DATAFILES`），再清理操作系统层面的文件残留。
- **删除顺序**：必须先处理依赖对象（外键、物化视图、作业、dblink 等），否则 DROP 会失败或留下孤儿对象。

## 安全性要求（本项目为高危破坏性工具）

- 任何执行 DROP / 删除数据文件的代码路径，必须先经过明确的确认机制（如 dry-run 预览、二次确认参数），禁止默认直接执行。
- 连接目标必须可校验：防止将删除操作误导向生产实例（例如要求显式传入 SID/服务名并在输出中回显）。
- 涉及数据文件路径的操作要校验路径确实属于目标表空间，避免误删无关文件。
