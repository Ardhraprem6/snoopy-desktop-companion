"""
generate_sprites.py

Generates crisp, high-detail, transparent-background Snoopy sprite animations
(175x175 RGBA PNGs), tray/taskbar icons (icon.png, icon.ico), and a subtle
notification chime (chime.wav) in assets/.
Also provides utilities to remove solid backgrounds (color-key + edge flood-fill)
and slice external sprite sheets if supplied.
"""

from __future__ import annotations

import argparse
from array import array
import math
import struct
import wave
from collections import deque
from pathlib import Path
from typing import Iterable, Sequence

from PIL import Image, ImageDraw

ASSET_DIR = Path(__file__).resolve().parent / "assets"
TARGET_SIZE = 175
CANVAS_SIZE = 440  # Logical supersampled drawing canvas

# Classic Peanuts palette
OUTLINE = (22, 22, 24, 255)
WHITE = (255, 255, 255, 255)
SHADOW_WHITE = (236, 238, 244, 255)
BLACK = (22, 22, 26, 255)
NOSE_HIGHLIGHT = (95, 95, 105, 255)
RED = (218, 38, 34, 255)
RED_DARK = (165, 24, 22, 255)
RED_LIGHT = (242, 76, 68, 255)
WOOD_DARK = (120, 22, 20, 255)
WATER_BLUE = (92, 198, 245, 230)
WATER_LIGHT = (205, 242, 255, 245)
GLASS_RIM = (150, 220, 248, 255)
KIBBLE = (176, 114, 58, 255)
KIBBLE_DARK = (132, 80, 36, 255)
SWEAT_BLUE = (102, 194, 255, 240)
NOTE_DARK = (38, 38, 45, 255)
GOLD = (255, 208, 64, 255)
STEM_GREEN = (62, 162, 72, 255)
LEAF_GREEN = (92, 196, 98, 255)
PINK_PETAL = (255, 134, 178, 255)
PINK_DARK = (228, 86, 140, 255)
BALL_YELLOW = (250, 214, 52, 255)
BALL_RED = (228, 52, 48, 255)

STROKE = 6  # ~2.4px after 440 -> 175 downsampling


def remove_solid_background(
    img: Image.Image,
    tolerance: int = 28,
    bg_color: tuple[int, int, int] | None = None,
) -> Image.Image:
    """
    Removes a solid background from an external sprite sheet or image using
    corner-sampled color-key flood-fill from image borders so interior white
    (like Snoopy's fur!) is preserved.
    """
    rgba = img.convert("RGBA")
    pixels = rgba.load()
    w, h = rgba.size

    if bg_color is None:
        corners = [
            pixels[0, 0][:3],
            pixels[w - 1, 0][:3],
            pixels[0, h - 1][:3],
            pixels[w - 1, h - 1][:3],
        ]
        bg_color = max(set(corners), key=corners.count)

    def matches(rgb: tuple[int, int, int]) -> bool:
        return (
            abs(rgb[0] - bg_color[0]) <= tolerance
            and abs(rgb[1] - bg_color[1]) <= tolerance
            and abs(rgb[2] - bg_color[2]) <= tolerance
        )

    visited = bytearray(w * h)
    queue: deque[tuple[int, int]] = deque()

    for x in range(w):
        queue.append((x, 0))
        queue.append((x, h - 1))
    for y in range(h):
        queue.append((0, y))
        queue.append((w - 1, y))

    while queue:
        cx, cy = queue.popleft()
        idx = cy * w + cx
        if visited[idx]:
            continue
        visited[idx] = 1
        r, g, b, a = pixels[cx, cy]
        if a == 0 or matches((r, g, b)):
            pixels[cx, cy] = (0, 0, 0, 0)
            if cx > 0:
                queue.append((cx - 1, cy))
            if cx + 1 < w:
                queue.append((cx + 1, cy))
            if cy > 0:
                queue.append((cx, cy - 1))
            if cy + 1 < h:
                queue.append((cx, cy + 1))

    return rgba


def slice_sprite_sheet(
    sheet_path: Path,
    cols: int,
    rows: int,
    target_size: int = TARGET_SIZE,
) -> list[Image.Image]:
    """
    Slices a uniform grid sprite sheet, cleans any solid background, crops
    each sprite cleanly, and centers it inside a transparent target_size square.
    """
    sheet = remove_solid_background(Image.open(sheet_path))
    sw, sh = sheet.size
    cw, ch = sw // cols, sh // rows
    frames: list[Image.Image] = []

    for r in range(rows):
        for c in range(cols):
            cell = sheet.crop((c * cw, r * ch, (c + 1) * cw, (r + 1) * ch))
            bbox = cell.getbbox()
            if not bbox:
                continue
            cropped = cell.crop(bbox)
            cropped.thumbnail((target_size - 8, target_size - 8), Image.Resampling.LANCZOS)
            canvas = Image.new("RGBA", (target_size, target_size), (0, 0, 0, 0))
            ox = (target_size - cropped.width) // 2
            oy = target_size - cropped.height - 2
            canvas.paste(cropped, (ox, oy), cropped)
            frames.append(canvas)

    return frames


def _rot_pt(x: float, y: float, cx: float, cy: float, deg: float) -> tuple[float, float]:
    rad = math.radians(deg)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    dx, dy = x - cx, y - cy
    return (cx + dx * cos_a - dy * sin_a, cy + dx * sin_a + dy * cos_a)


def _draw_rotated_ellipse(
    layer: Image.Image,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    angle: float,
    fill: tuple[int, int, int, int],
    outline: tuple[int, int, int, int] | None = OUTLINE,
    width: int = STROKE,
) -> None:
    """Draws a crisp rotated ellipse onto an RGBA layer via a temporary patch."""
    pad = int(max(rx, ry) * 2 + width * 4 + 20)
    patch = Image.new("RGBA", (pad * 2, pad * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(patch)
    d.ellipse(
        (pad - rx, pad - ry, pad + rx, pad + ry),
        fill=fill,
        outline=outline,
        width=width if outline else 0,
    )
    if angle != 0:
        patch = patch.rotate(-angle, resample=Image.Resampling.BICUBIC, expand=False)
    layer.alpha_composite(patch, (int(cx - pad), int(cy - pad)))


def _draw_teardrop_ear(
    canvas: Image.Image,
    ax: float,
    ay: float,
    angle: float = 12.0,
    scale: float = 1.0,
) -> None:
    """Draws Snoopy's iconic black teardrop ear anchored at (ax, ay)."""
    pad = int(120 * scale)
    patch = Image.new("RGBA", (pad * 2, pad * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(patch)

    # Teardrop polygon + bottom bulb anchored near (pad, pad - 20*scale)
    pts = [
        (pad - 10 * scale, pad - 12 * scale),
        (pad + 12 * scale, pad - 8 * scale),
        (pad + 26 * scale, pad + 32 * scale),
        (pad + 28 * scale, pad + 64 * scale),
        (pad + 14 * scale, pad + 82 * scale),
        (pad - 6 * scale, pad + 82 * scale),
        (pad - 20 * scale, pad + 62 * scale),
        (pad - 18 * scale, pad + 26 * scale),
    ]
    d.polygon(pts, fill=BLACK)
    d.ellipse(
        (pad - 20 * scale, pad + 42 * scale, pad + 28 * scale, pad + 84 * scale),
        fill=BLACK,
    )
    d.ellipse(
        (pad - 12 * scale, pad - 16 * scale, pad + 14 * scale, pad + 10 * scale),
        fill=BLACK,
    )

    if angle != 0:
        patch = patch.rotate(-angle, resample=Image.Resampling.BICUBIC, center=(pad, pad))
    canvas.alpha_composite(patch, (int(ax - pad), int(ay - pad)))


def _draw_snoopy_head(
    canvas: Image.Image,
    cx: float,
    cy: float,
    head_tilt: float = 0.0,
    ear_angle: float = 10.0,
    eye_mode: str = "open",  # open, blink, happy, sleepy, worried
    mouth_mode: str = "smile",  # smile, open, eat, flat
    scale: float = 1.0,
    draw_ear: bool = True,
) -> None:
    """
    Draws Snoopy's iconic Peanuts head facing right, centered near (cx, cy).
    """
    pad = int(220 * scale)
    head_layer = Image.new("RGBA", (pad * 2, pad * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(head_layer)
    hx, hy = pad, pad

    # 1. Cranium (back-left rounded dome)
    d.ellipse(
        (hx - 68 * scale, hy - 54 * scale, hx + 28 * scale, hy + 42 * scale),
        fill=WHITE,
        outline=OUTLINE,
        width=STROKE,
    )

    # 2. Long bulbous snout extending right
    d.ellipse(
        (hx - 14 * scale, hy - 34 * scale, hx + 114 * scale, hy + 42 * scale),
        fill=WHITE,
        outline=OUTLINE,
        width=STROKE,
    )

    # Blend interior white between cranium and snout so no inner seam shows
    d.ellipse(
        (hx - 60 * scale, hy - 46 * scale, hx + 24 * scale, hy + 36 * scale),
        fill=WHITE,
    )
    d.ellipse(
        (hx - 10 * scale, hy - 28 * scale, hx + 106 * scale, hy + 36 * scale),
        fill=WHITE,
    )

    # 3. Mouth
    if mouth_mode == "smile":
        d.arc(
            (hx + 22 * scale, hy + 4 * scale, hx + 88 * scale, hy + 34 * scale),
            start=15,
            end=150,
            fill=OUTLINE,
            width=max(4, STROKE - 2),
        )
    elif mouth_mode == "open":
        d.chord(
            (hx + 34 * scale, hy + 10 * scale, hx + 82 * scale, hy + 38 * scale),
            start=0,
            end=180,
            fill=(210, 72, 76, 255),
            outline=OUTLINE,
            width=max(4, STROKE - 2),
        )
    elif mouth_mode == "eat":
        d.ellipse(
            (hx + 46 * scale, hy + 14 * scale, hx + 76 * scale, hy + 34 * scale),
            fill=(210, 72, 76, 255),
            outline=OUTLINE,
            width=max(4, STROKE - 2),
        )
    elif mouth_mode == "flat":
        d.line(
            [(hx + 38 * scale, hy + 22 * scale), (hx + 80 * scale, hy + 20 * scale)],
            fill=OUTLINE,
            width=max(4, STROKE - 2),
        )

    # 4. Classic black button nose on tip of snout
    nx1, ny1 = hx + 94 * scale, hy - 26 * scale
    nx2, ny2 = hx + 122 * scale, hy + 2 * scale
    d.ellipse((nx1, ny1, nx2, ny2), fill=BLACK)
    d.ellipse(
        (nx1 + 6 * scale, ny1 + 5 * scale, nx1 + 14 * scale, ny1 + 12 * scale),
        fill=NOSE_HIGHLIGHT,
    )

    # 5. Eye & eyebrow
    ex, ey = hx + 16 * scale, hy - 18 * scale
    if eye_mode == "open":
        d.ellipse(
            (ex - 6 * scale, ey - 10 * scale, ex + 6 * scale, ey + 10 * scale),
            fill=BLACK,
        )
        d.arc(
            (ex - 14 * scale, ey - 26 * scale, ex + 12 * scale, ey - 10 * scale),
            start=200,
            end=330,
            fill=OUTLINE,
            width=max(4, STROKE - 2),
        )
    elif eye_mode == "blink":
        d.arc(
            (ex - 10 * scale, ey - 2 * scale, ex + 12 * scale, ey + 10 * scale),
            start=10,
            end=170,
            fill=OUTLINE,
            width=max(4, STROKE - 2),
        )
    elif eye_mode == "happy":
        d.arc(
            (ex - 12 * scale, ey - 6 * scale, ex + 12 * scale, ey + 12 * scale),
            start=190,
            end=350,
            fill=OUTLINE,
            width=max(4, STROKE - 1),
        )
    elif eye_mode == "sleepy":
        d.arc(
            (ex - 11 * scale, ey - 4 * scale, ex + 11 * scale, ey + 10 * scale),
            start=15,
            end=165,
            fill=OUTLINE,
            width=max(4, STROKE - 1),
        )
    elif eye_mode == "worried":
        d.ellipse(
            (ex - 6 * scale, ey - 9 * scale, ex + 6 * scale, ey + 9 * scale),
            fill=BLACK,
        )
        d.line(
            [(ex - 14 * scale, ey - 16 * scale), (ex + 8 * scale, ey - 22 * scale)],
            fill=OUTLINE,
            width=max(4, STROKE - 2),
        )

    # 6. Black teardrop ear anchored at back-top of cranium
    if draw_ear:
        _draw_teardrop_ear(head_layer, hx - 42 * scale, hy - 12 * scale, angle=ear_angle, scale=scale)

    if head_tilt != 0:
        head_layer = head_layer.rotate(
            -head_tilt, resample=Image.Resampling.BICUBIC, center=(pad, pad)
        )

    canvas.alpha_composite(head_layer, (int(cx - pad), int(cy - pad)))


def _draw_paw(
    canvas: Image.Image,
    x: float,
    y: float,
    rx: float = 20,
    ry: float = 12,
    angle: float = 0.0,
    toes: bool = True,
) -> None:
    pad = int(max(rx, ry) * 2 + 24)
    patch = Image.new("RGBA", (pad * 2, pad * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(patch)
    d.ellipse((pad - rx, pad - ry, pad + rx, pad + ry), fill=WHITE, outline=OUTLINE, width=STROKE)
    if toes:
        d.line([(pad + rx * 0.45, pad - 2), (pad + rx * 0.85, pad - 2)], fill=OUTLINE, width=4)
        d.line([(pad + rx * 0.42, pad + 5), (pad + rx * 0.82, pad + 5)], fill=OUTLINE, width=4)
    if angle != 0:
        patch = patch.rotate(-angle, resample=Image.Resampling.BICUBIC)
    canvas.alpha_composite(patch, (int(x - pad), int(y - pad)))


def _draw_standing_snoopy(
    body_bob: float = 0.0,
    head_tilt: float = 0.0,
    ear_angle: float = 10.0,
    tail_angle: float = -22.0,
    left_leg_x: float = -12.0,
    left_leg_y: float = 0.0,
    right_leg_x: float = 14.0,
    right_leg_y: float = 0.0,
    front_arm_angle: float = 18.0,
    back_arm_angle: float = -14.0,
    eye_mode: str = "open",
    mouth_mode: str = "smile",
    held_prop: str | None = None,
) -> Image.Image:
    """Renders full standing/walking/dancing Snoopy onto a 440x440 RGBA canvas."""
    canvas = Image.new("RGBA", (CANVAS_SIZE, CANVAS_SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(canvas)

    cx = 206
    cy = 286 + body_bob

    # Back arm (behind torso)
    bx, by = _rot_pt(cx + 26, cy - 4, cx + 10, cy - 32, back_arm_angle)
    _draw_rotated_ellipse(canvas, bx, by, 14, 30, back_arm_angle, WHITE)

    # Back leg
    d.rounded_rectangle(
        (cx - 26 + left_leg_x, cy + 44 + left_leg_y, cx - 2 + left_leg_x, cy + 102 + left_leg_y),
        radius=12,
        fill=WHITE,
        outline=OUTLINE,
        width=STROKE,
    )
    _draw_paw(canvas, cx - 4 + left_leg_x, cy + 104 + left_leg_y, rx=22, ry=12, toes=True)

    # Tail (behind torso on left)
    tx, ty = _rot_pt(cx - 52, cy + 28, cx - 34, cy + 36, tail_angle)
    _draw_rotated_ellipse(canvas, tx, ty, 10, 26, tail_angle - 45, WHITE)

    # Main pear-shaped white torso
    d.ellipse(
        (cx - 46, cy - 42, cx + 44, cy + 68),
        fill=WHITE,
        outline=OUTLINE,
        width=STROKE,
    )

    # Iconic black spot on Snoopy's back
    _draw_rotated_ellipse(canvas, cx - 30, cy - 2, 14, 22, -14, BLACK, outline=None)

    # Front leg
    d.rounded_rectangle(
        (cx - 6 + right_leg_x, cy + 44 + right_leg_y, cx + 18 + right_leg_x, cy + 102 + right_leg_y),
        radius=12,
        fill=WHITE,
        outline=OUTLINE,
        width=STROKE,
    )
    _draw_paw(canvas, cx + 16 + right_leg_x, cy + 104 + right_leg_y, rx=22, ry=12, toes=True)

    # Red collar (connects cleanly between head & torso)
    d.rounded_rectangle(
        (cx - 26, cy - 58, cx + 30, cy - 36),
        radius=8,
        fill=RED,
        outline=OUTLINE,
        width=STROKE,
    )

    # Head (sits snugly onto collar)
    _draw_snoopy_head(
        canvas,
        cx=cx + 16,
        cy=cy - 90,
        head_tilt=head_tilt,
        ear_angle=ear_angle,
        eye_mode=eye_mode,
        mouth_mode=mouth_mode,
    )

    # Optional water glass / flower / balloon-hand / tennis-ball prop
    if held_prop == "water":
        gx, gy = cx + 76, cy + 4
        # Glass body
        glass_pts = [(gx - 24, gy - 32), (gx + 24, gy - 32), (gx + 18, gy + 30), (gx - 18, gy + 30)]
        d.polygon(glass_pts, fill=WATER_LIGHT, outline=OUTLINE, width=STROKE - 1)
        # Water fill
        water_pts = [(gx - 20, gy - 12), (gx + 20, gy - 12), (gx + 15, gy + 26), (gx - 15, gy + 26)]
        d.polygon(water_pts, fill=WATER_BLUE)
        # Rim & shine
        d.ellipse((gx - 24, gy - 38, gx + 24, gy - 26), fill=GLASS_RIM, outline=OUTLINE, width=5)
        d.line([(gx - 10, gy - 6), (gx - 8, gy + 18)], fill=WHITE, width=5)
    elif held_prop == "tennis_ball":
        bx, by = cx + 100, cy - 60
        d.ellipse((bx - 19, by - 19, bx + 19, by + 19), fill=BALL_YELLOW, outline=OUTLINE, width=5)
        d.chord((bx - 19, by - 19, bx + 19, by + 19), start=300, end=120, fill=BALL_RED, outline=OUTLINE, width=4)
        d.arc((bx - 12, by - 14, bx + 12, by + 14), start=220, end=40, fill=WHITE, width=3)

    # Front arm (anchored cleanly at shoulder)
    fx, fy = _rot_pt(cx + 18, cy - 2, cx + 10, cy - 28, front_arm_angle)
    _draw_rotated_ellipse(canvas, fx, fy, 13, 28, front_arm_angle, WHITE)

    return canvas


def generate_idle_frames() -> list[Image.Image]:
    configs = [
        dict(body_bob=0, head_tilt=0, ear_angle=10, tail_angle=-20, front_arm_angle=-12, back_arm_angle=10, eye_mode="open"),
        dict(body_bob=-3, head_tilt=-2, ear_angle=14, tail_angle=-36, front_arm_angle=-16, back_arm_angle=12, eye_mode="open"),
        dict(body_bob=-1, head_tilt=1, ear_angle=8, tail_angle=-12, front_arm_angle=-10, back_arm_angle=10, eye_mode="blink"),
    ]
    return [_draw_standing_snoopy(**cfg) for cfg in configs]


def generate_walk_frames() -> list[Image.Image]:
    configs = [
        dict(
            body_bob=-4,
            head_tilt=3,
            ear_angle=22,
            tail_angle=-35,
            left_leg_x=-20,
            left_leg_y=-4,
            right_leg_x=22,
            right_leg_y=-8,
            front_arm_angle=-28,
            back_arm_angle=26,
        ),
        dict(
            body_bob=2,
            head_tilt=0,
            ear_angle=12,
            tail_angle=-18,
            left_leg_x=-4,
            left_leg_y=0,
            right_leg_x=4,
            right_leg_y=-2,
            front_arm_angle=0,
            back_arm_angle=0,
        ),
        dict(
            body_bob=-5,
            head_tilt=-2,
            ear_angle=26,
            tail_angle=-40,
            left_leg_x=22,
            left_leg_y=-8,
            right_leg_x=-20,
            right_leg_y=-2,
            front_arm_angle=30,
            back_arm_angle=-28,
        ),
        dict(
            body_bob=2,
            head_tilt=1,
            ear_angle=14,
            tail_angle=-20,
            left_leg_x=4,
            left_leg_y=0,
            right_leg_x=-4,
            right_leg_y=0,
            front_arm_angle=4,
            back_arm_angle=-4,
        ),
    ]
    return [_draw_standing_snoopy(**cfg) for cfg in configs]


def generate_happy_frames() -> list[Image.Image]:
    """Snoopy's classic tip-toe Happy Dance!"""
    frames = []
    configs = [
        dict(
            body_bob=-16,
            head_tilt=-18,
            ear_angle=38,
            tail_angle=-48,
            left_leg_x=-14,
            left_leg_y=-14,
            right_leg_x=18,
            right_leg_y=-4,
            front_arm_angle=58,
            back_arm_angle=-68,
            eye_mode="happy",
            mouth_mode="open",
        ),
        dict(
            body_bob=-28,
            head_tilt=-22,
            ear_angle=48,
            tail_angle=-15,
            left_leg_x=-4,
            left_leg_y=-22,
            right_leg_x=6,
            right_leg_y=-22,
            front_arm_angle=74,
            back_arm_angle=-82,
            eye_mode="happy",
            mouth_mode="smile",
        ),
        dict(
            body_bob=-14,
            head_tilt=-14,
            ear_angle=34,
            tail_angle=-52,
            left_leg_x=16,
            left_leg_y=-4,
            right_leg_x=-14,
            right_leg_y=-14,
            front_arm_angle=50,
            back_arm_angle=-60,
            eye_mode="happy",
            mouth_mode="open",
        ),
        dict(
            body_bob=-24,
            head_tilt=-20,
            ear_angle=44,
            tail_angle=-20,
            left_leg_x=-8,
            left_leg_y=-18,
            right_leg_x=12,
            right_leg_y=-18,
            front_arm_angle=68,
            back_arm_angle=-76,
            eye_mode="happy",
            mouth_mode="smile",
        ),
    ]
    for idx, cfg in enumerate(configs):
        img = _draw_standing_snoopy(**cfg)
        d = ImageDraw.Draw(img)
        # Little musical notes floating around Snoopy
        nx = 84 + (idx % 2) * 16
        ny = 94 - (idx % 3) * 14
        d.ellipse((nx, ny + 18, nx + 18, ny + 32), fill=NOTE_DARK)
        d.line([(nx + 16, ny + 22), (nx + 16, ny - 6)], fill=NOTE_DARK, width=6)
        d.line([(nx + 16, ny - 6), (nx + 34, ny - 12)], fill=NOTE_DARK, width=7)
        if idx % 2 == 1:
            d.ellipse((340, 76, 356, 90), fill=GOLD, outline=OUTLINE, width=4)
        frames.append(img)
    return frames


def generate_eat_frames() -> list[Image.Image]:
    """Snoopy leaning joyfully over his red dog bowl."""
    frames = []
    for idx in range(3):
        canvas = Image.new("RGBA", (CANVAS_SIZE, CANVAS_SIZE), (0, 0, 0, 0))
        d = ImageDraw.Draw(canvas)

        # Red dog bowl on the right
        bx, by = 326, 370
        bowl_pts = [(bx - 54, by - 22), (bx + 54, by - 22), (bx + 68, by + 32), (bx - 68, by + 32)]
        d.polygon(bowl_pts, fill=RED, outline=OUTLINE, width=STROKE)
        # Kibble mound
        for kx, ky, col in [
            (bx - 24, by - 26, KIBBLE),
            (bx, by - 32, KIBBLE_DARK),
            (bx + 22, by - 26, KIBBLE),
            (bx - 10, by - 20, KIBBLE),
            (bx + 12, by - 20, KIBBLE_DARK),
        ]:
            d.ellipse((kx - 14, ky - 10, kx + 14, ky + 10), fill=col, outline=OUTLINE, width=4)
        d.polygon(bowl_pts, fill=None, outline=OUTLINE, width=STROKE)
        # Cute white bone icon on bowl
        d.rounded_rectangle((bx - 20, by + 2, bx + 20, by + 14), radius=5, fill=WHITE)

        # Snoopy crouching & leaning forward toward bowl
        lean = 10 if idx == 1 else 0
        cx, cy = 156, 304 + (4 if idx == 1 else 0)

        # Tail wagging excitedly
        _draw_rotated_ellipse(canvas, cx - 54, cy + 16, 10, 26, -42 + idx * 14, WHITE)

        # Torso leaning
        _draw_rotated_ellipse(canvas, cx, cy + 12, 46, 54, 24, WHITE)
        _draw_rotated_ellipse(canvas, cx - 22, cy - 8, 14, 22, 12, BLACK, outline=None)

        # Legs
        d.rounded_rectangle((cx - 32, cy + 48, cx - 8, cy + 96), radius=11, fill=WHITE, outline=OUTLINE, width=STROKE)
        _draw_paw(canvas, cx - 10, cy + 96, rx=22, ry=12, toes=True)
        d.rounded_rectangle((cx + 8, cy + 48, cx + 32, cy + 96), radius=11, fill=WHITE, outline=OUTLINE, width=STROKE)
        _draw_paw(canvas, cx + 30, cy + 96, rx=22, ry=12, toes=True)

        # Collar
        d.rounded_rectangle((cx + 6, cy - 42, cx + 52, cy - 22), radius=8, fill=RED, outline=OUTLINE, width=STROKE)

        # Head tilted down toward food bowl
        _draw_snoopy_head(
            canvas,
            cx=cx + 62,
            cy=cy - 68 + lean,
            head_tilt=22 + (10 if idx == 1 else 0),
            ear_angle=-12 if idx == 1 else 4,
            eye_mode="happy",
            mouth_mode="eat" if idx == 1 else "smile",
            scale=0.95,
        )

        # Happy munch crumbs on chomp frame
        if idx == 1:
            d.ellipse((bx - 36, by - 56, bx - 26, by - 46), fill=KIBBLE)
            d.ellipse((bx + 26, by - 62, bx + 36, by - 52), fill=KIBBLE_DARK)

        frames.append(canvas)
    return frames


def generate_sleep_floor_frames() -> list[Image.Image]:
    """
    Classic Peanuts belly-flop pose: Snoopy stretched flat on his stomach
    flush on the taskbar floor with chin resting down and black ear drooping.
    """
    frames = []
    for idx in range(3):
        canvas = Image.new("RGBA", (CANVAS_SIZE, CANVAS_SIZE), (0, 0, 0, 0))
        d = ImageDraw.Draw(canvas)

        rise = -2 if idx == 1 else (-1 if idx == 2 else 0)
        floor_y = 407

        # Stretched back legs trailing flat behind on the left
        d.rounded_rectangle(
            (46, floor_y - 24, 126, floor_y - 2),
            radius=10,
            fill=WHITE,
            outline=OUTLINE,
            width=STROKE,
        )
        _draw_paw(canvas, 56, floor_y - 8, rx=16, ry=10, angle=180, toes=False)

        # Tail resting flat at back
        _draw_rotated_ellipse(canvas, 98, floor_y - 36, 9, 22, -62, WHITE)

        # Long horizontal torso flat on stomach
        _draw_rotated_ellipse(canvas, 174, floor_y - 30 + rise, 70, 30, 0, WHITE)
        # Iconic black spot on top of back
        _draw_rotated_ellipse(canvas, 152, floor_y - 49 + rise, 22, 13, -6, BLACK, outline=None)

        # Front paw tucked gently under chest/chin
        _draw_paw(canvas, 232, floor_y - 10, rx=20, ry=10, toes=True)

        # Red collar
        d.rounded_rectangle(
            (236, floor_y - 54, 256, floor_y - 14),
            radius=7,
            fill=RED,
            outline=OUTLINE,
            width=STROKE,
        )

        # Head resting flat on its chin flush with the ground line!
        _draw_snoopy_head(
            canvas,
            cx=310,
            cy=floor_y - 40,
            head_tilt=4,
            ear_angle=48,
            eye_mode="sleepy",
            mouth_mode="smile",
            scale=0.88,
        )

        frames.append(canvas)
    return frames


def generate_run_frames(carry_ball: bool = False) -> list[Image.Image]:
    """Energetic beagle sprint (used for Play Fetch run & fetch_carry)."""
    configs = [
        dict(
            body_bob=-8,
            head_tilt=12,
            ear_angle=52,
            tail_angle=-52,
            left_leg_x=-32,
            left_leg_y=-10,
            right_leg_x=34,
            right_leg_y=-14,
            front_arm_angle=-48,
            back_arm_angle=44,
        ),
        dict(
            body_bob=-16,
            head_tilt=8,
            ear_angle=62,
            tail_angle=-30,
            left_leg_x=-14,
            left_leg_y=-18,
            right_leg_x=16,
            right_leg_y=-16,
            front_arm_angle=42,
            back_arm_angle=-36,
        ),
        dict(
            body_bob=-6,
            head_tilt=14,
            ear_angle=48,
            tail_angle=-56,
            left_leg_x=32,
            left_leg_y=-14,
            right_leg_x=-30,
            right_leg_y=-8,
            front_arm_angle=50,
            back_arm_angle=-46,
        ),
        dict(
            body_bob=-14,
            head_tilt=10,
            ear_angle=58,
            tail_angle=-28,
            left_leg_x=10,
            left_leg_y=-16,
            right_leg_x=-10,
            right_leg_y=-14,
            front_arm_angle=-38,
            back_arm_angle=34,
        ),
    ]
    frames = []
    for idx, cfg in enumerate(configs):
        img = _draw_standing_snoopy(
            **cfg,
            eye_mode="happy" if carry_ball else "open",
            mouth_mode="smile",
            held_prop="tennis_ball" if carry_ball else None,
        )
        d = ImageDraw.Draw(img)
        # Crisp Peanuts motion speed-lines trailing behind Snoopy
        y_off = 190 + (idx % 2) * 18
        d.line([(36, y_off), (82, y_off)], fill=OUTLINE, width=5)
        d.line([(24, y_off + 28), (68, y_off + 28)], fill=OUTLINE, width=5)
        frames.append(img)
    return frames


def generate_pink_flower_frames() -> list[Image.Image]:
    """Snoopy standing happily holding a tall green stem with a bloomed pink flower."""
    frames = []
    sways = [-5.0, 0.0, 5.0, 0.0]
    for idx, sway in enumerate(sways):
        img = _draw_standing_snoopy(
            body_bob=-2 if idx % 2 == 1 else 0,
            head_tilt=-4 + sway * 0.4,
            ear_angle=12 + sway * 0.6,
            tail_angle=-24 + sway * 2.0,
            front_arm_angle=-54,
            back_arm_angle=-12,
            eye_mode="happy" if idx == 1 else "open",
            mouth_mode="smile",
        )
        d = ImageDraw.Draw(img)

        # Hand anchor near forward-held front paw
        hx, hy = 248, 270
        fx, fy = 330 + sway * 2.4, 148

        # Tall green stem + two leaves
        d.line([(hx - 6, hy + 34), (fx, fy + 16)], fill=STEM_GREEN, width=8)
        d.ellipse((hx + 16, hy - 34, hx + 44, hy - 14), fill=LEAF_GREEN, outline=OUTLINE, width=4)
        d.ellipse((hx - 2, hy - 66, hx + 24, hy - 46), fill=LEAF_GREEN, outline=OUTLINE, width=4)

        # Large bloomed 5-petal pink flower
        for p_idx in range(5):
            ang = math.radians(p_idx * 72 + sway * 1.5)
            px = fx + math.cos(ang) * 20
            py = fy + math.sin(ang) * 20
            d.ellipse((px - 15, py - 15, px + 15, py + 15), fill=PINK_PETAL, outline=OUTLINE, width=4)
        d.ellipse((fx - 13, fy - 13, fx + 13, fy + 13), fill=GOLD, outline=OUTLINE, width=4)
        d.ellipse((fx - 5, fy - 5, fx + 5, fy + 5), fill=PINK_DARK)

        frames.append(img)
    return frames


def generate_balloons_hold_frames() -> list[Image.Image]:
    """
    Snoopy holding his paw up ready for the animated balloon strings drawn
    with smooth sine-wave breeze physics in main.py's paintEvent.
    """
    frames = []
    for idx in range(3):
        img = _draw_standing_snoopy(
            body_bob=-3 if idx == 1 else 0,
            head_tilt=-8,
            ear_angle=14 + idx * 2,
            tail_angle=-28 + idx * 6,
            front_arm_angle=-68,
            back_arm_angle=-14,
            eye_mode="happy" if idx == 1 else "open",
            mouth_mode="smile",
        )
        frames.append(img)
    return frames


def generate_sleep_frames() -> list[Image.Image]:
    """Alias kept for backward compatibility; uses classic floor belly-flop sleep."""
    return generate_sleep_floor_frames()


def generate_water_alert_frames() -> list[Image.Image]:
    """Snoopy holding a sparkling water glass with attentive eyes."""
    frames = []
    for idx in range(3):
        img = _draw_standing_snoopy(
            body_bob=-2 if idx == 1 else 0,
            head_tilt=-4 if idx == 1 else 0,
            ear_angle=16,
            tail_angle=-28 + idx * 8,
            front_arm_angle=42,
            back_arm_angle=-48,
            eye_mode="open",
            mouth_mode="smile",
            held_prop="water",
        )
        d = ImageDraw.Draw(img)
        # Sparkle next to the water glass
        sx = 326 + (idx % 2) * 14
        sy = 248 - idx * 8
        d.line([(sx - 10, sy), (sx + 10, sy)], fill=WATER_BLUE, width=5)
        d.line([(sx, sy - 10), (sx, sy + 10)], fill=WATER_BLUE, width=5)
        frames.append(img)
    return frames


def generate_sweat_frames() -> list[Image.Image]:
    """Snoopy panting slightly when CPU/RAM exceeds 80%."""
    frames = []
    for idx in range(2):
        img = _draw_standing_snoopy(
            body_bob=4 if idx == 1 else 0,
            head_tilt=8,
            ear_angle=6,
            tail_angle=-8,
            front_arm_angle=12,
            back_arm_angle=-8,
            eye_mode="worried",
            mouth_mode="open" if idx == 1 else "flat",
        )
        d = ImageDraw.Draw(img)
        # Blue sweat drops flying off Snoopy's forehead
        for dx, dy in [(152, 118 + idx * 12), (316, 128 - idx * 8)]:
            drop = [(dx, dy - 16), (dx + 12, dy + 6), (dx, dy + 16), (dx - 12, dy + 6)]
            d.polygon(drop, fill=SWEAT_BLUE, outline=OUTLINE, width=4)
        frames.append(img)
    return frames


def generate_drag_frames() -> list[Image.Image]:
    """Snoopy dangling gently when picked up by mouse."""
    frames = []
    for idx in range(2):
        img = _draw_standing_snoopy(
            body_bob=-8,
            head_tilt=6 if idx == 0 else -4,
            ear_angle=34 if idx == 0 else 24,
            tail_angle=-10 if idx == 0 else -35,
            left_leg_x=-10 if idx == 0 else -4,
            left_leg_y=12,
            right_leg_x=10 if idx == 0 else 4,
            right_leg_y=16,
            front_arm_angle=48 if idx == 0 else 30,
            back_arm_angle=-44 if idx == 0 else -26,
            eye_mode="worried",
            mouth_mode="flat",
        )
        frames.append(img)
    return frames


def generate_tray_icon() -> Image.Image:
    """Generates a crisp 256x256 Snoopy head badge (resized for PNG/ICO)."""
    canvas = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(canvas)
    d.ellipse((14, 14, 242, 242), fill=RED, outline=OUTLINE, width=10)
    _draw_snoopy_head(canvas, cx=116, cy=130, head_tilt=-4, ear_angle=12, scale=0.92)
    return canvas


def generate_snoopy_chime_wav(path: Path) -> None:
    """
    Synthesizes a crisp, loud 16-bit 44.1kHz mono WAV (`assets/snoopy_chime.wav`)
    combining a cheerful Peanuts-inspired upbeat piano motif followed by a
    cute double beagle "yip-yip!" bark.
    """
    sample_rate = 44100
    pcm: list[float] = []

    def add_silence(dur: float) -> None:
        pcm.extend([0.0] * int(sample_rate * dur))

    def add_piano_note(freqs: Sequence[float], dur: float, gain: float = 0.52) -> None:
        total = int(sample_rate * dur)
        attack = max(1, int(sample_rate * 0.006))
        for i in range(total):
            t = i / sample_rate
            env = min(1.0, i / attack) * math.exp(-t * 5.2)
            sig = 0.0
            for f in freqs:
                sig += (
                    0.65 * math.sin(2.0 * math.pi * f * t)
                    + 0.25 * math.sin(4.0 * math.pi * f * t)
                    + 0.10 * math.sin(6.0 * math.pi * f * t)
                )
            sig /= max(1, len(freqs))
            pcm.append(gain * env * sig)

    def add_beagle_yip(start_f: float, peak_f: float, end_f: float, dur: float, gain: float = 0.72) -> None:
        total = int(sample_rate * dur)
        phase = 0.0
        for i in range(total):
            u = i / max(1, total - 1)
            # Smooth arch pitch contour for expressive beagle yip
            if u < 0.35:
                freq = start_f + (peak_f - start_f) * (u / 0.35)
            else:
                freq = peak_f - (peak_f - end_f) * ((u - 0.35) / 0.65)
            phase += 2.0 * math.pi * freq / sample_rate
            env = math.sin(math.pi * min(1.0, u / 0.14)) if u < 0.14 else math.exp(-(u - 0.14) * 3.8)
            # Warm vocal formant overtones
            bark = (
                0.55 * math.sin(phase)
                + 0.32 * math.sin(2.0 * phase + 0.3)
                + 0.18 * math.sin(3.0 * phase)
                + 0.08 * math.sin(5.0 * phase)
            )
            pcm.append(gain * env * bark)

    # 1. Playful Peanuts-inspired syncopated piano motif (C major bounce)
    motif = [
        ((261.63, 523.25), 0.13),  # C4 + C5
        ((329.63, 659.25), 0.13),  # E4 + E5
        ((392.00, 783.99), 0.15),  # G4 + G5
        ((440.00, 880.00), 0.16),  # A4 + A5
        ((392.00, 783.99), 0.13),  # G4 + G5
        ((329.63, 659.25), 0.12),  # E4 + E5
        ((261.63, 523.25, 659.25, 783.99), 0.24),  # Bright C major chord
    ]
    for freqs, dur in motif:
        add_piano_note(freqs, dur)

    add_silence(0.08)

    # 2. Cute double beagle "yip-yip!"
    add_beagle_yip(390.0, 690.0, 350.0, 0.11, gain=0.76)
    add_silence(0.06)
    add_beagle_yip(430.0, 760.0, 390.0, 0.13, gain=0.82)

    # Normalize safely to ~0.88 peak and encode 16-bit PCM
    peak = max((abs(x) for x in pcm), default=1.0)
    scale = min(1.0, 0.88 / peak) if peak > 0 else 1.0
    int_samples = [max(-32767, min(32767, int(x * scale * 32767))) for x in pcm]

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack("<" + "h" * len(int_samples), *int_samples))


def generate_chime_wav(path: Path) -> None:
    """Backward-compatible alias that writes the Snoopy chime WAV."""
    generate_snoopy_chime_wav(path)


_LUT_SIZE = 4096
_SIN_LUT = [math.sin(2.0 * math.pi * i / _LUT_SIZE) for i in range(_LUT_SIZE)]


def _fast_sin(phase_cycles: float) -> float:
    return _SIN_LUT[int(phase_cycles * _LUT_SIZE) & (_LUT_SIZE - 1)]


def _render_stereo_track_wav(
    path: Path,
    duration_sec: float,
    notes: Sequence[tuple[float, float, float, float, float, float]],
    sample_rate: int = 44100,
) -> None:
    """
    Renders a polyphonic 16-bit stereo 44.1kHz WAV from note events:
    (start_sec, dur_sec, freq_hz, gain, pan [-1..1], decay_rate).
    """
    total_samples = int(duration_sec * sample_rate)
    left = [0.0] * total_samples
    right = [0.0] * total_samples
    lut = _SIN_LUT
    lut_mask = _LUT_SIZE - 1
    lut_size = _LUT_SIZE

    for start_s, dur_s, freq, gain, pan, decay in notes:
        s_idx = max(0, int(start_s * sample_rate))
        n_len = int(dur_s * sample_rate)
        if s_idx >= total_samples or n_len <= 0:
            continue
        end_idx = min(total_samples, s_idx + n_len)
        attack = max(1, int(0.008 * sample_rate))
        step1 = freq / sample_rate * lut_size
        step2 = step1 * 2.0
        step3 = step1 * 3.0
        decay_step = math.exp(-decay / sample_rate)

        pan_l = gain * math.sqrt(0.5 * (1.0 - max(-1.0, min(1.0, pan))))
        pan_r = gain * math.sqrt(0.5 * (1.0 + max(-1.0, min(1.0, pan))))

        env = 1.0
        p1 = 0.0
        p2 = 0.0
        p3 = 0.0
        for i in range(end_idx - s_idx):
            att = (i / attack) if i < attack else 1.0
            sig = (
                0.68 * lut[int(p1) & lut_mask]
                + 0.22 * lut[int(p2) & lut_mask]
                + 0.10 * lut[int(p3) & lut_mask]
            )
            amp = att * env
            idx = s_idx + i
            left[idx] += sig * amp * pan_l
            right[idx] += sig * amp * pan_r
            p1 += step1
            p2 += step2
            p3 += step3
            env *= decay_step

    peak = max(max((abs(x) for x in left), default=1.0), max((abs(x) for x in right), default=1.0), 1e-6)
    scale = min(1.0, 0.86 / peak)
    pcm = array("h")
    for l_val, r_val in zip(left, right):
        pcm.append(max(-32767, min(32767, int(l_val * scale * 32767))))
        pcm.append(max(-32767, min(32767, int(r_val * scale * 32767))))

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


def generate_peanuts_music_tracks(asset_dir: Path = ASSET_DIR, force: bool = True) -> dict[str, Path]:
    """
    Synthesizes 3 loopable ~16s Peanuts-inspired 16-bit 44.1kHz stereo WAV tracks:
    - music_linus_lucy.wav: Upbeat bouncy jazz piano & walking bassline
    - music_skating.wav: Dreamy 3/4 winter waltz piano arpeggios
    - music_joe_cool.wav: Swinging jazz groove
    """
    asset_dir.mkdir(parents=True, exist_ok=True)
    # Note frequency helper (MIDI -> Hz)
    def hz(midi: int) -> float:
        return 440.0 * (2.0 ** ((midi - 69) / 12.0))

    tracks: dict[str, Path] = {}

    # 1. "Linus & Lucy" (Classic Peanuts Dance Theme) - 16s @ 150 BPM (0.4s/beat)
    linus_path = asset_dir / "music_linus_lucy.wav"
    if force or not linus_path.exists():
        beat = 0.40
        events: list[tuple[float, float, float, float, float, float]] = []
        # 10 bars of 4/4 (40 beats = 16.0s)
        bass_pattern = [
            (0.0, 41, 0.42), (0.5, 48, 0.34), (1.0, 53, 0.38), (1.5, 48, 0.34),
            (2.0, 55, 0.38), (2.5, 48, 0.34), (3.0, 53, 0.38), (3.5, 48, 0.34),
        ]
        # Alternating F major / Ab-Eb-G turnaround bars
        melody_phrase = [
            (0.0, 1.0, [65, 69, 72]), (1.0, 0.5, [67, 70]), (1.5, 0.75, [69, 72]),
            (2.5, 0.5, [69, 72]), (3.0, 0.5, [67, 70]), (3.5, 0.5, [65, 69]),
            (4.0, 1.25, [65, 69, 72]), (5.5, 0.5, [67, 70]), (6.0, 1.5, [69, 72, 77]),
        ]
        turnaround = [
            (0.0, 1.0, [68, 72, 75]), (1.5, 0.75, [67, 70, 74]),
            (2.5, 0.75, [65, 69, 72]), (3.25, 0.75, [67, 70, 74]),
        ]
        for bar in range(10):
            t0 = bar * 4.0 * beat
            root_shift = 0 if bar % 4 in (0, 1) else (3 if bar % 4 == 2 else 2)
            for b_off, midi_n, dur_b in bass_pattern:
                events.append((t0 + b_off * beat, dur_b * beat, hz(midi_n + (0 if bar % 4 < 2 else root_shift)), 0.42, -0.25, 5.5))
            if bar % 4 in (0, 2):
                phrase = melody_phrase if bar % 4 == 0 else turnaround
                for m_off, dur_b, chord in phrase:
                    for mn in chord:
                        events.append((t0 + m_off * beat, dur_b * beat, hz(mn), 0.34, 0.25, 4.8))
        _render_stereo_track_wav(linus_path, 16.0, events)
    tracks["linus_lucy"] = linus_path

    # 2. "Skating" (Winter Waltz) - 16.2s in dreamy 3/4 waltz (0.45s/beat, 12 bars = 16.2s)
    skating_path = asset_dir / "music_skating.wav"
    if force or not skating_path.exists():
        beat = 0.45
        events = []
        waltz_chords = [
            (48, [64, 67, 71, 74]),  # Cmaj9
            (53, [69, 72, 76, 79]),  # Fmaj9
            (50, [65, 69, 72, 76]),  # Dm9
            (55, [67, 71, 74, 77]),  # G7
            (48, [64, 67, 71, 76]),  # Cmaj7
            (45, [60, 64, 67, 71]),  # Am9
            (53, [65, 69, 72, 76]),  # Fmaj7
            (55, [67, 71, 74, 79]),  # G13
            (48, [64, 67, 71, 74]),
            (53, [69, 72, 76, 79]),
            (55, [67, 71, 74, 77]),
            (48, [64, 67, 72, 76]),
        ]
        for bar, (bass_m, arp) in enumerate(waltz_chords):
            t0 = bar * 3.0 * beat
            events.append((t0, 2.7 * beat, hz(bass_m), 0.38, -0.3, 2.2))
            # Flowing 6-eighth-note arpeggio per 3/4 bar
            seq = [arp[0], arp[1], arp[2], arp[3], arp[2], arp[1]]
            for step_i, mn in enumerate(seq):
                events.append((t0 + step_i * 0.5 * beat, 1.1 * beat, hz(mn), 0.30, 0.22, 3.6))
        _render_stereo_track_wav(skating_path, len(waltz_chords) * 3.0 * beat, events)
    tracks["skating"] = skating_path

    # 3. "Joe Cool" (Snoopy's Jazz Groove) - 16.0s swung walking bass & cool riffs
    joe_path = asset_dir / "music_joe_cool.wav"
    if force or not joe_path.exists():
        beat = 0.50  # 120 BPM (8 bars = 16.0s)
        events = []
        walking_bars = [
            [46, 50, 53, 55],  # Bb walking
            [46, 50, 53, 56],
            [51, 55, 58, 60],  # Eb walking
            [46, 50, 53, 55],
            [53, 57, 60, 62],  # F7 walking
            [51, 55, 58, 60],  # Eb7
            [46, 50, 53, 55],  # Bb
            [53, 57, 60, 58],  # Turnaround
        ]
        swung_riff = [
            (0.0, 0.6, [68, 74, 77]),
            (0.66, 0.4, [70, 74, 79]),
            (1.33, 0.7, [68, 73, 77]),
            (2.33, 0.5, [65, 68, 72]),
            (3.0, 0.8, [68, 74, 77]),
        ]
        for bar, walk in enumerate(walking_bars):
            t0 = bar * 4.0 * beat
            for b_i, mn in enumerate(walk):
                events.append((t0 + b_i * beat, 0.9 * beat, hz(mn), 0.44, -0.25, 4.5))
            if bar % 2 == 0:
                for r_off, r_dur, chord in swung_riff:
                    for mn in chord:
                        events.append((t0 + r_off * beat, r_dur * beat, hz(mn), 0.30, 0.25, 5.2))
            else:
                # Cool syncopated stabs on 2-and and 4
                for stab_t, chord in [(1.66, [68, 72, 74, 77]), (3.0, [68, 73, 76])]:
                    for mn in chord:
                        events.append((t0 + stab_t * beat, 0.55 * beat, hz(mn), 0.30, 0.28, 5.6))
        _render_stereo_track_wav(joe_path, 16.0, events)
    tracks["joe_cool"] = joe_path

    return tracks


def _save_frames(name: str, frames: Sequence[Image.Image], mirror: bool = False) -> list[Path]:
    saved: list[Path] = []
    for idx, frame in enumerate(frames):
        out = frame.resize((TARGET_SIZE, TARGET_SIZE), Image.Resampling.LANCZOS)
        if mirror:
            out = out.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        dest = ASSET_DIR / f"{name}_{idx}.png"
        out.save(dest, "PNG")
        saved.append(dest)
    return saved


def generate_all_assets(force: bool = True) -> dict[str, list[Path]]:
    """Generates all 175x175 Snoopy animation frames, tray/taskbar icons, and chime."""
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    walk_frames = generate_walk_frames()
    run_frames = generate_run_frames(carry_ball=False)
    fetch_carry_frames = generate_run_frames(carry_ball=True)
    flower_frames = generate_pink_flower_frames()
    balloon_frames = generate_balloons_hold_frames()

    # Remove deprecated doghouse sleep sprites if present from earlier builds
    for stale in list(ASSET_DIR.glob("sleep_doghouse_*.png")) + list(ASSET_DIR.glob("sleep_*.png")):
        if not stale.name.startswith("sleep_floor_"):
            try:
                stale.unlink()
            except OSError:
                pass

    manifest: dict[str, list[Path]] = {}
    manifest["idle"] = _save_frames("idle", generate_idle_frames())
    manifest["walk_right"] = _save_frames("walk_right", walk_frames)
    manifest["walk_left"] = _save_frames("walk_left", walk_frames, mirror=True)
    manifest["run_right"] = _save_frames("run_right", run_frames)
    manifest["run_left"] = _save_frames("run_left", run_frames, mirror=True)
    manifest["fetch_carry_right"] = _save_frames("fetch_carry_right", fetch_carry_frames)
    manifest["fetch_carry_left"] = _save_frames("fetch_carry_left", fetch_carry_frames, mirror=True)
    manifest["eat"] = _save_frames("eat", generate_eat_frames())
    manifest["sleep_floor"] = _save_frames("sleep_floor", generate_sleep_floor_frames())
    manifest["pink_flower_right"] = _save_frames("pink_flower_right", flower_frames)
    manifest["pink_flower_left"] = _save_frames("pink_flower_left", flower_frames, mirror=True)
    manifest["balloons_hold_right"] = _save_frames("balloons_hold_right", balloon_frames)
    manifest["balloons_hold_left"] = _save_frames("balloons_hold_left", balloon_frames, mirror=True)
    manifest["water_alert"] = _save_frames("water_alert", generate_water_alert_frames())
    manifest["happy"] = _save_frames("happy", generate_happy_frames())
    manifest["sweat"] = _save_frames("sweat", generate_sweat_frames())
    manifest["drag"] = _save_frames("drag", generate_drag_frames())

    icon_base = generate_tray_icon()
    icon_path = ASSET_DIR / "icon.png"
    ico_path = ASSET_DIR / "icon.ico"
    if force or not icon_path.exists():
        icon_base.resize((64, 64), Image.Resampling.LANCZOS).save(icon_path, "PNG")
    if force or not ico_path.exists():
        icon_base.save(
            ico_path,
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )
    manifest["icon"] = [icon_path, ico_path]

    snoopy_chime_path = ASSET_DIR / "snoopy_chime.wav"
    if force or not snoopy_chime_path.exists():
        generate_snoopy_chime_wav(snoopy_chime_path)
    chime_path = ASSET_DIR / "chime.wav"
    if force or not chime_path.exists():
        generate_snoopy_chime_wav(chime_path)
    manifest["chime"] = [snoopy_chime_path, chime_path]

    music_tracks = generate_peanuts_music_tracks(ASSET_DIR, force=force)
    manifest["music"] = list(music_tracks.values())

    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate or clean Snoopy sprite assets.")
    parser.add_argument(
        "--clean-sheet",
        type=Path,
        default=None,
        help="Optional path to an external uniform sprite sheet to background-strip and slice.",
    )
    parser.add_argument("--cols", type=int, default=4, help="Columns in --clean-sheet.")
    parser.add_argument("--rows", type=int, default=1, help="Rows in --clean-sheet.")
    parser.add_argument("--prefix", type=str, default="custom", help="Output filename prefix.")
    args = parser.parse_args()

    if args.clean_sheet is not None:
        ASSET_DIR.mkdir(parents=True, exist_ok=True)
        sliced = slice_sprite_sheet(args.clean_sheet, cols=args.cols, rows=args.rows)
        for i, frame in enumerate(sliced):
            out = ASSET_DIR / f"{args.prefix}_{i}.png"
            frame.save(out, "PNG")
            print(f"Saved cleaned slice: {out}")
        return

    manifest = generate_all_assets(force=True)
    total_files = sum(len(v) for v in manifest.values())
    print(f"Generated {total_files} Snoopy assets in {ASSET_DIR}")


if __name__ == "__main__":
    main()
