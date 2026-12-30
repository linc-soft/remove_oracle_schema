"""版本号提升工具。

版本格式 v主.次（如 v1.0）：
  fix     BUG 修复：次版本 +1        （v1.3 -> v1.4）
  feature 新功能添加：主版本 +1，次版本归 0（v1.4 -> v2.0）

用法：python tools/bump_version.py fix|feature
提交代码前运行本脚本；若推送时版本号对应的 Release 已存在，将不会生成新 Release。
"""

from __future__ import annotations

import pathlib
import re
import sys

# Windows 控制台可能是 cp936/cp932 等非 UTF-8 编码，避免中文输出报错
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

VERSION_FILE = (
    pathlib.Path(__file__).resolve().parent.parent
    / "src" / "oracle_cleaner" / "_version.py"
)


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode not in ("fix", "feature"):
        print(__doc__)
        return 1

    text = VERSION_FILE.read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*"(\d+)\.(\d+)"', text)
    if not match:
        print(f"无法在 {VERSION_FILE} 中解析版本号")
        return 1

    major, minor = int(match.group(1)), int(match.group(2))
    if mode == "fix":
        minor += 1
    else:
        major += 1
        minor = 0

    new_version = f"{major}.{minor}"
    text = re.sub(
        r'__version__\s*=\s*"\d+\.\d+"',
        f'__version__ = "{new_version}"',
        text,
    )
    VERSION_FILE.write_text(text, encoding="utf-8")
    print(f"版本号已提升为 v{new_version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
