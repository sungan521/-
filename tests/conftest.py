"""独立验证脚本（自带 sys.exit 的手动工具）不参与 pytest 收集。"""

collect_ignore = [
    "test_engine_rules.py",
    "test_changefeed.py",
    "test_dav_integration.py",
    "ui_composite.py",
    "ui_diff.py",
]
