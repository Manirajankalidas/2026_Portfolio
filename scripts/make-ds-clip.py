"""Render the Data Science home clip (public/cv/data-science.mp4 + .webp).

A seamless loop through the stages of a data science project, one image per stage, with a slow
push-in, short crossfades and a small numbered label. Same format as the Computer Vision home clip
(1280x720 so it stays sharp on high-density screens, muted). Each argument is "Label=path". Needs Pillow, ffmpeg and Roboto in ~/.fonts.
  python3 scripts/make-ds-clip.py /tmp/ds-frames "Data collection=mri.jpg" "Data processing=..." ...
  ffmpeg -framerate 30 -i /tmp/ds-frames/f%04d.png -c:v libx264 -preset veryslow -crf 24 -tune film \\
    -pix_fmt yuv420p -movflags +faststart -an public/cv/data-science.mp4
  ffmpeg -i /tmp/ds-frames/f0000.png -c:v libwebp -quality 82 public/cv/data-science.webp
"""

import os
import sys

from PIL import Image, ImageDraw, ImageFont

OUT, *ARGS = sys.argv[1:]
LABELS = [a.split("=", 1)[0] for a in ARGS]
SRCS = [a.split("=", 1)[1] for a in ARGS]
os.makedirs(OUT, exist_ok=True)

W, H, FPS = 1280, 720, 30
K = W / 960  # label sizes below are designed at 960 wide
LOOP = 1.0 * len(SRCS)  # one second per stage, long enough to read the label
STEP = LOOP / len(SRCS)  # each image leads for this long
FADE = 0.25  # crossfade into the next image
ZOOM = 0.08  # push-in over the time an image is on screen


def cover(path):
    """Centre-crop to 16:9 at 2x the output size, so zooming stays sharp."""
    im = Image.open(path).convert("RGB")
    tw, th = W * 2, H * 2
    s = max(tw / im.width, th / im.height)
    im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    x, y = (im.width - tw) // 2, (im.height - th) // 2
    return im.crop((x, y, x + tw, y + th))


F_NUM = ImageFont.truetype(os.path.expanduser("~/.fonts/Roboto-Medium.ttf"), round(34 * K))
F_LAB = ImageFont.truetype(os.path.expanduser("~/.fonts/Roboto-Medium.ttf"), round(36 * K))


def label(im, i):
    """White pill, bottom left: '01  Data collection' (drawn at 2x, so it scales down crisply)."""
    d = ImageDraw.Draw(im)
    num = f"{i + 1:02d}"
    g, pad, h = 18 * K, 32 * K, 76 * K
    w = d.textlength(num, font=F_NUM) + g + d.textlength(LABELS[i], font=F_LAB) + 2 * pad
    x, y = 48 * K, im.height - 48 * K - h
    d.rounded_rectangle((x, y, x + w, y + h), h / 2, fill=(255, 255, 255), outline=(210, 210, 215), width=round(3 * K))
    d.text((x + pad, y + 19 * K), num, font=F_NUM, fill=(0, 113, 227))
    d.text((x + pad + d.textlength(num, font=F_NUM) + g, y + 17 * K), LABELS[i], font=F_LAB, fill=(29, 29, 31))
    return im


slides = [cover(p) for p in SRCS]
ease = lambda t: t * t * (3 - 2 * t)


def view(i, t):
    """Slide i at local time t (0 = when it starts fading in)."""
    z = 1 + ZOOM * min(max(t / (STEP + FADE), 0), 1)
    im = slides[i]
    cw, ch = im.width / z, im.height / z
    x, y = (im.width - cw) / 2, (im.height - ch) / 2
    return label(im.resize((W * 2, H * 2), Image.LANCZOS, box=(x, y, x + cw, y + ch)), i).resize((W, H), Image.LANCZOS)


n = round(LOOP * FPS)
for k in range(n):
    t = k / FPS
    i = int(t // STEP) % len(slides)
    u = t - i * STEP  # time since this slide became the lead
    frame = view(i, u + FADE)
    if u > STEP - FADE:  # fade into the next one (wraps to the first for a seamless loop)
        j = (i + 1) % len(slides)
        a = ease((u - (STEP - FADE)) / FADE)
        frame = Image.blend(frame, view(j, u - (STEP - FADE)), a)
    frame.save(os.path.join(OUT, f"f{k:04d}.png"))
print("frames:", n)
