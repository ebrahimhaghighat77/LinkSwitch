from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "assets" / "icon.ico"
S = 1024


def draw():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((40, 40, S - 40, S - 40), radius=230, fill=(47, 107, 255, 255))
    w, gap, base = 120, 70, S - 250
    heights = [170, 330, 490, 650]
    x = (S - (4 * w + 3 * gap)) // 2
    for h in heights:
        d.rounded_rectangle((x, base - h, x + w, base), radius=w // 2, fill=(255, 255, 255, 255))
        x += w + gap
    return img


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    draw().save(OUT, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(OUT)
