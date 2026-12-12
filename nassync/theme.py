"""全局设计令牌 v3（流霞粉紫 · 浮空真玻璃）。

设计稿：design-demos/第二季-静态真玻璃.html（B）——
粉雪底 + 珊瑚→品红→紫渐变 + 白粉卡片 + 粉玻璃导航；静态无装饰动效。
"""

import sys

# ---- 色板（粉紫族：底/面/线/字同族不同明度） ----
BG = "#FBEFF5"          # 窗口底：粉雪
SURFACE = "#FFFFFF"     # 卡片
SURFACE_2 = "#FDF3F8"   # 行/胶囊
SURFACE_3 = "#F7E4F0"   # hover
BORDER = "#F0D8E8"      # 描边
BORDER_LIGHT = "#E8C8DE"  # 亮描边（按钮/输入框）

TEXT = "#46203E"        # 主文字（深梅）
TEXT_2 = "#9A6B8D"      # 次文字
TEXT_3 = "#B98FAD"      # 弱文字/占位

ACCENT = "#E858A8"      # 品红主色
ACCENT_2 = "#8B5CF6"    # 渐变尾色（紫）
ACCENT_HOVER = "#F06BB4"
ACCENT_INK = "#FFFFFF"  # 强调色上的文字
ACCENT_SOFT = "#FBE2F0"  # 强调色的低调底

DANGER = "#E5484D"
DANGER_HOVER = "#C93A3F"
DANGER_SOFT = "#FCE4E6"
WARN = "#E8963A"

# ---- 圆角 ----
RADIUS_SM = 8
RADIUS_MD = 12
RADIUS_LG = 16
RADIUS_PILL = 999

# ---- 字体（按平台取最优中文字体） ----
FONT_FAMILY = "PingFang SC" if sys.platform == "darwin" else "Microsoft YaHei UI"

DISPLAY = (FONT_FAMILY, 27, "bold")    # 状态大标题
TITLE = (FONT_FAMILY, 15, "bold")      # 窗口标题
H3 = (FONT_FAMILY, 13, "bold")         # 卡片标题
BODY = (FONT_FAMILY, 12)               # 正文
BODY_SM = (FONT_FAMILY, 11)            # 辅助
LABEL = (FONT_FAMILY, 10)              # 标签/徽标

# ---- 字阶（对齐 Apple HIG：macOS 正文 13pt、下限 10pt、字重只用 Regular/Semibold/Bold） ----
T_TITLE = (FONT_FAMILY, 22, "bold")     # 状态大标题（SF Display 区）
T_HEAD = (FONT_FAMILY, 15, "bold")      # 区块标题 / 状态值
T_BODY_B = (FONT_FAMILY, 12, "bold")    # 正文强调 / 卡片标题（mac 默认 13pt）
T_BODY = (FONT_FAMILY, 12)              # 正文
T_CAP = (FONT_FAMILY, 10)               # 辅助说明（Caption）
T_MICRO = (FONT_FAMILY, 9)             # 徽标 / 次级标签（HIG 下限）

# ---- 间距（8pt 网格） ----
SPACE_XS = 4
SPACE_SM = 8
SPACE_MD = 12
SPACE_LG = 16
SPACE_XL = 24
SPACE_2XL = 32
