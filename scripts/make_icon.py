"""Генерация assets/tableviewer.ico и assets/tableviewer.png из векторной идеи.

Рисует ту же композицию, что и assets/tableviewer.svg, средствами Pillow.
Запуск: python scripts/make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"


def draw_small(size: int) -> Image.Image:
    """Упрощённый вариант для мелких размеров (панель задач, быстрый
    запуск): детальный рисунок на 16px превращается в светлую кашу,
    поэтому оставляем залитый синий квадрат и жирную белую «T»."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = max(1, size * 0.04)
    d.rounded_rectangle([m, m, size - m, size - m], radius=max(2, size * 0.18),
                        fill=(9, 71, 113, 255))
    # Буква T: горизонтальная перекладина и вертикальный штрих.
    bar_h = max(2, round(size * 0.20))
    stem_w = max(2, round(size * 0.22))
    top = size * 0.26
    left = size * 0.22
    right = size * 0.78
    bottom = size * 0.78
    d.rounded_rectangle([left, top, right, top + bar_h], radius=max(1, size * 0.05),
                        fill=(255, 255, 255, 255))
    cx = size / 2
    d.rounded_rectangle([cx - stem_w / 2, top + bar_h, cx + stem_w / 2, bottom],
                        radius=max(1, size * 0.05), fill=(255, 255, 255, 255))
    return img


def draw(size: int) -> Image.Image:
    if size <= 32:
        return draw_small(size)
    s = size / 256.0
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([24 * s, 24 * s, 232 * s, 232 * s], radius=36 * s, fill=(9, 71, 113, 255))
    d.rounded_rectangle([56 * s, 56 * s, 200 * s, 200 * s], radius=10 * s, fill=(255, 255, 255, 255))
    d.rounded_rectangle([72 * s, 76 * s, 184 * s, 90 * s], radius=4 * s, fill=(9, 71, 113, 255))
    d.rounded_rectangle([72 * s, 106 * s, 184 * s, 116 * s], radius=3 * s, fill=(141, 185, 217, 255))
    d.rounded_rectangle([72 * s, 124 * s, 156 * s, 134 * s], radius=3 * s, fill=(185, 212, 232, 255))
    for x in (72, 132):
        d.rounded_rectangle(
            [x * s, 150 * s, (x + 52) * s, 184 * s], radius=4 * s, fill=(219, 234, 254, 255)
        )
    w = max(2, int(5 * s))
    d.line([(72 * s, 167 * s), (184 * s, 167 * s)], fill=(9, 71, 113, 255), width=w)
    d.line([(100 * s, 150 * s), (100 * s, 184 * s)], fill=(9, 71, 113, 255), width=w)
    d.line([(156 * s, 150 * s), (156 * s, 184 * s)], fill=(9, 71, 113, 255), width=w)
    return img


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    big = draw(256)
    big.save(ASSETS / "tableviewer.png")
    sizes = [(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)]
    # bitmap_format="bmp": классические DIB-записи вместо PNG во всех размерах.
    # rcedit (PyInstaller на Windows) не всегда принимает PNG-записи для
    # маленьких размеров иконки — BMP понимает любой инструмент.
    big.save(
        ASSETS / "tableviewer.ico",
        format="ICO",
        sizes=sizes,
        bitmap_format="bmp",
        append_images=[draw(w) for w, _h in sizes if w != 256],
    )
    print(f"Wrote {ASSETS / 'tableviewer.ico'} and {ASSETS / 'tableviewer.png'}")


if __name__ == "__main__":
    main()
