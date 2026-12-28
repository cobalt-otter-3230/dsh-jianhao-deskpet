"""运行时合成：透明气泡、粒子叠加，以及 Win32 分层窗口所需的预乘 BGRA 数据。"""

from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .art import W, H, CX

BUBBLE_SS = 3
BUBBLE_FILL = "#FFFCF5"
BUBBLE_LINE = "#5B403B"
BUBBLE_TEXT = "#493134"
BUBBLE_SHADOW = (81, 45, 52)

FONT_CANDIDATES = (
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\Dengb.ttf",
)


@lru_cache(maxsize=16)
def _font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    # Pillow 自带的默认字体作为最后兜底（仅影响非 Windows 环境）
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - 旧版 Pillow
        return ImageFont.load_default()


def render_bubble(text: str, *, top: float = 14.0, font_size: float = 23.0) -> Image.Image:
    """把一个圆润的暖白色对话气泡画在透明画布的顶部。"""
    s = BUBBLE_SS
    hi_size = (W * s, H * s)
    layer = Image.new("RGBA", hi_size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    font = _font(int(round(font_size * s)))
    bbox = font.getbbox(text)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]

    pad_x, pad_y = 20.0, 11.0
    bubble_w = text_w / s + 2 * pad_x
    bubble_h = text_h / s + 2 * pad_y
    x1 = CX - bubble_w / 2
    x2 = CX + bubble_w / 2
    y1 = top
    y2 = top + bubble_h
    radius = bubble_h / 2
    outline_w = 3.0

    def b(box):
        return tuple(int(round(v * s)) for v in box)

    # 外层描边：圆角矩形 + 尾巴
    draw.rounded_rectangle(b((x1 - outline_w, y1 - outline_w, x2 + outline_w, y2 + outline_w)),
                           radius=(radius + outline_w) * s, fill=BUBBLE_LINE)
    tail_base_y = y2 - 5.0
    tip = (CX - 6.0, y2 + 15.5)
    outer_tail = [(CX - 17.0 - outline_w, tail_base_y), (CX + 11.0 + outline_w, tail_base_y),
                  (tip[0], tip[1] + outline_w)]
    draw.polygon([(round(x * s), round(y * s)) for x, y in outer_tail], fill=BUBBLE_LINE)
    draw.ellipse(b((tip[0] - outline_w, tip[1] - outline_w, tip[0] + outline_w, tip[1] + outline_w)),
                 fill=BUBBLE_LINE)

    # 内层填充
    draw.rounded_rectangle(b((x1, y1, x2, y2)), radius=radius * s, fill=BUBBLE_FILL)
    inner_tail = [(CX - 15.0, y2 - 9.0), (CX + 9.0, y2 - 9.0), (tip[0], tip[1] - 1.3)]
    draw.polygon([(round(x * s), round(y * s)) for x, y in inner_tail], fill=BUBBLE_FILL)
    # 覆盖圆角矩形底边在尾巴根部的描边，让尾巴与气泡连成一体
    draw.rectangle(b((CX - 16.0, y2 - 2.0, CX + 10.0, y2 + 2.0)), fill=BUBBLE_FILL)

    # 文字
    tx = CX * s - text_w / 2 - bbox[0]
    ty = (y1 + pad_y) * s - bbox[1]
    draw.text((round(tx), round(ty)), text, font=font, fill=BUBBLE_TEXT)

    # 一团柔和的投影，让浅色气泡在亮色桌面上也有层次
    alpha = layer.split()[3]
    shadow_alpha = alpha.point(lambda value: int(value * 0.20))
    shadow = Image.new("RGBA", hi_size, (*BUBBLE_SHADOW, 0))
    shadow.putalpha(shadow_alpha)
    shadow = shadow.filter(ImageFilter.GaussianBlur(2.6 * s))
    offset_y = int(3.8 * s)
    shifted = Image.new("RGBA", hi_size, (0, 0, 0, 0))
    shifted.paste(shadow, (0, offset_y))

    result = Image.alpha_composite(shifted, layer)
    return result.resize((W, H), Image.Resampling.LANCZOS)


def with_opacity(image: Image.Image, opacity: float) -> Image.Image:
    """返回整体透明度缩放后的拷贝。opacity 为 0..1。"""
    if opacity >= 0.999:
        return image
    if opacity <= 0.001:
        return Image.new("RGBA", image.size, (0, 0, 0, 0))
    factor = max(0, min(255, int(round(opacity * 255))))
    r, g, b, a = image.split()
    a = a.point(lambda value: value * factor // 255)
    return Image.merge("RGBA", (r, g, b, a))


def premultiplied_bgra(image: Image.Image) -> bytes:
    """把直通 alpha 的 RGBA 转成 UpdateLayeredWindow 需要的预乘 BGRA。"""
    # Pillow 的 RGBa 模式是预乘 alpha 的 RGBA；Win32 DIB 的通道顺序则是 BGRA。
    premultiplied = image.convert("RGBa")
    r, g, b, a = premultiplied.split()
    return Image.merge("RGBa", (b, g, r, a)).tobytes()


def premultiplied_bgra_fast(image: Image.Image) -> bytes:
    """与 premultiplied_bgra 等价，保留为独立函数方便测试与替换实现。"""
    return premultiplied_bgra(image)
