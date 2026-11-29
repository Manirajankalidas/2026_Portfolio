"""Render the "Optical Character Recognition (OCR)" loop (public/cv/ocr.mp4 + .webp).

Number plate recognition at a factory gate, in the site's light style. Nothing in the overlay is
typed in by hand: the vehicle box comes from YOLOv8 and the plate box and text from RapidOCR (an
ONNX build of PaddleOCR), both run on the composed scene below.

Scene: a CC0 photo of a BharatBenz 3128 C truck by Spielvogel
  https://commons.wikimedia.org/wiki/File:BHARATBENZ_Heavy_Duty_Truck_3128_C_front_Spielvogel.JPG
with a made-up Indian plate (PLATE below) drawn onto its bumper, so no real registration is shown.

Needs rapidocr-onnxruntime, opencv-python, numpy, Pillow, ultralytics (+ yolov8m.pt), ffmpeg, Roboto.
  python3 scripts/make-ocr-clip.py compose truck.jpg /tmp/anpr          # writes scene.png
  yolo predict model=yolov8m.pt source=/tmp/anpr/scene.png save_txt save_conf project=/tmp/anpr name=det
  python3 scripts/make-ocr-clip.py render /tmp/anpr /tmp/anpr/frames      # reads det, runs OCR
  ffmpeg -framerate 30 -i /tmp/anpr/frames/f%04d.png -vf scale=960:540:flags=lanczos \\
    -c:v libx264 -preset slow -crf 22 -pix_fmt yuv420p -movflags +faststart -an public/cv/ocr.mp4
  ffmpeg -i /tmp/anpr/frames/f0210.png -vf scale=960:540 -c:v libwebp -quality 82 public/cv/ocr.webp
"""

import glob
import os
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

PLATE = "TN 38 BK 4521"  # made up for the demo
# Plate face on the bumper of the source photo (TL, TR, BR, BL), in source pixels.
QUAD = [(1158, 1066), (1434, 1063), (1437, 1130), (1159, 1133)]

FONT_DIR = os.path.expanduser("~/.fonts")
NARROW = "/usr/share/fonts/truetype/liberation/LiberationSansNarrow-Bold.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
f = lambda name, size: ImageFont.truetype(os.path.join(FONT_DIR, name), size)


def compose(src, work):
    os.makedirs(work, exist_ok=True)
    pw, ph = 1100, 260
    plate = Image.new("RGB", (pw, ph), (246, 246, 242))
    d = ImageDraw.Draw(plate)
    d.rounded_rectangle((4, 4, pw - 5, ph - 5), 22, outline=(20, 20, 20), width=8)
    d.ellipse((34, 40, 84, 90), outline=(70, 120, 200), width=6)  # hologram
    ind = ImageFont.truetype(NARROW, 44)
    for i, ch in enumerate("IND"):
        d.text((44, 108 + i * 44), ch, font=ind, fill=(0, 70, 170))
    size = 190
    while ImageFont.truetype(NARROW, size).getlength(PLATE) > pw - 190:
        size -= 4
    big = ImageFont.truetype(NARROW, size)
    l, t, r, b = big.getbbox(PLATE)
    d.text((118 + (pw - 140 - (r - l)) / 2 - l, (ph - (b - t)) / 2 - t), PLATE, font=big, fill=(18, 18, 18))

    scene = cv2.imread(src)
    m = cv2.getPerspectiveTransform(
        np.float32([(0, 0), (pw, 0), (pw, ph), (0, ph)]), np.float32(QUAD)
    )
    size = (scene.shape[1], scene.shape[0])
    warped = cv2.warpPerspective(cv2.cvtColor(np.asarray(plate), cv2.COLOR_RGB2BGR), m, size,
                                 flags=cv2.INTER_AREA)
    mask = cv2.warpPerspective(np.full((ph, pw), 255, np.uint8), m, size, flags=cv2.INTER_AREA)
    # Match the photo: a little softness, the showroom's cool light, a shadow under the bumper lip.
    warped = cv2.GaussianBlur(warped, (3, 3), 0.8).astype(np.float32)
    warped *= np.array([0.95, 0.91, 0.88], np.float32)  # BGR
    ys = np.arange(size[1], dtype=np.float32)[:, None]
    warped *= np.clip(0.82 + (ys - QUAD[0][1]) / 40, 0.82, 1.0)[..., None]
    a = cv2.GaussianBlur(mask, (3, 3), 0.7).astype(np.float32)[..., None] / 255
    out = scene.astype(np.float32) * (1 - a) + warped * a
    out += np.random.default_rng(1).normal(0, 2.2, out.shape)
    cv2.imwrite(os.path.join(work, "scene.png"), out.clip(0, 255).astype(np.uint8))
    print("scene.png written")


def detections(work, img_w, img_h):
    """Largest truck/bus/car box from the YOLO txt output (class cx cy w h conf, normalised)."""
    names = {7: "Truck", 5: "Bus", 2: "Car"}
    best = None
    for p in glob.glob(os.path.join(work, "det*", "labels", "scene.txt")):
        for line in open(p):
            c, cx, cy, w, h, conf = map(float, line.split())
            if int(c) in names and (best is None or w * h > best[3] * best[4]):
                best = (int(c), cx, cy, w, h, conf)
    if best is None:
        sys.exit("no vehicle detection found: run the yolo step first")
    c, cx, cy, w, h, conf = best
    box = ((cx - w / 2) * img_w, (cy - h / 2) * img_h, (cx + w / 2) * img_w, (cy + h / 2) * img_h)
    return names[c], box, conf


def render(work, out):
    from rapidocr_onnxruntime import RapidOCR

    os.makedirs(out, exist_ok=True)
    scene = Image.open(os.path.join(work, "scene.png")).convert("RGB")
    vname, vbox, vconf = detections(work, scene.width, scene.height)

    # OCR on the whole frame; keep the text line that sits on the plate.
    result, _ = RapidOCR()(np.asarray(scene)[:, :, ::-1])
    cx = sum(p[0] for p in QUAD) / 4
    cy = sum(p[1] for p in QUAD) / 4
    hits = [r for r in result or [] if min(p[0] for p in r[0]) < cx < max(p[0] for p in r[0])
            and min(p[1] for p in r[0]) < cy < max(p[1] for p in r[0])]
    if not hits:
        sys.exit(f"OCR found no text on the plate: {result}")
    quad, text, score = hits[0]
    px0 = min(p[0] for p in quad) - 10
    py0 = min(p[1] for p in quad) - 8
    px1 = max(p[0] for p in quad) + 10
    py1 = max(p[1] for p in quad) + 8
    print(f"vehicle: {vname} {vconf:.2f} {tuple(round(v) for v in vbox)}")
    print(f"plate OCR: {text!r} {score:.2f} box {(round(px0), round(py0), round(px1), round(py1))}")

    FPS, W, H, TOTAL = 30, 1920, 1080, 270
    BG, CARD, INK, MUTED, LINE = (245, 245, 247), (255, 255, 255), (29, 29, 31), (110, 110, 115), (229, 229, 234)
    BLUE, GREEN, RED = (0, 113, 227), (22, 150, 80), (230, 60, 50)
    F_CHIP, F_TAG, F_EYE = f("Roboto-Medium.ttf", 30), f("Roboto-Medium.ttf", 28), f("Roboto-Medium.ttf", 24)
    F_ROW, F_ROWB = f("Roboto-Regular.ttf", 32), f("Roboto-Medium.ttf", 32)
    F_OCR = ImageFont.truetype(MONO, 54)

    # Camera card on the left, result panel on the right.
    CX0, CY0, CX1, CY1 = 60, 150, 1230, 1020
    RX0, RY0, RX1, RY1 = 1270, 150, 1860, 1020
    cw, ch = CX1 - CX0, CY1 - CY0
    # Source crop for the camera view, easing in towards the plate over the clip.
    start = (0, 120, scene.width, 120 + scene.width * ch / cw)
    end_w = scene.width * 0.8
    end = (cx - end_w * 0.55, cy - end_w * ch / cw * 0.68, 0, 0)
    end = (end[0], end[1], end[0] + end_w, end[1] + end_w * ch / cw)
    # Keep the zoomed window inside the photo.
    dx = max(0, -end[0]) - max(0, end[2] - scene.width)
    dy = max(0, -end[1]) - max(0, end[3] - scene.height)
    end = (end[0] + dx, end[1] + dy, end[2] + dx, end[3] + dy)

    card_mask = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(card_mask).rounded_rectangle((0, 0, cw - 1, ch - 1), 34, fill=255)
    plate_crop = scene.crop((round(px0), round(py0), round(px1), round(py1)))
    pc_w = RX1 - RX0 - 96
    plate_big = plate_crop.resize((pc_w, round(pc_w * plate_crop.height / plate_crop.width)), Image.LANCZOS)

    ease = lambda t: 0.0 if t <= 0 else 1.0 if t >= 1 else t * t * (3 - 2 * t)
    seg = lambda s, a, b: ease((s - a) / (b - a))
    steps = ["Detect vehicle", "Locate plate", "Read text", "Log entry"]
    starts = [0.0, 2.2, 3.2, 5.6]

    def frame(n):
        s = n / FPS
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)

        # Step chips.
        active = max(i for i, t in enumerate(starts) if s >= t)
        widths = [d.textlength(t, font=F_CHIP) + 64 for t in steps]
        x = (W - sum(widths) - 16 * 3) / 2
        for i, t in enumerate(steps):
            on = i == active
            d.rounded_rectangle((x, 40, x + widths[i], 100), 30, fill=BLUE if on else CARD,
                                outline=None if on else LINE, width=2)
            d.text((x + 32, 52), t, font=F_CHIP, fill=(255, 255, 255) if on else MUTED)
            x += widths[i] + 16

        # Camera view.
        k = seg(s, 0.4, 8.0)
        crop = tuple(a + (b - a) * k for a, b in zip(start, end))
        sx = cw / (crop[2] - crop[0])
        view = scene.resize((cw, ch), Image.BICUBIC, box=crop)
        img.paste(view, (CX0, CY0), card_mask)
        to_view = lambda x, y: (CX0 + (x - crop[0]) * sx, CY0 + (y - crop[1]) * sx)

        def tag(x, y, label, color, inside=False):
            tw = d.textlength(label, font=F_TAG)
            y = y + 50 if inside else y
            d.rounded_rectangle((x, y - 46, x + tw + 28, y - 4), 10, fill=color)
            d.text((x + 14, y - 42), label, font=F_TAG, fill=(255, 255, 255))

        # Scan line while the detector runs.
        if s < 1.4:
            ly = CY0 + ch * (s / 1.4)
            d.rectangle((CX0, ly - 2, CX1, ly + 2), fill=BLUE)
        a = seg(s, 1.2, 1.7)
        if a > 0:
            x0, y0 = to_view(*vbox[:2])
            x1, y1 = to_view(*vbox[2:])
            x0, y0, x1, y1 = max(x0, CX0 + 14), max(y0, CY0 + 92), min(x1, CX1 - 14), min(y1, CY1 - 14)
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(ov).rounded_rectangle((x0, y0, x1, y1), 10, outline=BLUE + (round(255 * a),), width=5)
            img.paste(ov, (0, 0), ov)
            if a == 1:
                tag(x0 + 6, y0 + 6, f"{vname}  {vconf:.2f}", BLUE, inside=True)
        b = seg(s, 2.3, 2.8)
        if b > 0:
            x0, y0 = to_view(px0, py0)
            x1, y1 = to_view(px1, py1)
            grow = (1 - b) * 40
            d.rounded_rectangle((x0 - grow, y0 - grow, x1 + grow, y1 + grow), 8, outline=GREEN, width=5)
            if b == 1:
                tag(x0, y0, "Number plate", GREEN)

        # Camera labels.
        d.rounded_rectangle((CX0 + 24, CY0 + 24, CX0 + 300, CY0 + 76), 26, fill=(255, 255, 255))
        if (n // 15) % 2 == 0:
            d.ellipse((CX0 + 44, CY0 + 41, CX0 + 62, CY0 + 59), fill=RED)
        d.text((CX0 + 76, CY0 + 34), "GATE CAM 02", font=F_TAG, fill=INK)
        clock = f"09:42:{18 + int(s):02d}"
        tw = d.textlength(clock, font=F_TAG)
        d.rounded_rectangle((CX1 - tw - 72, CY0 + 24, CX1 - 24, CY0 + 76), 26, fill=(255, 255, 255))
        d.text((CX1 - tw - 48, CY0 + 34), clock, font=F_TAG, fill=INK)

        # Result panel.
        d.rounded_rectangle((RX0, RY0, RX1, RY1), 34, fill=CARD, outline=LINE, width=2)
        d.text((RX0 + 48, RY0 + 44), "NUMBER PLATE RECOGNITION", font=F_EYE, fill=BLUE)
        c = seg(s, 3.0, 3.5)
        py = RY0 + 110
        d.rounded_rectangle((RX0 + 48, py, RX1 - 48, py + plate_big.height), 12, fill=BG)
        if c > 0:
            pb = plate_big.copy()
            img.paste(Image.blend(Image.new("RGB", pb.size, BG), pb, c), (RX0 + 48, py))
        ty = py + plate_big.height + 56
        d.text((RX0 + 48, ty), "OCR RESULT", font=F_EYE, fill=MUTED)
        typed = text[: int(len(text) * seg(s, 3.6, 5.0) + 0.0001)] if s >= 3.6 else ""
        d.text((RX0 + 48, ty + 44), typed, font=F_OCR, fill=INK)
        if s >= 3.6 and len(typed) < len(text) and (n // 8) % 2 == 0:
            cx_ = RX0 + 48 + d.textlength(typed, font=F_OCR) + 6
            d.rectangle((cx_, ty + 54, cx_ + 6, ty + 116), fill=BLUE)
        rows = [("Confidence", f"{score:.2f}"), ("Vehicle", vname), ("Gate", "Entry"), ("Time", "09:42:23")]
        ry = ty + 160
        for i, (lab, val) in enumerate(rows):
            e = seg(s, 5.6 + i * 0.25, 6.0 + i * 0.25)
            col = tuple(round(CARD[j] + (C - CARD[j]) * e) for j, C in enumerate(MUTED))
            colv = tuple(round(CARD[j] + (C - CARD[j]) * e) for j, C in enumerate(INK))
            if e > 0:
                d.line((RX0 + 48, ry + i * 64 - 14, RX1 - 48, ry + i * 64 - 14), fill=LINE, width=2)
            d.text((RX0 + 48, ry + i * 64), lab, font=F_ROW, fill=col)
            tw = d.textlength(val, font=F_ROWB)
            d.text((RX1 - 48 - tw, ry + i * 64), val, font=F_ROWB, fill=colv)
        g = seg(s, 6.8, 7.2)
        if g > 0:
            yb = RY1 - 110
            fill = tuple(round(CARD[j] + (C - CARD[j]) * g) for j, C in enumerate(GREEN))
            d.rounded_rectangle((RX0 + 48, yb, RX1 - 48, yb + 62), 31, fill=fill)
            label = "Entry logged"
            tw = d.textlength(label, font=F_ROWB) + 44
            x = RX0 + (RX1 - RX0 - tw) / 2
            d.line((x, yb + 32, x + 10, yb + 42, x + 28, yb + 20), fill=(255, 255, 255), width=5)
            d.text((x + 44, yb + 13), label, font=F_ROWB, fill=(255, 255, 255))
        return img

    first = frame(0)
    for n in range(TOTAL):
        im = frame(n)
        s = n / FPS
        if s > 8.4:  # fade back to the first frame so the loop is seamless
            im = Image.blend(im, first, ease((s - 8.4) / 0.6))
        im.save(os.path.join(out, f"f{n:04d}.png"))
    print("frames:", TOTAL)


if __name__ == "__main__":
    {"compose": compose, "render": render}[sys.argv[1]](*sys.argv[2:4])
