"""修复：_BlockReader 误插在 WebDavClient 中间，挪到文件末尾。"""
from pathlib import Path

p = Path("nassync/webdav.py")
s = p.read_text(encoding="utf-8")

start = s.find("class _BlockReader:")
assert start > 0
marker = "\n    def walk(self, rel: str, progress_cb=None)"
end = s.find(marker, start)
assert end > start, "walk 锚点未找到"

block = s[start:end].rstrip() + "\n"
s = s[:start] + s[end + 1:]          # 摘除（保留 walk 的缩进结构）
s = s.rstrip() + "\n\n\n" + block
p.write_text(s, encoding="utf-8")
print("moved _BlockReader to EOF, len:", len(block))
