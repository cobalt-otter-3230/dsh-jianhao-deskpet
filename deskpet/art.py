"""建豪的 Q 版形象绘制引擎。

所有造型都由下面的代码“画”出来，不依赖任何外部图片素材：
参考照片里的男生 → 蓬松黑发、细框眼镜与淡蓝镜片反光、白色连帽外套、
黑色抽绳、深色内搭、左耳白色耳机，以及一点温和的书卷气。

坐标系是 420 × 500 的逻辑像素，先用 4 倍超采样绘制，再缩小得到平滑边缘。
"""

from __future__ import annotations

import math
from typing import Iterable, Sequence

from PIL import Image, ImageChops, ImageDraw, ImageFilter

W, H = 420, 500
CX = 210.0
GROUND_Y = 468.0          # 脚下的地面基准线（阴影中心）
SS = 4                    # 绘制超采样倍数

# ---------------------------------------------------------------------------
# 配色
# ---------------------------------------------------------------------------
HAIR_BACK = "#1D1F2C"
HAIR_FRONT = "#282B3D"
HAIR_DARK = "#171925"
HAIR_OUTLINE = "#10111A"
HAIR_SHADES = ("#222536", "#282B3D", "#2C2F43", "#24273A", "#303349")
HAIR_GLINT = "#4B5578"
HAIR_GLINT_SOFT = "#3C4563"

SKIN = "#FFE2CE"
SKIN_SHADE = "#F9C9B0"
SKIN_LINE = "#6C443D"
SKIN_SOFT_LINE = "#D18F7D"
BLUSH = "#FF8FA3"
MOUTH_DARK = "#7D3744"
MOUTH_LINE = "#542C35"
TONGUE = "#F58D9D"

JACKET = "#FBF6EA"
JACKET_SHADE = "#EDE3D2"
JACKET_LINE = "#594942"
JACKET_FOLD = "#D8C9B3"
HOOD_FILL = "#F1E8D8"
DRAWSTRING = "#39343B"
INNER_SHIRT = "#2A2C37"

PANTS = "#313B54"
PANTS_LINE = "#1F2637"
SHOE = "#FFFDF8"
SHOE_LINE = "#51464A"
SOLE = "#DCD4CA"

FRAME = "#292535"
FRAME_GLINT = "#514A63"
# 偏冷的蓝紫色镜片反光：参考照片里眼镜映着屏幕的蓝光。
LENS_TINT = (124, 180, 255)
LENS_GLINT = (175, 228, 255)


def _tint(color: str, amount: float) -> tuple[int, int, int]:
    """把 #RRGGBB 朝白色或黑色挪一点，amount 为 -1..1。"""
    color = color.lstrip("#")
    r, g, b = (int(color[i:i + 2], 16) for i in (0, 2, 4))
    if amount >= 0:
        r, g, b = (round(c + (255 - c) * amount) for c in (r, g, b))
    else:
        r, g, b = (round(c * (1 + amount)) for c in (r, g, b))
    return r, g, b


def _quad(p0, p1, p2, steps: int = 22) -> list[tuple[float, float]]:
    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        pts.append((u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
                    u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]))
    return pts


def _cubic(p0, p1, p2, p3, steps: int = 26) -> list[tuple[float, float]]:
    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        pts.append((
            u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
            u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1],
        ))
    return pts


def _smooth_closed(points: Sequence[tuple[float, float]], steps: int = 14) -> list[tuple[float, float]]:
    """用 Catmull-Rom 样条把控制点变成一条圆润的闭合曲线。"""
    n = len(points)
    out: list[tuple[float, float]] = []
    for i in range(n):
        p0 = points[(i - 1) % n]
        p1 = points[i]
        p2 = points[(i + 1) % n]
        p3 = points[(i + 2) % n]
        for s in range(steps):
            t = s / steps
            t2, t3 = t * t, t * t * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t
                       + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                       + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t
                       + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                       + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            out.append((x, y))
    return out


def _mirror_x(pts: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
    return [(2 * CX - x, y) for x, y in pts]


class Pen:
    """逻辑坐标 → 超采样像素的绘图助手。"""

    def __init__(self, image: Image.Image):
        self.image = image
        self.draw = ImageDraw.Draw(image)

    @staticmethod
    def _s(value: float) -> int:
        return int(round(value * SS))

    def _pts(self, points):
        return [(self._s(x), self._s(y)) for x, y in points]

    def _box(self, bbox):
        return tuple(self._s(v) for v in bbox)

    def ellipse(self, bbox, fill=None, outline=None, width: float = 0.0):
        self.draw.ellipse(self._box(bbox), fill=fill, outline=outline, width=self._s(width))

    def rounded_rect(self, bbox, radius: float, fill=None, outline=None, width: float = 0.0):
        self.draw.rounded_rectangle(self._box(bbox), radius=self._s(radius),
                                    fill=fill, outline=outline, width=self._s(width))

    def rect(self, bbox, fill):
        self.draw.rectangle(self._box(bbox), fill=fill)

    def polygon(self, points, fill=None, outline=None, width: float = 0.0):
        pts = self._pts(points)
        self.draw.polygon(pts, fill=fill)
        if outline is not None and width > 0:
            self.draw.line(pts + [pts[0]], fill=outline, width=self._s(width), joint="curve")

    def line(self, points, fill, width: float):
        self.draw.line(self._pts(points), fill=fill, width=self._s(width), joint="curve")

    def circle(self, center, radius: float, fill=None, outline=None, width: float = 0.0):
        cx, cy = center
        self.ellipse((cx - radius, cy - radius, cx + radius, cy + radius),
                     fill=fill, outline=outline, width=width)

    def pieslice(self, bbox, start: float, end: float, fill, outline=None, width: float = 0.0):
        self.draw.pieslice(self._box(bbox), start=start, end=end, fill=fill,
                           outline=outline, width=self._s(width))

    def arc(self, bbox, start: float, end: float, fill, width: float):
        self.draw.arc(self._box(bbox), start=start, end=end, fill=fill, width=self._s(width))


class Canvas:
    """带透明叠加能力的高分辨率画布。"""

    def __init__(self, logical_size: tuple[int, int] = (W, H)):
        self.size = (logical_size[0] * SS, logical_size[1] * SS)
        self.image = Image.new("RGBA", self.size, (0, 0, 0, 0))
        self.pen = Pen(self.image)

    def translucent(self, rgba: tuple[int, int, int, int], draw_fn, blur: float = 0.0):
        layer = Image.new("RGBA", self.size, (0, 0, 0, 0))
        draw_fn(Pen(layer))
        if blur > 0:
            layer = layer.filter(ImageFilter.GaussianBlur(blur * SS))
        self.image = Image.alpha_composite(self.image, layer)
        self.pen = Pen(self.image)


# ---------------------------------------------------------------------------
# 头发
# ---------------------------------------------------------------------------
def _draw_back_hair(p: Pen) -> None:
    """后脑勺的蓬松发量，给整个角色一个圆润的轮廓。"""
    silhouette = [
        (210, 128), (247, 130), (281, 140), (310, 158), (326, 183),
        (334, 215), (333, 243), (324, 272), (321, 292), (310, 302),
        (286, 300), (250, 292), (210, 288), (170, 292), (134, 300),
        (110, 302), (99, 292), (96, 272), (87, 243), (86, 215),
        (94, 183), (110, 158), (139, 140), (173, 130),
    ]
    pts = _smooth_closed(silhouette, steps=12)
    p.polygon(pts, fill=HAIR_BACK, outline=HAIR_OUTLINE, width=5.0)

    # 两侧翘起的一点点发梢，让轮廓不那么规整。
    for mirror in (False, True):
        tuft = [(96, 229), (80, 239), (82, 250), (94, 247)]
        if mirror:
            tuft = _mirror_x(tuft)
        p.polygon(_smooth_closed(tuft, steps=8), fill=HAIR_BACK, outline=HAIR_OUTLINE, width=4.0)
        tuft2 = [(98, 268), (85, 277), (90, 286), (103, 280)]
        if mirror:
            tuft2 = _mirror_x(tuft2)
        p.polygon(_smooth_closed(tuft2, steps=8), fill=HAIR_BACK, outline=HAIR_OUTLINE, width=4.0)


def _draw_lock(p: Pen, root_l, root_r, tip, ctrl_l, ctrl_r, fill: str,
               outline: str | None = None, outline_w: float = 2.0) -> None:
    """一片从发根收束到发梢的刘海。两条二次贝塞尔曲线围成叶片形。"""
    side_a = _quad(root_l, ctrl_l, tip, steps=20)
    side_b = _quad(tip, ctrl_r, root_r, steps=20)
    pts = side_a + side_b[1:]
    p.polygon(pts, fill=fill)
    if outline:
        # 只描一侧，像一缕发丝的分界线，不会显得生硬。
        p.line(side_b, fill=outline, width=outline_w)


def _draw_front_hair(c: Canvas) -> None:
    p = c.pen

    # 头顶的蓬松发冠：先铺一层圆润的底色。
    p.ellipse((96, 132, 324, 236), fill=HAIR_FRONT)
    p.ellipse((106, 133, 314, 222), fill=_tint(HAIR_FRONT, 0.025))

    # ---- 两侧鬓角，贴着太阳穴垂到耳边 ----
    _draw_lock(p, (118, 174), (158, 174), (102, 262), (103, 198), (132, 231),
               "#202231", HAIR_OUTLINE, 2.2)
    _draw_lock(p, (262, 174), (302, 174), (318, 262), (288, 231), (317, 198),
               "#232536", HAIR_OUTLINE, 2.2)

    # ---- 后层：外侧较长的刘海 ----
    _draw_lock(p, (140, 164), (177, 170), (117, 240), (115, 185), (136, 219),
               HAIR_SHADES[0], HAIR_DARK, 1.8)
    _draw_lock(p, (244, 170), (280, 164), (303, 241), (284, 219), (305, 185),
               HAIR_SHADES[0], HAIR_DARK, 1.8)

    # ---- 中层：覆盖额头的大片发束 ----
    _draw_lock(p, (150, 164), (190, 168), (140, 234), (132, 190), (163, 213),
               HAIR_SHADES[1], HAIR_DARK, 1.9)
    _draw_lock(p, (231, 168), (270, 164), (281, 235), (258, 213), (288, 191),
               HAIR_SHADES[1], HAIR_DARK, 1.9)

    _draw_lock(p, (164, 165), (204, 164), (174, 226), (151, 187), (185, 203),
               HAIR_SHADES[2], HAIR_DARK, 1.8)
    _draw_lock(p, (217, 165), (257, 166), (249, 227), (237, 203), (273, 188),
               HAIR_SHADES[2], HAIR_DARK, 1.8)

    # ---- 前层：靠近中分的几缕轻快碎发 ----
    _draw_lock(p, (185, 164), (214, 163), (202, 222), (177, 183), (208, 194),
               HAIR_SHADES[3], HAIR_DARK, 1.6)
    _draw_lock(p, (208, 163), (239, 165), (230, 229), (213, 191), (243, 192),
               HAIR_SHADES[4], HAIR_DARK, 1.6)

    # 一两根翘起的发丝，增加少年感。
    _draw_lock(p, (184, 155), (196, 146), (166, 153), (175, 144), (178, 151),
               HAIR_FRONT, HAIR_OUTLINE, 1.3)
    _draw_lock(p, (224, 148), (243, 155), (256, 139), (234, 141), (244, 151),
               HAIR_FRONT, HAIR_OUTLINE, 1.3)

    # ---- 发丝高光：克制的蓝灰色弧线，暗色壁纸上也能看清发型 ----
    glints = [
        ([(143, 173), (154, 158), (174, 149)], HAIR_GLINT, 2.9),
        ([(172, 153), (193, 146), (212, 147)], HAIR_GLINT_SOFT, 2.0),
        ([(236, 149), (253, 149), (271, 157)], HAIR_GLINT, 2.6),
        ([(274, 160), (287, 167), (296, 178)], HAIR_GLINT_SOFT, 2.1),
        ([(163, 199), (169, 187), (179, 180)], HAIR_GLINT_SOFT, 1.7),
        ([(235, 199), (243, 184), (255, 179)], HAIR_GLINT_SOFT, 1.7),
    ]
    for pts, color, w in glints:
        p.line(_quad(*pts, steps=16), color, w)


# ---------------------------------------------------------------------------
# 脸与五官
# ---------------------------------------------------------------------------
EX = (164.0, 256.0)
EYE_Y = 262.0


def _draw_earbud(p: Pen) -> None:
    """参考照片里左耳的白色无线耳机。"""
    # 耳机柄
    p.rounded_rect((96.5, 278, 105, 302), 4.2, fill="#FFFDF8", outline="#A9ADB8", width=1.8)
    # 耳机头
    p.ellipse((94.5, 270.5, 106.5, 284), fill="#FFFDF8", outline="#A9ADB8", width=1.8)
    p.ellipse((97, 274, 101, 278), fill="#E8EDF5")


def _draw_sweat_drop(p: Pen) -> None:
    """被拎起来时额角冒出的一滴小汗珠。"""
    x, y = 322.0, 209.0
    drop = [(x, y - 13), (x + 8.6, y + 1), (x + 7.2, y + 7),
            (x + 3.6, y + 11), (x, y + 12), (x - 3.6, y + 11),
            (x - 7.2, y + 7), (x - 8.6, y + 1)]
    p.polygon(drop, fill="#8DDDF8", outline="#4A9EBD", width=2.2)
    p.ellipse((x - 3.8, y + 1.2, x - 0.4, y + 6.0), fill="#E8FAFF")


def _draw_face_base(c: Canvas, blush: float) -> None:
    p = c.pen
    # 耳朵
    p.ellipse((86, 254, 122, 303), fill=SKIN, outline=SKIN_LINE, width=4.4)
    p.ellipse((298, 254, 334, 303), fill=SKIN, outline=SKIN_LINE, width=4.4)
    # 耳窝的暖色
    p.ellipse((95, 268, 111, 291), fill="#F7BFAE")
    p.ellipse((309, 268, 325, 291), fill="#F7BFAE")

    # 肉嘟嘟的脸
    p.ellipse((106, 157, 314, 337), fill=SKIN, outline=SKIN_LINE, width=4.6)

    # 下巴与发际的柔和阴影（用半透明层叠加，不影响线稿）
    def shade(pen: Pen):
        pen.ellipse((118, 174, 302, 246), fill=(*_tint(SKIN_SHADE, -0.02), 80))
    c.translucent((0, 0, 0, 0), shade, blur=15)
    p = c.pen

    # 腮红：先把一团柔和的粉色晕开，再画几道很淡的小斜线。
    if blush > 0.01:
        def draw_blush(pen: Pen):
            alpha = int(52 + 78 * blush)
            for ex in EX:
                pen.ellipse((ex - 29, 288, ex + 9, 305), fill=(*_tint(BLUSH, 0.02), alpha))
                pen.ellipse((ex - 8, 287, ex + 30, 304), fill=(*_tint(BLUSH, 0.02), int(alpha * 0.9)))
        c.translucent((0, 0, 0, 0), draw_blush, blur=3.2)
        p = c.pen


def _draw_eye_open(p: Pen, ex: float, ey: float) -> None:
    w, h = 31.0, 41.0
    p.ellipse((ex - w / 2, ey - h / 2, ex + w / 2, ey + h / 2), fill="#2A1F2B")
    # 下半圈的暖棕反光
    p.ellipse((ex - 12.5, ey - 2, ex + 12.5, ey + 18.5), fill="#694850")
    p.ellipse((ex - 10.0, ey + 2, ex + 10.0, ey + 15.5), fill="#8A6060")
    # 瞳孔
    p.ellipse((ex - 7.4, ey - 8.5, ex + 7.4, ey + 11.5), fill="#1A131D")
    # 高光
    p.ellipse((ex - 10.2, ey - 14.2, ex - 1.6, ey - 4.2), fill="#FFFFFF")
    p.ellipse((ex + 4.6, ey + 6.6, ex + 9.6, ey + 11.6), fill="#FFF3E0")
    p.ellipse((ex - 7.0, ey + 8.5, ex - 4.4, ey + 11.1), fill="#FFE3D1")
    # 上睫毛：薄薄一笔
    lid = _quad((ex - 15.4, ey - 9), (ex, ey - 24), (ex + 15.4, ey - 9), steps=14)
    p.line(lid, "#19131D", 3.2)


def _draw_eye_half(p: Pen, ex: float, ey: float) -> None:
    p.ellipse((ex - 15.2, ey + 1.5, ex + 15.2, ey + 19.5), fill="#2A1F2B")
    p.ellipse((ex - 10.4, ey + 6.2, ex + 10.4, ey + 18), fill="#694850")
    p.ellipse((ex - 6.2, ey + 6.2, ex + 6.2, ey + 15.6), fill="#1A131D")
    p.ellipse((ex - 8.5, ey + 5.6, ex - 2.8, ey + 11.4), fill="#FFFFFF")
    lid = _quad((ex - 16, ey + 4), (ex, ey + 0.5), (ex + 16, ey + 4), steps=12)
    p.line(lid, "#19131D", 3.4)


def _draw_eye_reserved(p: Pen, ex: float, ey: float) -> None:
    """闷骚模式：眼睑半垂、眼神悄悄飘向一边，表面还在装淡定。"""
    w, h = 31.0, 32.0
    cy = ey + 4.5
    gaze = 2.4  # 视线不直视对方，悄悄偏开一点
    p.ellipse((ex - w / 2, cy - h / 2, ex + w / 2, cy + h / 2), fill="#2A1F2B")
    # 暖棕反光仍然保留，眼神是有温度的，只是不肯直说
    p.ellipse((ex - 12.0 + gaze * 0.45, cy - 1.0, ex + 12.0 + gaze * 0.45, cy + 16.0), fill="#6D4B53")
    p.ellipse((ex - 9.4 + gaze * 0.45, cy + 2.0, ex + 9.4 + gaze * 0.45, cy + 13.6), fill="#91666A")
    # 瞳孔和高光一起偏开，形成“别过头不敢看我”的余光
    p.ellipse((ex - 6.6 + gaze, cy - 6.8, ex + 6.6 + gaze, cy + 10.5), fill="#1A131D")
    p.ellipse((ex - 8.6 + gaze, cy - 11.6, ex - 1.4 + gaze, cy - 3.2), fill="#FFFFFF")
    p.ellipse((ex + 4.5 + gaze, cy + 5.6, ex + 8.7 + gaze, cy + 9.9), fill="#FFF3E0")
    # 上眼睑压低，遮住一点眼睛的圆，看起来更克制、更懒散
    lid = _quad((ex - 15.9, cy - 2.6), (ex + 0.5 + gaze * 0.25, cy - 15.8), (ex + 15.9, cy - 3.0), steps=16)
    p.line(lid, "#18121C", 3.8)


def _draw_eye_closed_soft(p: Pen, ex: float, ey: float) -> None:
    curve = _quad((ex - 15.5, ey + 2), (ex, ey + 15), (ex + 15.5, ey + 2), steps=18)
    p.line(curve, "#2A1D29", 3.8)
    # 眼尾的小睫毛
    p.line([(ex - 15.5, ey + 2), (ex - 18.5, ey - 0.5)], "#2A1D29", 2.4)
    p.line([(ex + 15.5, ey + 2), (ex + 18.5, ey - 0.5)], "#2A1D29", 2.4)


def _draw_eye_closed_happy(p: Pen, ex: float, ey: float) -> None:
    curve = _quad((ex - 16, ey + 7), (ex, ey - 22), (ex + 16, ey + 7), steps=20)
    p.line(curve, "#2A1D29", 4.2)
    p.line([(ex - 16, ey + 7), (ex - 20, ey + 4.5)], "#2A1D29", 2.6)
    p.line([(ex + 16, ey + 7), (ex + 20, ey + 4.5)], "#2A1D29", 2.6)


def _draw_eye_surprised(p: Pen, ex: float, ey: float) -> None:
    p.ellipse((ex - 16.5, ey - 18.5, ex + 16.5, ey + 19.5), fill="#FFFDF7", outline="#2A1D29", width=3.3)
    p.ellipse((ex - 10.5, ey - 11, ex + 10.5, ey + 12.5), fill="#2E202B")
    p.ellipse((ex - 5.8, ey - 5.5, ex + 5.8, ey + 7.5), fill="#19121C")
    p.ellipse((ex - 7.4, ey - 9.8, ex - 1.6, ey - 3.4), fill="#FFFFFF")
    p.ellipse((ex + 2.6, ey + 4.0, ex + 6.4, ey + 7.8), fill="#FFF3E0")


def _draw_eyes(c: Canvas, expression: str) -> None:
    p = c.pen
    for ex in EX:
        if expression == "blink_half":
            _draw_eye_half(p, ex, EYE_Y)
        elif expression == "blink_closed":
            _draw_eye_closed_soft(p, ex, EYE_Y)
        elif expression == "reserved":
            _draw_eye_reserved(p, ex, EYE_Y)
        elif expression == "shy":
            # 被顺毛时闭上眼睛、低着头，嘴角还勉强抿着
            _draw_eye_closed_soft(p, ex, EYE_Y + 1.0)
        elif expression == "happy":
            _draw_eye_closed_happy(p, ex, EYE_Y)
        elif expression == "surprised":
            _draw_eye_surprised(p, ex, EYE_Y)
        else:
            _draw_eye_open(p, ex, EYE_Y)


def _draw_mouth(p: Pen, mood: str) -> None:
    if mood == "open_smile":
        # 张口笑：下半圆 + 小舌头
        p.pieslice((197, 295, 223, 316), 0, 180, fill=MOUTH_DARK)
        p.ellipse((204.5, 306.5, 215.5, 315.2), fill=TONGUE)
        arc = [(x, y) for x, y in _quad((197, 300), (210, 298), (223, 300), steps=12)]
        p.line(arc, MOUTH_LINE, 2.8)
        lower = []
        for i in range(25):
            a = math.radians(i * 180 / 24)
            lower.append((210 + 13 * math.cos(a), 305 + 10.5 * math.sin(a)))
        p.line(lower, MOUTH_LINE, 2.8)
    elif mood == "small_o":
        p.ellipse((202, 297.5, 218, 314), fill=MOUTH_DARK, outline=MOUTH_LINE, width=3.0)
        p.ellipse((206, 307, 214, 312.5), fill=TONGUE)
    elif mood == "determined":
        arc = _quad((201, 305), (210, 302), (219, 305), steps=12)
        p.line(arc, MOUTH_LINE, 3.2)
    elif mood == "smirk":
        # 不对称的浅笑：右边嘴角先一步出卖了心情
        arc = _quad((200.5, 303.0), (210.0, 307.8), (221.2, 300.6), steps=20)
        p.line(arc, MOUTH_LINE, 3.25)
    elif mood == "pout":
        # 抿着的小嘴带一点波浪，像在忍着笑意和害羞
        first = _quad((201.5, 304.2), (205.8, 307.0), (210.0, 303.8), steps=12)
        second = _quad((210.0, 303.8), (214.2, 300.8), (218.5, 303.6), steps=12)
        p.line(first + second[1:], MOUTH_LINE, 3.05)
    else:
        # 温和的闭口微笑
        smile = _quad((200, 301.5), (210, 310.5), (220, 301.5), steps=18)
        p.line(smile, MOUTH_LINE, 3.3)


def _draw_glasses(c: Canvas) -> None:
    """细框眼镜：淡蓝镜片 + 两道像屏幕反光的高光。"""
    boxes = [(124.0, 231.0, 204.0, 293.0), (216.0, 231.0, 296.0, 293.0)]
    radius = 19.0
    hi_size = c.size

    # 镜片蒙版
    mask = Image.new("L", hi_size, 0)
    md = ImageDraw.Draw(mask)
    for x1, y1, x2, y2 in boxes:
        md.rounded_rectangle((round(x1 * SS), round(y1 * SS), round(x2 * SS), round(y2 * SS)),
                             radius=round(radius * SS), fill=255)

    # 淡蓝色染色
    tint_alpha = mask.point(lambda value: int(value * 0.15))
    tint = Image.new("RGBA", hi_size, (*LENS_TINT, 0))
    tint.putalpha(tint_alpha)
    c.image = Image.alpha_composite(c.image, tint)

    # 反光条纹
    glare = Image.new("RGBA", hi_size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glare)

    def hl_line(points, width, alpha):
        pts = [(int(x * SS), int(y * SS)) for x, y in points]
        gd.line(pts, fill=(*LENS_GLINT, alpha), width=int(width * SS), joint="curve")

    for x1, y1, x2, y2 in boxes:
        # 右上方一长一短的斜向反光，略带冷色调。
        hl_line([(x1 + 42, y1 + 11), (x1 + 25, y1 + 37)], 5.0, 116)
        hl_line([(x1 + 51, y1 + 12), (x1 + 39, y1 + 30)], 2.4, 84)
        # 左下角一点点冷光
        gd.ellipse((int((x1 + 11) * SS), int((y1 + 42) * SS),
                    int((x1 + 20) * SS), int((y1 + 48) * SS)), fill=(190, 230, 255, 62))
    # 高光只留在镜片里
    ar, ag, ab, aa = glare.split()
    aa = ImageChops.multiply(aa, mask)
    glare.putalpha(aa)
    c.image = Image.alpha_composite(c.image, glare)

    p = Pen(c.image)
    # 镜框
    for x1, y1, x2, y2 in boxes:
        p.rounded_rect((x1, y1, x2, y2), radius, outline=FRAME, width=4.7)
        # 上框一条很细的紫灰色提亮
        p.line([(x1 + 14, y1 + 3.0), (x1 + 38, y1 + 2.2)], FRAME_GLINT, 1.4)
    # 鼻梁
    bridge = _quad((204, 260), (210, 255.5), (216, 260), steps=12)
    p.line(bridge, FRAME, 4.2)
    # 镜腿：从镜框两端向耳边延伸
    p.line([(124.5, 257), (118.5, 256), (113, 258), (107, 261.5)], FRAME, 3.8)
    p.line([(295.5, 257), (301.5, 256), (308, 258), (314, 261.5)], FRAME, 3.8)
    c.pen = Pen(c.image)


def _draw_nose(p: Pen) -> None:
    # 小巧的鼻尖，用两笔暖棕色带过
    p.line(_quad((207.2, 282.5), (210.2, 285.8), (213.4, 282.3), steps=10), "#C98B78", 2.5)


# ---------------------------------------------------------------------------
# 身体与服装
# ---------------------------------------------------------------------------
def _draw_tube(p: Pen, points: Sequence[tuple[float, float]], radius: float,
               fill: str, outline: str, outline_width: float = 4.2) -> None:
    """画一条带描边的圆润软管（手臂、袖子）。"""
    outer = radius + outline_width
    p.line(points, outline, outer * 2)
    for x, y in points:
        p.circle((x, y), outer, fill=outline)
    p.line(points, fill, radius * 2)
    for x, y in points:
        p.circle((x, y), radius, fill=fill)


def _draw_hand(p: Pen, center: tuple[float, float], radius: float = 10.8) -> None:
    x, y = center
    p.circle((x, y), radius, fill=SKIN, outline=SKIN_LINE, width=4.0)
    # 手心里一点点暖色
    p.circle((x + 1.5, y + 2.0), radius * 0.45, fill="#FFD5BE")


def _arm_down(p: Pen, side: int) -> None:
    """自然下垂的手臂。side=-1 左（观众视角），+1 右。"""
    shoulder = (CX + side * 58, 343.0)
    wrist = (CX + side * 72.5, 393.0)
    _draw_tube(p, [shoulder, wrist], 12.2, JACKET_SHADE, JACKET_LINE)
    # 袖口一侧的浅褶
    p.line([(wrist[0] - side * 3, wrist[1] - 1.5),
            (wrist[0] + side * 3.5, wrist[1] + 2.5)], JACKET_FOLD, 2.2)
    direction = (wrist[0] - shoulder[0], wrist[1] - shoulder[1])
    length = math.hypot(*direction)
    ux, uy = direction[0] / length, direction[1] / length
    _draw_hand(p, (wrist[0] + ux * 6.5, wrist[1] + uy * 6.5), 10.4)


def _raised_arm_points(side: int, phi: float) -> list[tuple[float, float]]:
    """举起手臂的三个关节点：肩、肘、腕。phi 为前臂偏离竖直方向的角度（度）。"""
    shoulder = (CX + side * 57.0, 345.0)
    elbow = (CX + side * 88.0, 320.0)
    rad = math.radians(phi)
    wrist = (elbow[0] + side * math.sin(rad) * 32.0,
             elbow[1] - math.cos(rad) * 32.0)
    return [shoulder, elbow, wrist]


def _draw_raised_arm(p: Pen, side: int, phi: float, hand_radius: float = 11.4) -> None:
    pts = _raised_arm_points(side, phi)
    _draw_tube(p, pts, 11.8, JACKET, JACKET_LINE)
    # 袖管上的轻微阴影，区分前臂
    e, w = pts[1], pts[2]
    dx, dy = w[0] - e[0], w[1] - e[1]
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    inner = [(e[0] + ux * 9 + nx * 7.5, e[1] + uy * 9 + ny * 7.5),
             (w[0] - ux * 5 + nx * 7.0, w[1] - uy * 5 + ny * 7.0)]
    p.line(inner, JACKET_SHADE, 2.6)
    # 袖口小弧线
    cuff = [(w[0] - ux * 3 + nx * 8.5, w[1] - uy * 3 + ny * 8.5),
            (w[0] - ux * 3.5, w[1] - uy * 3.5),
            (w[0] - ux * 3 - nx * 8.5, w[1] - uy * 3 - ny * 8.5)]
    p.line(cuff, JACKET_FOLD, 2.3)
    _draw_hand(p, (w[0] + ux * 7.0, w[1] + uy * 7.0), hand_radius)


def _draw_legs(p: Pen) -> None:
    # 深靛蓝的短裤腿/长裤（Q 版只露出短短一截）
    p.rounded_rect((170, 397, 207, 451), 15, fill=PANTS, outline=PANTS_LINE, width=4.3)
    p.rounded_rect((213, 397, 250, 451), 15, fill=PANTS, outline=PANTS_LINE, width=4.3)
    # 裤脚的小阴影
    p.line([(176, 441), (182, 444)], "#242D42", 2.6)
    p.line([(238, 444), (244, 441)], "#242D42", 2.6)

    # 奶油白的小运动鞋，鞋头微微朝外
    for side in (-1, 1):
        if side < 0:
            box = (157, 439, 209, 467)
        else:
            box = (211, 439, 263, 467)
        p.rounded_rect(box, 13.5, fill=SHOE, outline=SHOE_LINE, width=4.3)
        # 鞋底的灰边
        x1, y1, x2, y2 = box
        p.line(_quad((x1 + 11, y2 - 8), ((x1 + x2) / 2, y2 - 4), (x2 - 11, y2 - 8), steps=14),
               SOLE, 2.6)
        # 鞋面的一抹浅灰蓝
        p.line([(x1 + 15, y1 + 11), (x1 + 24, y1 + 11)], "#E4E9F0", 2.4)
        p.line([(x1 + 18, y1 + 16), (x1 + 25, y1 + 16)], "#E4E9F0", 2.4)


def _draw_torso(p: Pen) -> None:
    # 宽松的白色外套：圆润的钟形
    body_pts = [
        (168, 327), (191, 322), (210, 322), (229, 322), (252, 327),
        (268, 340), (277, 360), (283, 385), (287, 408), (279, 422),
        (258, 427), (234, 428), (210, 428), (186, 428), (162, 427),
        (141, 422), (133, 408), (137, 385), (143, 360), (152, 340),
    ]
    body = _smooth_closed(body_pts, steps=10)
    p.polygon(body, fill=JACKET, outline=JACKET_LINE, width=4.6)

    # 衣服右侧和下方的暖色暗部，让白色不死板
    shading_pts = [
        (248, 331), (270, 348), (281, 384), (282, 414), (267, 425),
        (232, 427), (249, 418), (257, 396), (255, 363),
    ]
    def shade(pen: Pen):
        pen.polygon(_smooth_closed(shading_pts, steps=10), fill=(224, 206, 184, 100))
    # 把暗部限制在衣服里：直接用不透明但很浅的颜色也可以，这里用裁剪更干净。
    mask = Image.new("L", p.image.size, 0)
    ImageDraw.Draw(mask).polygon([(round(x * SS), round(y * SS)) for x, y in body], fill=255)
    layer = Image.new("RGBA", p.image.size, (0, 0, 0, 0))
    shade(Pen(layer))
    layer = layer.filter(ImageFilter.GaussianBlur(1.8 * SS))
    alpha = ImageChops.multiply(layer.split()[3], mask)
    layer.putalpha(alpha)
    p.image.alpha_composite(layer)
    # draw 对象仍指向原图，继续画线稿
    p.draw = ImageDraw.Draw(p.image)

    # 衣摆的褶皱与口袋线
    p.line(_quad((157, 397), (165, 405), (176, 405), steps=14), JACKET_FOLD, 2.6)
    p.line(_quad((243, 405), (255, 405), (264, 396), steps=14), JACKET_FOLD, 2.6)
    p.line([(143, 410), (151, 416)], JACKET_FOLD, 2.3)
    p.line([(273, 412), (266, 417)], JACKET_FOLD, 2.3)

    # 中央的拉链
    p.line([(210, 336), (210, 424)], "#A89A87", 2.6)
    # 胸前的小深色标牌（参考照片外套左胸的黑色小 logo）
    p.rounded_rect((169.5, 363.5, 193.5, 373.5), 2.4, fill="#2B2E3B")
    p.line([(174, 367.2), (181, 367.2)], "#DAD5CC", 1.25)
    p.line([(174, 370.2), (186.5, 370.2)], "#DAD5CC", 1.25)
    p.line([(181.5, 367.2), (180.6, 370.6)], "#2B2E3B", 2.2)

    # 拉链头：一点深色金属小坠子
    p.line([(210, 391), (210, 396)], "#6B625D", 2.4)
    p.rounded_rect((205.9, 395, 214.1, 405.5), 2.6, fill="#4A4447")
    p.line([(208.0, 398.0), (208.0, 402.7)], "#8A7A70", 1.15)


def _draw_hood_and_neck(c: Canvas) -> None:
    p = c.pen
    # 黑色内搭领口：从下巴下面露出一点
    p.ellipse((188, 321, 232, 349), fill=INNER_SHIRT, outline="#1B1D26", width=3.2)
    # 兜帽在肩膀两侧的两道圆润翻边
    left_fold = _smooth_closed([(180, 326), (168, 329), (153, 342), (151, 359),
                                (160, 370), (172, 363), (183, 348), (194, 337)], steps=10)
    right_fold = _smooth_closed([(240, 326), (252, 329), (267, 342), (269, 359),
                                 (260, 370), (248, 363), (237, 348), (226, 337)], steps=10)
    p.polygon(left_fold, fill=HOOD_FILL, outline=JACKET_LINE, width=4.2)
    p.polygon(right_fold, fill=HOOD_FILL, outline=JACKET_LINE, width=4.2)
    # 翻边内侧的阴影折线
    p.line(_quad((167, 347), (164, 355), (165, 362), steps=10), "#D5C5AE", 2.3)
    p.line(_quad((253, 347), (256, 355), (255, 362), steps=10), "#D5C5AE", 2.3)

    # 黑色抽绳，末端带小结
    for pts in [((193, 340), (191.5, 360), (193.5, 379)),
                ((227, 340), (228.5, 359), (226.5, 376))]:
        p.line(_quad(*pts, steps=16), DRAWSTRING, 3.0)
        p.rounded_rect((pts[2][0] - 3.2, pts[2][1] - 1, pts[2][0] + 3.2, pts[2][1] + 11.5),
                       2.4, fill="#27242C")
    c.pen = Pen(c.image)


# ---------------------------------------------------------------------------
# 完整角色
# ---------------------------------------------------------------------------
def _draw_character(pose: str, expression: str, phase: float, blush: float) -> Image.Image:
    """返回未经变换的 4x 超采样 RGBA 角色层。"""
    c = Canvas()
    p = c.pen

    # 1) 后层头发
    _draw_back_hair(p)

    # 2) 身体
    _draw_legs(p)
    if pose in ("idle", "pat", "pat_shy", "land"):
        # 自然下垂的手臂放在身体后面，肩部衔接处被衣身遮住
        _arm_down(p, -1)
        _arm_down(p, +1)
    elif pose in ("wave", "wave_shy"):
        # 挥手时只有左手自然下垂，右手稍后画在头发前面
        _arm_down(p, -1)
    _draw_torso(p)
    _draw_hood_and_neck(c)
    p = c.pen

    # 3) 脸
    _draw_face_base(c, blush)
    p = c.pen
    _draw_eyes(c, expression)
    p = c.pen
    _draw_nose(p)
    mouth = {
        "happy": "open_smile",
        "smile": "open_smile",
        "surprised": "small_o",
        "landing": "open_smile",
        "determined": "determined",
        "reserved": "smirk",
        "shy": "pout",
    }.get(expression, "soft_smile")
    if expression == "happy":
        mouth = "open_smile"
    _draw_mouth(p, mouth)
    _draw_glasses(c)
    p = c.pen

    # 4) 前额刘海与耳机
    _draw_front_hair(c)
    p = c.pen
    _draw_earbud(p)
    if pose == "air":
        _draw_sweat_drop(p)

    # 5) 举起的手臂（放在头发前面，形成挥手的层次）
    if pose == "wave":
        phi = 35.0 + 26.0 * math.sin(phase)
        _draw_raised_arm(p, +1, phi)
    elif pose == "wave_shy":
        # 幅度小、手举得不高：像是勉强打了个招呼，又怕被看出很期待
        phi = 24.0 + 9.5 * math.sin(phase)
        _draw_raised_arm(p, +1, phi, hand_radius=11.2)
    elif pose in ("air", "hop"):
        # 两只手都举起来：挥手般的欢呼 / 被拎起时手舞足蹈
        if pose == "hop":
            phi = 34.0 + 6.0 * math.sin(phase * 2.0 + 0.4)
        else:
            phi = 42.0 + 22.0 * math.sin(phase)
        _draw_raised_arm(p, +1, phi)
        _draw_raised_arm(p, -1, phi + (5.0 if pose == "air" else 0.0))
    return c.image


def _transform_character(char_hi: Image.Image, *, dx: float = 0.0, dy: float = 0.0,
                         sx: float = 1.0, sy: float = 1.0, angle: float = 0.0,
                         pivot: tuple[float, float] = (CX, 452.0)) -> Image.Image:
    """对高分辨率角色层做缩放、旋转与平移，保持边缘平滑。"""
    rotated = char_hi
    if angle:
        rotated = rotated.rotate(angle, resample=Image.Resampling.BICUBIC,
                                 center=(pivot[0] * SS, pivot[1] * SS))
    if sx != 1.0 or sy != 1.0:
        new_w = max(1, round(rotated.width * sx))
        new_h = max(1, round(rotated.height * sy))
        rotated = rotated.resize((new_w, new_h), Image.Resampling.LANCZOS)
        # 以脚底为中心缩放：水平居中，底边大体保持在原位置
        canvas = Image.new("RGBA", char_hi.size, (0, 0, 0, 0))
        left = round((char_hi.width - new_w) / 2)
        top = char_hi.height - new_h
        # 用 crop/paste 的方式，即使超出也安全裁剪。
        src_x1 = max(0, -left)
        src_y1 = max(0, -top)
        dst_x = max(0, left)
        dst_y = max(0, top)
        src_x2 = min(new_w, char_hi.width - left)
        src_y2 = min(new_h, char_hi.height - top)
        if src_x2 > src_x1 and src_y2 > src_y1:
            crop = rotated.crop((src_x1, src_y1, src_x2, src_y2))
            canvas.paste(crop, (dst_x, dst_y))
        rotated = canvas
    if dx or dy:
        moved = Image.new("RGBA", char_hi.size, (0, 0, 0, 0))
        off_x, off_y = round(dx * SS), round(dy * SS)
        moved.paste(rotated, (off_x, off_y))
        rotated = moved
    return rotated


def _make_shadow(scale: float = 1.0, opacity: float = 1.0) -> Image.Image:
    """逻辑分辨率的柔和落地阴影，anchor 在 GROUND_Y。"""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    half = 83.0 * scale
    ry = 10.5 * (0.55 + 0.45 * scale)
    alpha = int(76 * opacity)
    d.ellipse((CX - half, GROUND_Y - ry, CX + half, GROUND_Y + ry), fill=(24, 26, 42, alpha))
    layer = layer.filter(ImageFilter.GaussianBlur(6.0))
    return layer


def render_frame(*, pose: str = "idle", expression: str = "open", phase: float = 0.0,
                 blush: float | None = None, bob: float = 0.0, squash_x: float = 1.0,
                 squash_y: float = 1.0, angle: float = 0.0, shadow_scale: float = 1.0,
                 shadow_opacity: float = 1.0, with_shadow: bool = True) -> Image.Image:
    """渲染一个完整帧（透明背景 RGBA，420×500）。"""
    if blush is None:
        blush = {"happy": 1.0, "smile": 0.62, "landing": 0.45, "reserved": 0.62, "shy": 1.12}.get(expression, 0.28)
    hi = _draw_character(pose, expression, phase, blush)
    hi = _transform_character(hi, dy=bob, sx=squash_x, sy=squash_y, angle=angle)
    char_img = hi.resize((W, H), Image.Resampling.LANCZOS)

    result = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if with_shadow:
        shadow = _make_shadow(shadow_scale, shadow_opacity)
        result = Image.alpha_composite(result, shadow)
    result = Image.alpha_composite(result, char_img)
    return result


# ---------------------------------------------------------------------------
# 可爱的小粒子：摸头时飘起的小爱心
# ---------------------------------------------------------------------------
def draw_heart(size: float, fill: str, outline: str | None = None) -> Image.Image:
    """返回一个以逻辑像素为单位的小爱心 RGBA。"""
    s = max(4, int(round(size * SS)))
    tmp = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(tmp)
    # 心形由两个圆与一个倒三角组成
    r = s * 0.265
    cx = s / 2
    upper_y = s * 0.335
    d.ellipse((cx - 2 * r * 0.92, upper_y - r, cx + 0.04 * r, upper_y + r), fill=fill)
    d.ellipse((cx - 0.04 * r, upper_y - r, cx + 2 * r * 0.92, upper_y + r), fill=fill)
    d.polygon([(s * 0.105, upper_y + r * 0.45), (s * 0.895, upper_y + r * 0.45), (cx, s * 0.93)], fill=fill)
    if outline:
        # 淡淡描边：先缩小到高分辨率以外不必要，直接细线勾一下两侧
        pass
    return tmp.resize((max(1, int(round(s / SS))), max(1, int(round(s / SS)))), Image.Resampling.LANCZOS)


def render_particle_frame(progress: float, *, shy: bool = False) -> Image.Image:
    """摸头粒子：progress 0..1，小爱心从头顶缓缓升起并淡出。

    shy=True 时只泄露一两颗很小的爱心——嘴上装作没事，心跳已经出卖了他。
    """
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if not (0 <= progress <= 1):
        return layer
    # (出生延迟, 起始x偏移, 终点x偏移, 起始y, 上升高度, 大小, 颜色)
    if shy:
        # 第一次被摸头：只有一颗小心思悄悄飘出来，另一颗更小的是没藏住的余温。
        specs = [
            (0.08, 0.42, 0.34, 154, 42, 13, "#FF8EA9"),
            (0.50, -0.44, -0.50, 164, 24, 8.5, "#FFB1C3"),
        ]
    else:
        specs = [
            (0.00, 0.52, 0.38, 152, 62, 20, "#FF7F9D"),
            (0.16, -0.50, -0.37, 168, 55, 15, "#FF9DB5"),
            (0.30, 0.20, 0.30, 142, 58, 13, "#FFB3C5"),
            (0.46, -0.22, -0.16, 158, 46, 16, "#FF7F9D"),
            (0.58, 0.45, 0.58, 160, 48, 12, "#FF9DB5"),
            (0.70, -0.42, -0.55, 156, 40, 11, "#FFB3C5"),
        ]
    for delay, x0, x1, y0, rise, size, color in specs:
        local = (progress - delay) / (1 - delay * 0.55)
        if not (0 <= local <= 1):
            continue
        # ease-out 上升，先快后慢
        ease = 1 - (1 - local) ** 2.2
        x = CX + x0 * (1 - ease) * 150 + x1 * ease * 150
        y = y0 - rise * ease
        # 淡入 + 淡出
        fade_in = min(1.0, local / 0.14)
        fade_out = min(1.0, (1 - local) / 0.32)
        alpha = max(0.0, min(1.0, fade_in * fade_out))
        if alpha <= 0.01:
            continue
        size_now = size * (0.72 + 0.28 * min(1.0, local / 0.2))
        heart = draw_heart(size_now, color)
        r, g, b, a = heart.split()
        a = a.point(lambda v, k=alpha: int(v * k))
        heart.putalpha(a)
        # 旋转一点点，更灵动
        tilt = (local - 0.5) * 26 * (1 if x1 > x0 else -1)
        heart = heart.rotate(tilt, resample=Image.Resampling.BICUBIC, expand=True)
        px, py = int(round(x - heart.width / 2)), int(round(y - heart.height / 2))
        if px >= 0 and py >= 0 and px + heart.width <= W and py + heart.height <= H:
            layer.alpha_composite(heart, dest=(px, py))
        else:
            # 贴边时手动裁剪，保证不会越界
            sx, sy = max(0, -px), max(0, -py)
            if sx < heart.width and sy < heart.height:
                cropped = heart.crop((sx, sy, min(heart.width, W - max(0, px)), min(heart.height, H - max(0, py))))
                layer.alpha_composite(cropped, dest=(max(0, px), max(0, py)))
    return layer
