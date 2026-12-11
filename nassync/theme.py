"""全局设计令牌 v2（大厂质感：深空底色 + 分层表面 + 薄荷渐变主色）。

参考 Linear / Apple HIG 的设计语言：
- 更深的背景、更轻的表面层差，靠细腻的描边和留白建立层级
- 强调色只用在最关键的一两个动作上
- 字阶拉大对比：展示级 / 标题 / 正文 / 辅助 / 标签
"""

import sys

# ---- 色板（带蓝灰底调，避免死黑死灰） ----
BG = "#0F1214"          # 窗口底：深空
SURFACE = "#171A1D"     # 卡片
SURFACE_2 = "#1E2226"   # 行/胶囊
SURFACE_3 = "#272C31"   # hover
BORDER = "#252A2E"      # 描边
BORDER_LIGHT = "#31373D"  # 亮描边（按钮/输入框）

TEXT = "#F2F5F7"        # 主文字
TEXT_2 = "#9BA4AB"      # 次文字
TEXT_3 = "#67707A"      # 弱文字/占位

ACCENT = "#5EEAD4"      # 薄荷主色
ACCENT_2 = "#2DD4BF"    # 渐变尾色
ACCENT_HOVER = "#7DF3E1"
ACCENT_INK = "#062A22"  # 强调色上的文字
ACCENT_SOFT = "#132B27"  # 强调色的低调底

DANGER = "#FF7A85"
DANGER_HOVER = "#E5484D"
DANGER_SOFT = "#2E1D20"
WARN = "#FFC857"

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

# ---- 间距（4pt 节奏） ----
SPACE_XS = 4
SPACE_SM = 8
SPACE_MD = 12
SPACE_LG = 16
SPACE_XL = 24
SPACE_2XL = 32
