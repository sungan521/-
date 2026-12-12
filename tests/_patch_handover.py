"""一次性补丁：便携化测试脚本的死路径 + 修正引擎规则用例语义。"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELPER = '_DEPLOY_PY = __import__("pathlib").Path(__file__).resolve().parents[1] / "deploy" / "minas_dav_expand.py"\n'

for name in ("tests/test_changefeed.py", "tests/test_dav_integration.py"):
    p = ROOT / name
    s = p.read_text(encoding="utf-8")
    s = s.replace('"/Users/zelda/nas-sync/deploy/minas_dav_expand.py"', "str(_DEPLOY_PY)")
    s = s.replace('"/Users/zelda/nas-sync/deploy"', 'str(_DEPLOY_PY.parent)')
    # 在 sys.path 处理附近注入常量（若已有 import 块则插到第一个 sys.path 前）
    if "_DEPLOY_PY =" not in s:
        anchor = "sys.path.insert"
        idx = s.find(anchor)
        if idx >= 0:
            s = s[:idx] + HELPER + s[idx:]
        else:
            s = HELPER + s
    p.write_text(s, encoding="utf-8")
    print("portable path:", name)

# 修正引擎规则用例 1：同名同时间但大小不同 → 内容不同，必须上传（防丢改动）；
# 同名同时间且大小相同 → 零传输跳过。
p = ROOT / "tests/test_engine_rules.py"
s = p.read_text(encoding="utf-8")
s = s.replace(
    '# 1) 同名同修改时间、大小不同 → 零传输\nok &= run_case("同名同时间→跳过", 100, now, 999, now + 1, [])',
    '# 1) 同名同修改时间、大小相同 → 零传输跳过（安全语义：大小也必须一致，\n'
    '#    否则「同步后 2.5 秒内改文件」会被误判同一份而丢改动）\n'
    'ok &= run_case("同名同时间同大小→跳过", 100, now, 100, now + 1, [])\n'
    'ok &= run_case("同名同时间异大小→上传", 100, now, 999, now + 1, ["upload"])',
)
p.write_text(s, encoding="utf-8")
print("semantics: test_engine_rules.py case-1 updated")

# conftest：独立验证脚本不进 pytest 收集（它们自带 main/sys.exit，手动运行）
(ROOT / "tests/conftest.py").write_text(
    '"""独立验证脚本（自带 sys.exit 的手动工具）不参与 pytest 收集。"""\n\n'
    'collect_ignore = [\n'
    '    "test_engine_rules.py",\n'
    '    "test_changefeed.py",\n'
    '    "test_dav_integration.py",\n'
    '    "ui_composite.py",\n'
    '    "ui_diff.py",\n'
    ']\n',
    encoding="utf-8",
)
print("conftest.py written")
