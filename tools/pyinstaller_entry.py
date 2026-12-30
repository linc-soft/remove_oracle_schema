"""PyInstaller 打包入口（仅供 release.yml 使用）。

PyInstaller 把入口脚本当作顶层模块 `__main__` 执行（没有所属包），
因此不能直接打包 src/oracle_cleaner/app.py——其中的相对导入
`from .ui.main_window import ...` 会报
"attempted relative import with no known parent package"。
此脚本位于包外，使用绝对导入，由 release.yml 传入 `--paths src` 打包。
"""

from oracle_cleaner.app import main

raise SystemExit(main())
