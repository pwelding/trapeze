"""Draw the PDF Studio add-in icons (original artwork): a teal tile with a folded white page."""
import sys
from pathlib import Path
from PIL import Image, ImageDraw

out = Path(sys.argv[1])
for size in (16, 32, 64, 80, 128):
    s = 8  # supersample
    W = size * s
    im = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, W - 1, W - 1], radius=W // 5, fill=(11, 92, 88, 255))
    l, t, r, b = W * 0.27, W * 0.17, W * 0.73, W * 0.83
    fold = W * 0.16
    d.polygon([(l, t), (r - fold, t), (r, t + fold), (r, b), (l, b)], fill=(255, 255, 255, 255))
    d.polygon([(r - fold, t), (r - fold, t + fold), (r, t + fold)], fill=(160, 205, 200, 255))
    for i, y in enumerate((0.48, 0.58, 0.68)):
        w = 0.36 if i < 2 else 0.24
        d.rounded_rectangle([W * 0.34, W * y, W * (0.34 + w), W * y + W * 0.045], radius=W * 0.02, fill=(11, 92, 88, 255))
    im.resize((size, size), Image.LANCZOS).save(out / f"icon-{size}.png", optimize=True)
