#!/usr/bin/env python3
"""Render the built-in fireplace styles as seamless 1080p30 H.264 loops.

Runs on a normal computer (not the Pi): numpy + ffmpeg. Every style is
built from fields that are periodic in time, so the last frame flows into
the first with no seam. Output: videos/<style>.mp4 + videos/<style>.jpg

    python3 tools/render_styles.py            # all styles
    python3 tools/render_styles.py ember 2    # one style, 2 second test
"""
import os
import subprocess
import sys

import numpy as np

FPS = 30
LOOP_S = 20
W, H = 960, 540          # internal render size, ffmpeg scales to 1920x1080
OUT = os.path.join(os.path.dirname(__file__), "..", "videos")


# ---------------------------------------------------------------- noise
def periodic_noise(shape, beta=2.6, feature=(80, 80), seed=0):
    """fBm-ish noise that tiles in every axis (FFT-filtered white noise).

    feature: largest blob size in pixels per axis (sets the low cutoff and
    the anisotropy; flames want taller-than-wide)."""
    rng = np.random.default_rng(seed)
    white = rng.standard_normal(shape).astype(np.float32)
    freqs = np.meshgrid(*[np.fft.fftfreq(n) * fs for n, fs in zip(shape, feature)],
                        indexing="ij", sparse=True)
    k = np.sqrt(sum(f ** 2 for f in freqs))
    k = np.maximum(k, 1.0)
    spec = np.fft.fftn(white) / k ** (beta / 2)
    spec[(0,) * len(shape)] = 0
    n = np.real(np.fft.ifftn(spec)).astype(np.float32)
    n -= n.mean()
    n /= n.std() + 1e-6
    return n


def sample(tex, ys, xs):
    """Bilinear sample of a tiling 2D texture at float coords (wraps)."""
    th, tw = tex.shape
    y0 = np.floor(ys).astype(np.int64)
    x0 = np.floor(xs).astype(np.int64)
    fy = (ys - y0).astype(np.float32)
    fx = (xs - x0).astype(np.float32)
    y0 %= th
    x0 %= tw
    y1 = (y0 + 1) % th
    x1 = (x0 + 1) % tw
    a = tex[y0, x0] * (1 - fx) + tex[y0, x1] * fx
    b = tex[y1, x0] * (1 - fx) + tex[y1, x1] * fx
    return a * (1 - fy) + b * fy


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def ramp(v, stops):
    """Map v in [0,1] through color stops [(pos, (r,g,b)), ...] -> float rgb."""
    pos = np.array([s[0] for s in stops], np.float32)
    cols = np.array([s[1] for s in stops], np.float32)
    out = np.empty(v.shape + (3,), np.float32)
    for c in range(3):
        out[..., c] = np.interp(v, pos, cols[:, c])
    return out


# ---------------------------------------------------------------- shared scene
YY, XX = np.mgrid[0:H, 0:W].astype(np.float32)
U = XX / W                      # 0..1 left to right
V = 1.0 - YY / H                # 0 at bottom, 1 at top

LOGS = [  # (cx, cy, half_len, radius, angle) in normalized units; back to front
    (0.39, 0.17, 0.20, 0.042, 0.18),
    (0.62, 0.17, 0.20, 0.042, -0.20),
    (0.50, 0.085, 0.30, 0.046, 0.02),
]


def logs_layer(seed=21):
    """Round-shaded logs. Returns (coverage, rgb, glow_band)."""
    aspect = W / H
    cover = np.zeros((H, W), np.float32)
    rgb = np.zeros((H, W, 3), np.float32)
    glow = np.zeros((H, W), np.float32)
    bark = periodic_noise((H, W), 1.8, (6, 140), seed)
    for i, (cx, cy, hl, r, ang) in enumerate(LOGS):
        dx = (U - cx) * aspect
        dy = V - cy
        ca, sa = np.cos(ang), np.sin(ang)
        px = dx * ca + dy * sa
        py = -dx * sa + dy * ca
        qx = np.maximum(np.abs(px) - hl * aspect * 0.5, 0)
        d = np.sqrt(qx ** 2 + py ** 2) - r                      # capsule SDF
        inside = smoothstep(1.5 / H, -1.5 / H, d)
        round_ = np.sqrt(np.clip(1 - (py / r) ** 2, 0, 1))      # cylinder shading
        end = smoothstep(0.0, 0.6 * r, qx)                       # cut ends
        base = (0.07 + 0.05 * round_ + 0.015 * bark) * (1 - 0.4 * end)
        col = np.stack([base * 1.0, base * 0.66, base * 0.48], -1)
        # charred cracks glow on the top and underside
        crack = smoothstep(0.9, 1.9, np.abs(bark)) * (np.abs(py / r) > 0.45)
        rgb = rgb * (1 - inside[..., None]) + col * inside[..., None]
        glow = glow * (1 - inside) + inside * crack
        cover = np.maximum(cover, inside)
    return cover, rgb, glow


def hearth_bed():
    """Where flames are fed from: a soft row of hot spots along the logs."""
    bed = np.zeros(W, np.float32)
    u = np.linspace(0, 1, W, dtype=np.float32)
    for c, w, a in [(0.30, 0.06, 0.8), (0.40, 0.07, 1.0), (0.50, 0.08, 1.15),
                    (0.60, 0.07, 1.0), (0.70, 0.06, 0.8)]:
        bed += a * np.exp(-((u - c) / w) ** 2)
    return np.clip(bed, 0, 1.2)


# ---------------------------------------------------------------- styles
class Flames:
    """Domain-warped scrolling noise: the classic fire shader, tuned to loop."""

    def __init__(self, seed, speed=(7, 4), warp_speed=2, height=0.48, root=0.14,
                 feature=(70, 150), bed=None):
        F = FPS * LOOP_S
        self.speed = speed
        self.warp_speed = warp_speed
        # each layer's texture height equals the distance it scrolls per loop
        self.tex = [periodic_noise((s * F, W), 4.6, (feature[1] / (1 + 0.6 * i), feature[0] / (1 + 0.6 * i)),
                                   seed + i) for i, s in enumerate(speed)]
        self.warp = periodic_noise((warp_speed * F, W), 5.0, (160, 160), seed + 9)
        self.warp2 = periodic_noise((warp_speed * F, W), 5.0, (160, 160), seed + 10)
        self.bed = (hearth_bed() if bed is None else bed)[None, :]
        self.height = height
        self.root = root

    def field(self, f):
        wy = YY + self.warp_speed * f
        wx = sample(self.warp, wy, XX) * 14
        wy2 = sample(self.warp2, wy, XX) * 14
        n = 0
        for tex, s, amp in zip(self.tex, self.speed, (0.7, 0.3)):
            n = n + amp * sample(tex, YY + s * f + wy2, XX + wx * (1 + 2 * V))
        n = np.clip(n * 0.28 + 0.5, 0, 1)                  # ~0..1
        rise = np.clip((V - self.root) / self.height, 0, 1.5)
        heat = self.bed * 1.0 - rise + (n - 0.5) * 1.5 * np.minimum(0.2 + rise, 0.8)
        heat *= smoothstep(self.root - 0.05, self.root + 0.03, V) * smoothstep(0.08, 0.3, self.bed)
        return np.clip(heat, 0, 1.3), n


FIRE_STOPS = [(0.00, (0, 0, 0)), (0.10, (40, 4, 0)), (0.28, (150, 22, 2)),
              (0.48, (235, 80, 8)), (0.70, (255, 165, 40)), (0.90, (255, 225, 140)),
              (1.10, (255, 250, 225))]


def back_wall(seed=3):
    """Dark sooty firebox: brick courses barely visible, lit by the fire."""
    n = periodic_noise((H, W), 2.0, (200, 200), seed) * 0.5
    row = (YY // 34).astype(int)
    bx = (XX + (row % 2) * 40) % 80
    by = YY % 34
    mortar = ((bx < 3) | (by < 3)).astype(np.float32)
    wall = (0.05 + 0.015 * n) * (1 - 0.5 * mortar)
    rgb = np.stack([wall * 1.0, wall * 0.55, wall * 0.42], -1)
    return np.clip(rgb, 0, 1)


def style_classic():
    F = FPS * LOOP_S
    fl = Flames(seed=11)
    back = Flames(seed=77, speed=(5, 3), height=0.40, root=0.16)   # a second, dimmer sheet
    wall = back_wall()
    cover, logs_rgb, glow = logs_layer()
    gtex = periodic_noise((F, 64), 2.0, (40, 30), 31)               # per-crack pulse
    gx = (XX / W * 63).astype(int)

    def frame(f):
        heat, _ = fl.field(f)
        heat2, _ = back.field(f)
        h = np.maximum(heat, heat2 * 0.7)
        col = ramp(h, FIRE_STOPS) / 255.0
        light = np.clip(h.mean() * 4.0, 0, 1.2)
        img = wall * (0.4 + 2.2 * light) + col
        pulse = np.clip(gtex[f % F][gx] * 0.5 + 0.6, 0, 1.2)
        ember = (glow * pulse)[..., None] * np.array([1.0, 0.32, 0.04], np.float32)
        logs = logs_rgb * (0.6 + 0.5 * light) + ember
        # flames lick up in front of the top of the logs, not the bottom
        over = smoothstep(0.13, 0.22, V)[..., None] * col * 0.35
        img = img * (1 - cover[..., None]) + (logs + over) * cover[..., None]
        # floor and coal glow under the pile
        img += (np.exp(-((V - 0.055) / 0.04) ** 2) * hearth_bed()[None, :] * (0.12 + 0.1 * light))[..., None] \
            * np.array([1.0, 0.35, 0.06], np.float32)
        return img
    return frame


def style_cartoon():
    fl = Flames(seed=5, speed=(8, 4), height=0.40, feature=(110, 230))
    cover, _, _ = logs_layer()
    # flat storybook firebox: arched opening, warm bricks
    row = (YY // 30).astype(int)
    bx = (XX + (row % 2) * 45) % 90
    by = YY % 30
    mortar = (bx < 4) | (by < 4)
    wall = np.where(mortar[..., None], [0.08, 0.04, 0.035], [0.20, 0.08, 0.06]).astype(np.float32)
    bands = [(0.12, (0.62, 0.08, 0.10)), (0.36, (0.95, 0.35, 0.08)),
             (0.62, (1.0, 0.70, 0.15)), (0.88, (1.0, 0.95, 0.65))]
    log_col = np.array([0.42, 0.22, 0.10], np.float32)
    log_dark = np.array([0.22, 0.10, 0.05], np.float32)

    def frame(f):
        heat, _ = fl.field(f)
        img = wall.copy()
        for th, c in bands:
            m = smoothstep(th - 0.012, th + 0.012, heat)[..., None]
            img = img * (1 - m) + np.array(c, np.float32) * m
        shade = np.where(((V * 60 % 6) < 1.0)[..., None], log_dark, log_col)
        front = cover * (1 - smoothstep(0.17, 0.2, V))
        img = img * (1 - front[..., None]) + shade * front[..., None]
        return img
    return frame


def coal_bed(seed=51, n=140):
    """Voronoi lumps of coal in a low mound. Returns (mask, cell_id, edge)."""
    rng = np.random.default_rng(seed)
    pts = []
    while len(pts) < n:
        u, v = rng.uniform(0.15, 0.85), rng.uniform(0.0, 0.2)
        if v < 0.17 * np.sin(np.pi * (u - 0.15) / 0.7) ** 0.6:
            pts.append((u * W, (1 - v) * H))
    pts = np.array(pts, np.float32)
    d1 = np.full((H, W), 1e9, np.float32)
    d2 = np.full((H, W), 1e9, np.float32)
    cid = np.zeros((H, W), np.int32)
    for i, (px, py) in enumerate(pts):
        d = np.sqrt((XX - px) ** 2 + ((YY - py) * 1.6) ** 2)
        closer = d < d1
        d2 = np.where(closer, d1, np.minimum(d2, d))
        cid = np.where(closer, i, cid)
        d1 = np.where(closer, d, d1)
    edge = smoothstep(0, 4, d2 - d1) * smoothstep(0, 3, d1)                     # 0 on cracks
    mound = 0.18 * np.clip(np.sin(np.pi * (U - 0.12) / 0.76), 0, 1) ** 0.6
    mask = smoothstep(0.004, -0.004, V - mound) * (d1 < 40)
    return mask.astype(np.float32), cid, edge, len(pts)


def style_embers():
    """Late-night coal bed: low flames, breathing coals, drifting sparks."""
    F = FPS * LOOP_S
    bed = hearth_bed() * 0.75
    fl = Flames(seed=40, speed=(5, 3), height=0.30, root=0.12, bed=bed)
    wall = back_wall(7) * 0.6
    mask, cid, edge, n = coal_bed()
    rng = np.random.default_rng(9)
    ph = rng.uniform(0, 2 * np.pi, n).astype(np.float32)[cid]
    cyc = rng.integers(1, 4, n).astype(np.float32)[cid]
    base = rng.uniform(0.15, 0.65, n).astype(np.float32)[cid]
    shade = periodic_noise((H, W), 3.0, (20, 20), 54) * 0.12
    sparks = [(rng.uniform(0.3, 0.7), rng.uniform(0, 1), rng.uniform(0.5, 1.2),
               rng.integers(1, 4), rng.uniform(0.003, 0.01)) for _ in range(30)]
    coal_stops = [(0, (12, 6, 5)), (0.35, (90, 14, 2)), (0.65, (210, 60, 6)),
                  (0.85, (255, 130, 30)), (1.0, (255, 200, 110))]

    def frame(f):
        t = f / F
        heat, _ = fl.field(f)
        glow = base + 0.25 * np.sin(2 * np.pi * cyc * t + ph) + shade
        coal = np.clip(glow * edge, 0, 1)
        coal_rgb = ramp(coal, coal_stops) / 255
        light = coal.mean() * 3 + heat.mean() * 2
        img = wall * (0.6 + 2.0 * light) + ramp(heat * 0.9, FIRE_STOPS) / 255.0
        img = img * (1 - mask[..., None]) + coal_rgb * mask[..., None]
        for x0, p0, sp, cy_, wob in sparks:
            p = (p0 + t * cy_) % 1.0          # integer cycles per loop => periodic
            y = 0.15 + p * sp * 0.7
            x = x0 + wob * np.sin(2 * np.pi * (t * cy_ * 2 + p0)) * 3
            life = np.sin(np.pi * p) ** 2
            cx, cy = x * W, (1 - y) * H
            if not (0 <= cx < W and 4 <= cy < H - 4):
                continue
            ys = slice(int(cy) - 4, int(cy) + 5)
            xs = slice(max(int(cx) - 4, 0), min(int(cx) + 5, W))
            d2 = (XX[ys, xs] - cx) ** 2 + (YY[ys, xs] - cy) ** 2
            img[ys, xs] += (np.exp(-d2 / 1.5) * life)[..., None] * np.array([1.0, 0.55, 0.15])
        return img
    return frame


def style_pixel():
    """Demoscene-style cellular fire on a 160x90 grid, scaled up crisp."""
    gw, gh = 160, 90
    F = FPS * LOOP_S
    pal = ramp(np.linspace(0, 1, 37), [
        (0.0, (7, 7, 7)), (0.15, (71, 15, 7)), (0.3, (143, 39, 7)), (0.45, (191, 71, 7)),
        (0.6, (223, 87, 7)), (0.72, (207, 111, 15)), (0.82, (199, 135, 23)),
        (0.9, (191, 167, 39)), (0.96, (215, 215, 159)), (1.0, (255, 255, 255))]) / 255
    rng = np.random.default_rng(3)
    grid = np.zeros((gh, gw), np.int16)
    src = np.zeros(gw, np.int16)
    src[20:140] = 36
    grid[-1] = src
    frames = []
    total = F + FPS * 2               # extra seconds used to crossfade the loop

    def step(g):
        for y in range(gh - 1):
            below = g[y + 1]
            r = rng.integers(-1, 2, gw)
            dst = (np.arange(gw) + r) % gw
            row = np.maximum(below - (rng.random(gw) < 0.62), 0)
            g[y, dst] = row
        return g
    for _ in range(gh * 2):
        grid = step(grid)
    for f in range(total):
        grid = step(grid)
        frames.append(pal[grid].astype(np.float32))
    xf = FPS * 2
    loop = frames[:F]
    for i in range(xf):          # blend the tail into the head
        a = (i + 1) / (xf + 1)
        loop[i] = frames[F + i] * (1 - a) + frames[i] * a

    def frame(f):
        return loop[f]
    frame.size = (gw, gh)
    frame.scale = "neighbor"
    return frame


# ---------------------------------------------------------------- armageddon
ASSETS = os.path.join(os.path.dirname(__file__), "assets")


def _extract_ufo(sheet, box, target_w):
    """Crop a UFO sprite from a black-backed sheet and build a clean soft-glow RGBA."""
    from PIL import Image
    x0, y0, x1, y1 = box
    crop = sheet[y0:y1, x0:x1]
    h, w, _ = crop.shape
    tw = max(8, int(round(target_w)))
    th = max(8, int(round(h * tw / w)))
    im = Image.fromarray((np.clip(crop, 0, 1) * 255).astype(np.uint8))
    im = im.resize((tw, th), Image.Resampling.LANCZOS)
    rgb = np.asarray(im, dtype=np.float32) / 255.0
    # Smooth alpha from luminance: opaque on ship body, soft additive halo on glow, 0 on black
    lum = rgb.max(axis=2)
    alpha = smoothstep(0.05, 0.34, lum)
    # Premultiplied-style color lift on edges so dark halo never creates a black ring
    glow = np.clip((lum - 0.03) / 0.25, 0.0, 1.0) * (1.0 - alpha)
    return rgb, alpha, glow


def _composite_sprite(img, cx, cy, rgb, alpha, glow, brightness=1.0, glow_boost=0.55):
    """Alpha-blend a sprite plus additive neon aura centered at (cx, cy) on img."""
    H_i, W_i, _ = img.shape
    sh, sw, _ = rgb.shape
    x0 = int(round(cx - sw * 0.5))
    y0 = int(round(cy - sh * 0.5))
    sx0, sy0 = max(0, -x0), max(0, -y0)
    dx0, dy0 = max(0, x0), max(0, y0)
    cw = min(sw - sx0, W_i - dx0)
    ch = min(sh - sy0, H_i - dy0)
    if cw <= 0 or ch <= 0:
        return
    dst = img[dy0:dy0 + ch, dx0:dx0 + cw]
    s_rgb = rgb[sy0:sy0 + ch, sx0:sx0 + cw] * brightness
    s_a = alpha[sy0:sy0 + ch, sx0:sx0 + cw, None]
    s_g = glow[sy0:sy0 + ch, sx0:sx0 + cw, None] * glow_boost
    # Blend opaque body + add soft outer neon glow
    img[dy0:dy0 + ch, dx0:dx0 + cw] = dst * (1.0 - s_a) + s_rgb * s_a + s_rgb * s_g


def _glow_at(img, XX_g, YY_g, cx, cy, r, col, amp=1.0):
    H_i, W_i, _ = img.shape
    rx = int(3.0 * r)
    x0, x1 = max(int(cx - rx), 0), min(int(cx + rx) + 1, W_i)
    y0, y1 = max(int(cy - rx), 0), min(int(cy + rx) + 1, H_i)
    if x0 >= x1 or y0 >= y1:
        return
    d2 = (XX_g[y0:y1, x0:x1] - cx) ** 2 + (YY_g[y0:y1, x0:x1] - cy) ** 2
    img[y0:y1, x0:x1] += (amp * np.exp(-d2 / (r * r)))[..., None] * np.asarray(col, np.float32)


def style_armageddon():
    """Anne Spalter 'Happy Apocalypse' inspired fine-art surrealist fireplace:
    lush oil-painted desert cosmos, rotating geometric spiral portal, painted UFOs
    (retro saucer with turquoise tractor beam, diamond crystal ship, angel-winged
    starry saucer), shooting comets, glowing crystals, friendly starry-eyed aliens
    roasting a marshmallow, and lush dancing cosmic-hearth flames. 100% periodic."""
    from PIL import Image

    F = FPS * LOOP_S
    rng = np.random.default_rng(2026)

    # Render at native painting resolution (1376x768) for crisp impasto brushwork -> lanczos 1080p
    bg_im = Image.open(os.path.join(ASSETS, "armageddon_bg.jpg")).convert("RGB")
    AW, AH = bg_im.size
    bg = np.asarray(bg_im, dtype=np.float32) / 255.0

    ufo_sheet = np.asarray(
        Image.open(os.path.join(ASSETS, "armageddon_ufos.jpg")).convert("RGB"),
        dtype=np.float32,
    ) / 255.0
    # 3 cleanly isolated painted spaceships from sheet
    ufo_saucer = _extract_ufo(ufo_sheet, (42, 251, 461, 486), target_w=AW * 0.145)
    ufo_crystal = _extract_ufo(ufo_sheet, (505, 234, 904, 521), target_w=AW * 0.088)
    ufo_winged = _extract_ufo(ufo_sheet, (942, 224, 1337, 487), target_w=AW * 0.112)

    YYa, XXa = np.mgrid[0:AH, 0:AW].astype(np.float32)
    Ua = XXa / AW
    Va = 1.0 - YYa / AH          # 0 at bottom, 1 at top

    # --- 1. Rotating kaleidoscopic spiral portal (upper-right-center) ---
    pcx, pcy = 0.676 * AW, 0.200 * AH
    pr = 0.125 * AH
    py0, py1 = max(0, int(pcy - pr - 4)), min(AH, int(pcy + pr + 5))
    px0, px1 = max(0, int(pcx - pr - 4)), min(AW, int(pcx + pr + 5))
    pdx = XXa[py0:py1, px0:px1] - pcx
    pdy = YYa[py0:py1, px0:px1] - pcy
    pdist = np.sqrt(pdx * pdx + pdy * pdy)
    # Soft circular feather so rotating vortex blends seamlessly into surrounding nebula
    pmask = smoothstep(pr * 1.02, pr * 0.72, pdist)[..., None]
    # Inner bright ring glow
    pring = np.exp(-((pdist - pr * 0.68) / (pr * 0.22)) ** 2)[..., None]

    # --- 2. Multi-layered periodic hearth flames (tailored to exact log hearth) ---
    # Logs sit at u=0.35..0.63 (center 0.49), top edge y_frac~0.68..0.76 (V~0.24..0.32)
    fw, fh = AW // 2, AH // 2    # compute noise at half-res (688x384) -> fast & silky smooth
    YYf, XXf = np.mgrid[0:fh, 0:fw].astype(np.float32)
    Uf = XXf / fw
    Vf = 1.0 - YYf / fh
    # Hearth fuel bed matched to crossed log stack (natural dome profile, centered at u=0.495)
    u_lin = np.linspace(0, 1, fw, dtype=np.float32)
    bed_x = np.zeros(fw, np.float32)
    for c, w, a in [(0.395, 0.040, 0.52), (0.445, 0.048, 0.80), (0.495, 0.056, 0.96),
                    (0.545, 0.048, 0.78), (0.595, 0.038, 0.48)]:
        bed_x += a * np.exp(-((u_lin - c) / w) ** 2)
    bed_f = np.clip(bed_x, 0, 1.02)[None, :]
    # Arched log-pile root contour so flames hug the crossed logs organically (no flat horizontal base)
    root_curve = (0.215 + 0.042 * np.exp(-((u_lin - 0.495) / 0.085) ** 2))[None, :]

    # 3-octave periodic scrolling flame noise textures for rich sculpted tongues
    f_spd = (7, 5, 3)
    f_tex = [
        periodic_noise((7 * F, fw), 4.4, (145, 68), 701),
        periodic_noise((5 * F, fw), 4.1, (85, 38), 702),
        periodic_noise((3 * F, fw), 3.6, (44, 22), 703),
    ]
    f_warp1 = periodic_noise((2 * F, fw), 4.9, (130, 130), 710)
    f_warp2 = periodic_noise((2 * F, fw), 4.9, (130, 130), 711)
    # Second cosmic-wisp sheet (vibrant magenta & turquoise outer licks!)
    c_tex = periodic_noise((5 * F, fw), 4.3, (125, 52), 720)

    # Rich painterly warm fire palette — sculpted amber/gold core (no blown-out flat white!)
    hearth_stops = [
        (0.00, (0, 0, 0)),
        (0.12, (62, 6, 42)),       # deep plum-magenta outer wisp
        (0.28, (190, 26, 42)),     # vibrant coral-crimson
        (0.48, (242, 82, 16)),     # rich fiery tangerine
        (0.68, (255, 152, 28)),    # deep golden amber
        (0.86, (255, 212, 88)),    # warm sunlit gold
        (1.04, (255, 242, 178)),   # soft incandescent cream tip
    ]
    cosmic_wisp_stops = [
        (0.00, (0, 0, 0)),
        (0.24, (0, 0, 0)),
        (0.54, (185, 22, 210)),    # electric magenta-violet
        (0.82, (35, 240, 230)),    # electric turquoise tip
        (1.05, (200, 255, 250)),
    ]

    # Precomputed spatial masks on full frame for dynamic firelight bounce & log occlusion
    # Warm glow radiating from fire onto logs, ember pit, desert floor & aliens
    d_fire = np.sqrt(((Ua - 0.495) * 1.45) ** 2 + ((Va - 0.25) * 1.65) ** 2)
    fire_bounce = np.exp(-(d_fire / 0.42) ** 2) * smoothstep(0.62, 0.22, Va)
    # Extra inner coal-bed glow under the logs
    coal_glow_mask = np.exp(-((Ua - 0.495) / 0.13) ** 2) * np.exp(-((Va - 0.165) / 0.055) ** 2)

    # Periodic drifting sparks rising from the hearth into the cosmic sky
    sparks = [
        (rng.uniform(0.40, 0.59), rng.uniform(0, 1), rng.uniform(0.32, 0.62),
         int(rng.integers(1, 4)), rng.uniform(0.006, 0.020), rng.uniform(2.0, 4.2),
         rng.choice([0, 0, 0, 1, 2]))  # mostly gold, occasional magenta/cyan spark
        for _ in range(42)
    ]
    spark_cols = [
        np.array([1.0, 0.72, 0.22], np.float32),
        np.array([1.0, 0.30, 0.85], np.float32),
        np.array([0.25, 0.96, 1.0], np.float32),
    ]

    # Periodic shooting comets across dark upper-left sky
    comets = [
        (0.48, 0.05, 0.08, 1, 0.38, 0.24, (0.35, 0.95, 1.0)),
        (0.36, 0.02, 0.41, 1, 0.32, 0.20, (1.0, 0.45, 0.90)),
        (0.56, 0.03, 0.68, 2, 0.28, 0.18, (1.0, 0.88, 0.45)),
        (0.25, 0.04, 0.84, 1, 0.24, 0.16, (0.55, 0.95, 0.85)),
    ]

    # Twinkling stars in upper sky
    stars = [
        (rng.uniform(0.03, 0.97) * AW, rng.uniform(0.02, 0.36) * AH,
         rng.uniform(0, 2 * np.pi), int(rng.integers(2, 6)), rng.uniform(1.5, 3.0))
        for _ in range(36)
    ]

    # Antennae, crystals, and marshmallow glow anchors
    antennae = [
        (0.115 * AW, 0.415 * AH, (0.35, 0.95, 1.0), 0.0),
        (0.182 * AW, 0.427 * AH, (0.95, 0.45, 1.0), 0.25),
        (0.888 * AW, 0.385 * AH, (1.0, 0.85, 0.30), 0.5),
        (0.940 * AW, 0.395 * AH, (0.45, 0.95, 0.95), 0.75),
    ]
    crystals = [
        (0.032 * AW, 0.64 * AH, 34.0, (1.0, 0.32, 0.85), 0.1),
        (0.250 * AW, 0.59 * AH, 28.0, (0.20, 0.95, 0.90), 0.4),
        (0.745 * AW, 0.58 * AH, 42.0, (0.75, 0.35, 1.0), 0.7),
        (0.960 * AW, 0.89 * AH, 34.0, (0.30, 0.95, 1.0), 0.2),
    ]
    mallow_xy = (0.345 * AW, 0.635 * AH)

    # Tractor beam rising energy motes
    beam_motes = [
        (rng.uniform(-0.7, 0.7), rng.uniform(0, 1), int(rng.integers(2, 5)))
        for _ in range(14)
    ]

    def frame(f):
        t = f / F
        img = bg.copy()

        # --- A. Rotate & shimmer the kaleidoscopic cosmic portal ---
        ang = 2.0 * np.pi * t * 1.0  # exactly 1 full smooth turn per 20s loop
        ca, sa = np.cos(ang), np.sin(ang)
        sx = np.clip(pcx + pdx * ca - pdy * sa, 0, AW - 2)
        sy = np.clip(pcy + pdx * sa + pdy * ca, 0, AH - 2)
        ix, iy = sx.astype(np.int32), sy.astype(np.int32)
        fx, fy = (sx - ix)[..., None], (sy - iy)[..., None]
        rot = (bg[iy, ix] * (1 - fx) * (1 - fy) +
               bg[iy, ix + 1] * fx * (1 - fy) +
               bg[iy + 1, ix] * (1 - fx) * fy +
               bg[iy + 1, ix + 1] * fx * fy)
        portal_pulse = 0.08 * np.sin(2.0 * np.pi * 2 * t)
        img[py0:py1, px0:px1] = img[py0:py1, px0:px1] * (1.0 - pmask) + rot * pmask
        img[py0:py1, px0:px1] += pring * (0.14 + 0.10 * np.sin(2.0 * np.pi * 3 * t)) * np.array([0.45, 0.85, 1.0], np.float32)
        img[py0:py1, px0:px1] += pmask * max(0.0, portal_pulse) * np.array([0.6, 0.3, 0.9], np.float32)

        # --- B. Twinkling stars ---
        for stx, sty, sph, scyc, sr in stars:
            tw = 0.5 + 0.5 * np.sin(2.0 * np.pi * scyc * t + sph)
            _glow_at(img, XXa, YYa, stx, sty, sr, (0.85, 0.92, 1.0), 0.35 * (tw ** 3))

        # --- C. Shooting comets across upper-left sky ---
        for cx0, cy0, ph, cyc, dx_span, dy_span, col in comets:
            p = (t * cyc + ph) % 1.0
            if p < 0.38:
                u_p = p / 0.38
                env = np.sin(np.pi * u_p) ** 0.7
                for k in range(14):
                    q = u_p - k * 0.016
                    if q < 0:
                        continue
                    mx = (cx0 - dx_span * q) * AW
                    my = (cy0 + dy_span * q) * AH
                    fade = ((1.0 - k / 14.0) ** 1.7) * env
                    _glow_at(img, XXa, YYa, mx, my, 2.2 + 3.2 * fade, col, 0.72 * fade)

        # --- D. Painted UFOs & Shimmering Tractor Beam ---
        # 1) Retro chrome-magenta saucer hovering in a lazy figure-8 over the domed city
        sx_ufo = (0.31 + 0.085 * np.sin(2.0 * np.pi * t)) * AW
        sy_ufo = (0.21 + 0.030 * np.sin(4.0 * np.pi * t)) * AH
        # Tractor beam pulses on smoothly as saucer drifts over the city (u ~ 0.28..0.39)
        beam_strength = smoothstep(0.27, 0.34, sx_ufo / AW) * (0.72 + 0.28 * np.sin(2.0 * np.pi * 4 * t))
        if beam_strength > 0.02:
            btop = sy_ufo + AH * 0.032
            bbot = AH * 0.54
            by0, by1 = max(0, int(btop)), min(AH, int(bbot))
            bx0, bx1 = max(0, int(sx_ufo - AW * 0.09)), min(AW, int(sx_ufo + AW * 0.09))
            if by1 > by0 and bx1 > bx0:
                depth = np.clip((YYa[by0:by1, bx0:bx1] - btop) / (bbot - btop), 0.0, 1.0)
                half_w = AW * (0.016 + 0.056 * depth)
                dx_b = np.abs(XXa[by0:by1, bx0:bx1] - sx_ufo)
                cone = smoothstep(half_w + 6.0, half_w - 6.0, dx_b)
                # Vertical shimmer rings moving gently upward
                rings = 0.62 + 0.38 * np.sin(2.0 * np.pi * (depth * 5.0 + 3.0 * t))
                fade_v = smoothstep(0.0, 0.12, depth) * smoothstep(1.0, 0.65, depth)
                beam_col = np.array([0.22, 0.96, 0.92], np.float32) * (1.0 - 0.35 * depth[..., None]) \
                         + np.array([0.85, 0.35, 1.0], np.float32) * (0.35 * depth[..., None])
                img[by0:by1, bx0:bx1] += (cone * rings * fade_v * beam_strength * 0.52)[..., None] * beam_col
            for moff, mph, mcyc in beam_motes:
                mp = (t * mcyc + mph) % 1.0
                my = bbot - mp * (bbot - btop)
                depth_m = (my - btop) / max(1.0, bbot - btop)
                mx = sx_ufo + moff * AW * (0.014 + 0.045 * depth_m)
                mfade = np.sin(np.pi * mp) * beam_strength
                _glow_at(img, XXa, YYa, mx, my, 3.6, (0.55, 1.0, 0.98), 0.90 * mfade)

        _composite_sprite(img, sx_ufo, sy_ufo, *ufo_saucer, brightness=1.02, glow_boost=0.45)
        # Subtle twinkling neon rim lights under saucer
        for li in range(5):
            lx = sx_ufo + (li - 2) * AW * 0.022
            ly = sy_ufo + AH * 0.008
            lp = 0.5 + 0.5 * np.sin(2.0 * np.pi * (4 * t + li * 0.2))
            lc = (0.3, 1.0, 0.95) if li % 2 == 0 else (1.0, 0.35, 0.85)
            _glow_at(img, XXa, YYa, lx, ly, 4.5, lc, 0.45 * lp)

        # 2) Diamond-faceted crystal spaceship gliding right-to-left across upper-mid sky
        cp = (t + 0.18) % 1.0
        cx_ufo = (1.10 - 1.20 * cp) * AW
        cy_ufo = (0.31 + 0.028 * np.sin(2.0 * np.pi * (2 * t + 0.3))) * AH
        _glow_at(img, XXa, YYa, cx_ufo, cy_ufo, 46.0, (0.45, 0.85, 1.0), 0.18 + 0.08 * np.sin(2 * np.pi * 3 * t))
        _composite_sprite(img, cx_ufo, cy_ufo, *ufo_crystal, brightness=1.05, glow_boost=0.55)

        # 3) Angel-winged starry saucer gliding left-to-right high in the cosmos
        wp = (t + 0.62) % 1.0
        wx_ufo = (-0.10 + 1.20 * wp) * AW
        wy_ufo = (0.11 + 0.026 * np.sin(2.0 * np.pi * (3 * t))) * AH
        # Soft sparkling stardust wake behind the winged ship
        for sk in range(1, 9):
            st_x = wx_ufo - sk * AW * 0.015
            st_y = wy_ufo + 4.0 * np.sin(2.0 * np.pi * (3 * t - sk * 0.06))
            _glow_at(img, XXa, YYa, st_x, st_y, 3.0 + (8 - sk) * 0.4, (1.0, 0.55, 0.95), 0.30 * (1 - sk / 9.0))
        _composite_sprite(img, wx_ufo, wy_ufo, *ufo_winged, brightness=1.04, glow_boost=0.50)

        # --- E. Lush Multi-Layered Hearth Flames ---
        wy = YYf + 2 * f
        wx_n = sample(f_warp1, wy, XXf) * 14.0
        wy_n = sample(f_warp2, wy, XXf) * 13.0
        nf = 0.0
        for tex, spd, amp in zip(f_tex, f_spd, (0.52, 0.31, 0.17)):
            nf = nf + amp * sample(tex, YYf + spd * f + wy_n, XXf + wx_n * (1.0 + 1.9 * Vf))
        nf = np.clip(nf * 0.31 + 0.5, 0.0, 1.0)

        # Rise organically from arched crossed-log contour up ~0.39 of frame height
        rise = np.clip((Vf - root_curve) / 0.39, 0.0, 1.5)
        heat = bed_f * 0.96 - rise + (nf - 0.48) * 1.55 * np.minimum(0.24 + rise, 0.85)
        heat *= smoothstep(root_curve - 0.055, root_curve + 0.045, Vf) * smoothstep(0.08, 0.32, bed_f)
        heat = np.clip(heat, 0.0, 1.08)

        # Subtle cosmic magenta/turquoise flame tips dancing behind main fire
        nc = np.clip(sample(c_tex, YYf + 5 * f + wy_n * 0.8, XXf + wx_n * 1.3) * 0.31 + 0.5, 0.0, 1.0)
        c_rise = np.clip((Vf - (root_curve + 0.02)) / 0.46, 0.0, 1.5)
        cheat = bed_f * 0.86 - c_rise + (nc - 0.5) * 1.62 * np.minimum(0.26 + c_rise, 0.86)
        cheat *= smoothstep(root_curve, root_curve + 0.10, Vf) * smoothstep(0.10, 0.35, bed_f)
        cheat = np.clip(cheat, 0.0, 1.05)

        # Color-map flames and upsample smoothly to painting resolution (AW x AH)
        f_col_half = ramp(heat, hearth_stops) / 255.0
        c_col_half = ramp(cheat, cosmic_wisp_stops) / 255.0 * 0.44
        flame_half = np.clip(f_col_half + c_col_half * (1.0 - smoothstep(0.22, 0.62, heat)[..., None]), 0.0, 1.05)
        flame_im = Image.fromarray((np.clip(flame_half, 0, 1) * 255).astype(np.uint8))
        flame_full = np.asarray(flame_im.resize((AW, AH), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0

        # Dynamic warm firelight bounce onto logs, rocks, sand, and both aliens!
        flicker = float(np.clip(heat.mean() * 16.0, 0.4, 1.25))
        img += (fire_bounce * (0.11 * flicker))[..., None] * np.array([1.0, 0.42, 0.12], np.float32)
        img += (coal_glow_mask * (0.14 + 0.15 * flicker))[..., None] * np.array([1.0, 0.40, 0.07], np.float32)

        # Clean alpha-weighted luminous flame composite (preserves sculpted orange/gold detail!)
        f_lum = np.clip(flame_full.max(axis=2, keepdims=True) * 1.10, 0.0, 1.0)
        img = img * (1.0 - 0.78 * f_lum) + flame_full * (0.96 + 0.10 * (1.0 - f_lum))

        # --- F. Drifting Glowing Sparks & Embers ---
        for sx0, sp0, sp_h, scyc, swob, srad, scol_i in sparks:
            p = (sp0 + t * scyc) % 1.0
            vy = 0.25 + p * sp_h
            vx = sx0 + swob * np.sin(2.0 * np.pi * (t * scyc * 2 + sp0))
            life = np.sin(np.pi * p) ** 1.6
            _glow_at(img, XXa, YYa, vx * AW, (1.0 - vy) * AH, srad, spark_cols[scol_i], 0.95 * life)

        # --- G. Alien Antennae, Marshmallow Toasting Glow, & Shimmering Crystals ---
        for ax, ay, acol, aph in antennae:
            ap = 0.55 + 0.45 * np.sin(2.0 * np.pi * (2 * t + aph))
            _glow_at(img, XXa, YYa, ax, ay, 13.0, acol, 0.55 * ap)
        for crx, cry, crr, crcol, cph in crystals:
            cp_ = 0.5 + 0.5 * np.sin(2.0 * np.pi * (t + cph))
            _glow_at(img, XXa, YYa, crx, cry, crr, crcol, 0.18 * cp_)
        # Marshmallow warm firelight flicker
        _glow_at(img, XXa, YYa, mallow_xy[0], mallow_xy[1], 22.0, (1.0, 0.62, 0.22), 0.20 + 0.16 * flicker)

        return np.clip(img, 0.0, 1.0)

    frame.size = (AW, AH)
    frame.scale = "lanczos"
    return frame


# ---------------------------------------------------------------- armageddon cavern (firebox v2)
def style_armageddon_cavern():
    """TV-in-the-fireplace v2 of Armageddon: dark soot-framed rocky firebox cavern
    opening straight into Anne Spalter's rotating psychedelic spiral portal, painted
    UFOs & turquoise tractor beam, comets, starry-eyed aliens nestled on the dark
    rocky hearth ledges, and lush cosmic-hearth flames."""
    from PIL import Image

    F = FPS * LOOP_S
    rng = np.random.default_rng(2027)

    bg_im = Image.open(os.path.join(ASSETS, "armageddon_v2_bg.jpg")).convert("RGB")
    AW, AH = bg_im.size
    bg = np.asarray(bg_im, dtype=np.float32) / 255.0

    ufo_sheet = np.asarray(
        Image.open(os.path.join(ASSETS, "armageddon_ufos.jpg")).convert("RGB"),
        dtype=np.float32,
    ) / 255.0
    ufo_saucer = _extract_ufo(ufo_sheet, (42, 251, 461, 486), target_w=AW * 0.125)
    ufo_crystal = _extract_ufo(ufo_sheet, (505, 234, 904, 521), target_w=AW * 0.075)
    ufo_winged = _extract_ufo(ufo_sheet, (942, 224, 1337, 487), target_w=AW * 0.095)

    YYa, XXa = np.mgrid[0:AH, 0:AW].astype(np.float32)
    Ua, Va = XXa / AW, 1.0 - YYa / AH

    # Rotating spiral portal in upper-right cosmic opening (u=0.678, y=0.200)
    pcx, pcy = 0.678 * AW, 0.200 * AH
    pr = 0.132 * AH
    py0, py1 = max(0, int(pcy - pr - 4)), min(AH, int(pcy + pr + 5))
    px0, px1 = max(0, int(pcx - pr - 4)), min(AW, int(pcx + pr + 5))
    pdx = XXa[py0:py1, px0:px1] - pcx
    pdy = YYa[py0:py1, px0:px1] - pcy
    pdist = np.sqrt(pdx * pdx + pdy * pdy)
    pmask = smoothstep(pr * 1.02, pr * 0.72, pdist)[..., None]
    pring = np.exp(-((pdist - pr * 0.68) / (pr * 0.22)) ** 2)[..., None]

    # Cavern sky opening mask so UFOs & comets glide cleanly inside the cosmic opening
    sky_mask = (
        smoothstep(0.18, 0.26, Ua) * smoothstep(0.86, 0.78, Ua) *
        smoothstep(0.04, 0.10, 1.0 - Va) * smoothstep(0.56, 0.44, 1.0 - Va)
    )

    fw, fh = AW // 2, AH // 2
    hearth_stops = [
        (0.00, (0, 0, 0)),
        (0.12, (62, 6, 42)),
        (0.28, (190, 26, 42)),
        (0.48, (242, 82, 16)),
        (0.68, (255, 152, 28)),
        (0.86, (255, 212, 88)),
        (1.04, (255, 242, 178)),
    ]
    cosmic_wisp_stops = [
        (0.00, (0, 0, 0)),
        (0.24, (0, 0, 0)),
        (0.54, (185, 22, 210)),
        (0.82, (35, 240, 230)),
        (1.05, (200, 255, 250)),
    ]
    eval_flame = _make_flame_engine(
        fw, fh, F,
        bed_spots=[(0.385, 0.042, 0.56), (0.435, 0.050, 0.84), (0.485, 0.058, 1.00),
                   (0.538, 0.050, 0.82), (0.588, 0.040, 0.54)],
        root_fn=lambda u: 0.205 + 0.045 * np.exp(-((u - 0.485) / 0.088) ** 2),
        height_frac=0.43,
        seed=751,
        speeds=(7, 5, 3),
        warp_amp=14.0,
        stops=hearth_stops,
        wisp_stops=cosmic_wisp_stops,
        wisp_weight=0.42,
    )

    d_fire = np.sqrt(((Ua - 0.485) * 1.40) ** 2 + ((Va - 0.26) * 1.60) ** 2)
    fire_bounce = np.exp(-(d_fire / 0.45) ** 2) * smoothstep(0.66, 0.20, Va)
    coal_glow_mask = np.exp(-((Ua - 0.485) / 0.13) ** 2) * np.exp(-((Va - 0.155) / 0.055) ** 2)

    sparks = [
        (rng.uniform(0.39, 0.58), rng.uniform(0, 1), rng.uniform(0.32, 0.62),
         int(rng.integers(1, 4)), rng.uniform(0.006, 0.020), rng.uniform(2.2, 4.4),
         rng.choice([0, 0, 0, 1, 2]))
        for _ in range(42)
    ]
    spark_cols = [
        np.array([1.0, 0.72, 0.22], np.float32),
        np.array([1.0, 0.30, 0.85], np.float32),
        np.array([0.25, 0.96, 1.0], np.float32),
    ]
    comets = [
        (0.54, 0.08, 0.08, 1, 0.30, 0.20, (0.35, 0.95, 1.0)),
        (0.45, 0.06, 0.44, 1, 0.24, 0.18, (1.0, 0.45, 0.90)),
        (0.60, 0.07, 0.74, 2, 0.25, 0.16, (1.0, 0.88, 0.45)),
    ]
    stars = [
        (rng.uniform(0.22, 0.80) * AW, rng.uniform(0.07, 0.42) * AH,
         rng.uniform(0, 2 * np.pi), int(rng.integers(2, 6)), rng.uniform(1.6, 3.2))
        for _ in range(28)
    ]
    antennae = [
        (0.114 * AW, 0.418 * AH, (0.35, 0.95, 1.0), 0.0),
        (0.180 * AW, 0.427 * AH, (0.95, 0.45, 1.0), 0.25),
        (0.892 * AW, 0.382 * AH, (1.0, 0.85, 0.30), 0.5),
        (0.945 * AW, 0.395 * AH, (0.45, 0.95, 0.95), 0.75),
    ]
    crystals = [
        (0.708 * AW, 0.67 * AH, 26.0, (0.75, 0.35, 1.0), 0.7),
        (0.712 * AW, 0.77 * AH, 22.0, (0.20, 0.95, 0.90), 0.4),
        (0.955 * AW, 0.89 * AH, 36.0, (0.30, 0.95, 1.0), 0.2),
    ]
    mallow_xy = (0.343 * AW, 0.635 * AH)
    beam_motes = [
        (rng.uniform(-0.7, 0.7), rng.uniform(0, 1), int(rng.integers(2, 5)))
        for _ in range(12)
    ]

    def frame(f):
        t = f / F
        img = bg.copy()

        # Rotate kaleidoscopic spiral portal
        ang = 2.0 * np.pi * t * 1.0
        ca, sa = np.cos(ang), np.sin(ang)
        sx = np.clip(pcx + pdx * ca - pdy * sa, 0, AW - 2)
        sy = np.clip(pcy + pdx * sa + pdy * ca, 0, AH - 2)
        ix, iy = sx.astype(np.int32), sy.astype(np.int32)
        fx, fy = (sx - ix)[..., None], (sy - iy)[..., None]
        rot = (bg[iy, ix] * (1 - fx) * (1 - fy) +
               bg[iy, ix + 1] * fx * (1 - fy) +
               bg[iy + 1, ix] * (1 - fx) * fy +
               bg[iy + 1, ix + 1] * fx * fy)
        img[py0:py1, px0:px1] = img[py0:py1, px0:px1] * (1.0 - pmask) + rot * pmask
        img[py0:py1, px0:px1] += pring * (0.14 + 0.10 * np.sin(2.0 * np.pi * 3 * t)) * np.array([0.45, 0.85, 1.0], np.float32)

        for stx, sty, sph, scyc, sr in stars:
            tw = 0.5 + 0.5 * np.sin(2.0 * np.pi * scyc * t + sph)
            _glow_at(img, XXa, YYa, stx, sty, sr, (0.85, 0.92, 1.0), 0.35 * (tw ** 3))

        for cx0, cy0, ph, cyc, dx_span, dy_span, col in comets:
            p = (t * cyc + ph) % 1.0
            if p < 0.38:
                u_p = p / 0.38
                env = np.sin(np.pi * u_p) ** 0.7
                for k in range(12):
                    q = u_p - k * 0.016
                    if q < 0:
                        continue
                    mx = (cx0 - dx_span * q) * AW
                    my = (cy0 + dy_span * q) * AH
                    fade = ((1.0 - k / 12.0) ** 1.7) * env
                    _glow_at(img, XXa, YYa, mx, my, 2.5 + 3.5 * fade, col, 0.70 * fade)

        # Hovering retro saucer inside the dark left-center cosmic cavern opening
        sx_ufo = (0.34 + 0.065 * np.sin(2.0 * np.pi * t)) * AW
        sy_ufo = (0.22 + 0.028 * np.sin(4.0 * np.pi * t)) * AH
        beam_strength = smoothstep(0.30, 0.36, sx_ufo / AW) * (0.72 + 0.28 * np.sin(2.0 * np.pi * 4 * t))
        if beam_strength > 0.02:
            btop = sy_ufo + AH * 0.032
            bbot = AH * 0.54
            by0, by1 = max(0, int(btop)), min(AH, int(bbot))
            bx0, bx1 = max(0, int(sx_ufo - AW * 0.08)), min(AW, int(sx_ufo + AW * 0.08))
            if by1 > by0 and bx1 > bx0:
                depth = np.clip((YYa[by0:by1, bx0:bx1] - btop) / (bbot - btop), 0.0, 1.0)
                half_w = AW * (0.014 + 0.048 * depth)
                dx_b = np.abs(XXa[by0:by1, bx0:bx1] - sx_ufo)
                cone = smoothstep(half_w + 6.0, half_w - 6.0, dx_b)
                rings = 0.62 + 0.38 * np.sin(2.0 * np.pi * (depth * 5.0 + 3.0 * t))
                fade_v = smoothstep(0.0, 0.12, depth) * smoothstep(1.0, 0.65, depth)
                beam_col = np.array([0.22, 0.96, 0.92], np.float32) * (1.0 - 0.35 * depth[..., None]) \
                         + np.array([0.85, 0.35, 1.0], np.float32) * (0.35 * depth[..., None])
                img[by0:by1, bx0:bx1] += (cone * rings * fade_v * beam_strength * 0.48)[..., None] * beam_col
            for moff, mph, mcyc in beam_motes:
                mp = (t * mcyc + mph) % 1.0
                my = bbot - mp * (bbot - btop)
                depth_m = (my - btop) / max(1.0, bbot - btop)
                mx = sx_ufo + moff * AW * (0.012 + 0.040 * depth_m)
                _glow_at(img, XXa, YYa, mx, my, 4.0, (0.55, 1.0, 0.98), 0.85 * np.sin(np.pi * mp) * beam_strength)

        _composite_sprite(img, sx_ufo, sy_ufo, *ufo_saucer, brightness=1.02, glow_boost=0.45)

        # Distant crystal ship gliding right-to-left across the cosmic cavern opening
        cp = (t + 0.22) % 1.0
        if 0.08 < cp < 0.92:
            u_c = (cp - 0.08) / 0.84
            env_c = np.sin(np.pi * u_c) ** 0.5
            cx_ufo = (0.76 - 0.50 * u_c) * AW
            cy_ufo = (0.34 + 0.025 * np.sin(2.0 * np.pi * (2 * t + 0.3))) * AH
            _composite_sprite(img, cx_ufo, cy_ufo, *ufo_crystal, brightness=1.02 * env_c, glow_boost=0.48 * env_c)

        # Winged saucer gliding left-to-right near upper portal
        wp = (t + 0.62) % 1.0
        if 0.12 < wp < 0.88:
            u_w = (wp - 0.12) / 0.76
            env_w = np.sin(np.pi * u_w) ** 0.5
            wx_ufo = (0.24 + 0.52 * u_w) * AW
            wy_ufo = (0.14 + 0.022 * np.sin(2.0 * np.pi * 3 * t)) * AH
            _composite_sprite(img, wx_ufo, wy_ufo, *ufo_winged, brightness=1.02 * env_w, glow_boost=0.45 * env_w)

        # Lush cosmic hearth flames
        heat, f_half = eval_flame(f)
        flame_full = _upsample_rgb(f_half, AW, AH)
        flicker = float(np.clip(heat.mean() * 15.0, 0.45, 1.25))
        img += (fire_bounce * (0.12 * flicker))[..., None] * np.array([1.0, 0.42, 0.12], np.float32)
        img += (coal_glow_mask * (0.16 + 0.15 * flicker))[..., None] * np.array([1.0, 0.40, 0.07], np.float32)

        f_lum = np.clip(flame_full.max(axis=2, keepdims=True) * 1.10, 0.0, 1.0)
        img = img * (1.0 - 0.78 * f_lum) + flame_full * (0.96 + 0.10 * (1.0 - f_lum))

        for sx0, sp0, sp_h, scyc, swob, srad, scol_i in sparks:
            p = (sp0 + t * scyc) % 1.0
            vy = 0.25 + p * sp_h
            vx = sx0 + swob * np.sin(2.0 * np.pi * (t * scyc * 2 + sp0))
            life = np.sin(np.pi * p) ** 1.6
            _glow_at(img, XXa, YYa, vx * AW, (1.0 - vy) * AH, srad, spark_cols[scol_i], 0.95 * life)

        for ax, ay, acol, aph in antennae:
            ap = 0.55 + 0.45 * np.sin(2.0 * np.pi * (2 * t + aph))
            _glow_at(img, XXa, YYa, ax, ay, 16.0, acol, 0.55 * ap)
        for crx, cry, crr, crcol, cph in crystals:
            cp_ = 0.5 + 0.5 * np.sin(2.0 * np.pi * (t + cph))
            _glow_at(img, XXa, YYa, crx, cry, crr, crcol, 0.20 * cp_)
        _glow_at(img, XXa, YYa, mallow_xy[0], mallow_xy[1], 28.0, (1.0, 0.62, 0.22), 0.22 + 0.16 * flicker)

        return np.clip(img, 0.0, 1.0)

    frame.size = (AW, AH)
    frame.scale = "lanczos"
    return frame


VIGNETTE = (1 - 0.35 * (((U - 0.5) * 1.6) ** 2 + ((V - 0.5) * 1.4) ** 2)).astype(np.float32)


# ---------------------------------------------------------------- shared painted-hearth engine
def _make_flame_engine(fw, fh, F, bed_spots, root_fn, height_frac, seed,
                       speeds=(7, 5, 3), warp_amp=13.0, stops=None,
                       wisp_stops=None, wisp_weight=0.0):
    """Reusable 3-octave 100%-periodic sculpted flame field at (fw, fh)."""
    YYf, XXf = np.mgrid[0:fh, 0:fw].astype(np.float32)
    Vf = 1.0 - YYf / fh
    u_lin = np.linspace(0, 1, fw, dtype=np.float32)
    bed_x = np.zeros(fw, np.float32)
    for c, w, a in bed_spots:
        bed_x += a * np.exp(-((u_lin - c) / w) ** 2)
    bed_f = np.clip(bed_x, 0, 1.05)[None, :]
    root_curve = root_fn(u_lin)[None, :].astype(np.float32)

    f_tex = [
        periodic_noise((speeds[0] * F, fw), 4.4, (145, 66), seed),
        periodic_noise((speeds[1] * F, fw), 4.1, (82, 36), seed + 1),
        periodic_noise((speeds[2] * F, fw), 3.6, (42, 20), seed + 2),
    ]
    w1 = periodic_noise((2 * F, fw), 4.9, (128, 128), seed + 10)
    w2 = periodic_noise((2 * F, fw), 4.9, (128, 128), seed + 11)
    wisp_tex = periodic_noise((5 * F, fw), 4.3, (120, 50), seed + 20) if wisp_stops else None

    if stops is None:
        stops = [
            (0.00, (0, 0, 0)),
            (0.12, (65, 10, 2)),
            (0.28, (185, 34, 4)),
            (0.48, (242, 92, 12)),
            (0.68, (255, 162, 28)),
            (0.86, (255, 218, 96)),
            (1.04, (255, 246, 195)),
        ]

    def eval_flame(f, sway_x=0.0):
        wy = YYf + 2 * f
        wx_n = sample(w1, wy, XXf) * warp_amp
        wy_n = sample(w2, wy, XXf) * (warp_amp * 0.92)
        nf = 0.0
        for tex, spd, amp in zip(f_tex, speeds, (0.52, 0.31, 0.17)):
            nf = nf + amp * sample(tex, YYf + spd * f + wy_n, XXf + wx_n * (1.0 + 1.8 * Vf) + sway_x * np.clip(Vf - root_curve, 0, 1))
        nf = np.clip(nf * 0.31 + 0.5, 0.0, 1.0)

        rise = np.clip((Vf - root_curve) / height_frac, 0.0, 1.5)
        heat = bed_f * 0.96 - rise + (nf - 0.48) * 1.55 * np.minimum(0.24 + rise, 0.85)
        heat *= smoothstep(root_curve - 0.055, root_curve + 0.045, Vf) * smoothstep(0.08, 0.32, bed_f)
        heat = np.clip(heat, 0.0, 1.08)

        col = ramp(heat, stops) / 255.0
        if wisp_tex is not None and wisp_stops and wisp_weight > 0:
            nc = np.clip(sample(wisp_tex, YYf + 5 * f + wy_n * 0.8, XXf + wx_n * 1.3) * 0.31 + 0.5, 0.0, 1.0)
            cr = np.clip((Vf - (root_curve + 0.02)) / (height_frac * 1.15), 0.0, 1.5)
            ch = bed_f * 0.86 - cr + (nc - 0.5) * 1.62 * np.minimum(0.26 + cr, 0.86)
            ch *= smoothstep(root_curve, root_curve + 0.09, Vf) * smoothstep(0.10, 0.35, bed_f)
            ch = np.clip(ch, 0.0, 1.05)
            wcol = ramp(ch, wisp_stops) / 255.0 * wisp_weight
            col = np.clip(col + wcol * (1.0 - smoothstep(0.22, 0.62, heat)[..., None]), 0.0, 1.05)
        return heat, col

    return eval_flame


def _load_bg(filename):
    from PIL import Image
    im = Image.open(os.path.join(ASSETS, filename)).convert("RGB")
    arr = np.asarray(im, dtype=np.float32) / 255.0
    return arr, im.size[0], im.size[1]


def _upsample_rgb(arr, AW, AH, nearest=False):
    from PIL import Image
    mode = Image.Resampling.NEAREST if nearest else Image.Resampling.BILINEAR
    im = Image.fromarray((np.clip(arr, 0, 1) * 255).astype(np.uint8))
    return np.asarray(im.resize((AW, AH), mode), dtype=np.float32) / 255.0


# ---------------------------------------------------------------- realistic (straight-on firebox)
def style_realistic():
    """Photorealistic straight-on DSLR brick firebox with charred oak logs,
    breathing glowing coals, natural dancing oak flames, and rising embers."""
    F = FPS * LOOP_S
    rng = np.random.default_rng(101)
    bg, AW, AH = _load_bg("realistic_bg.jpg")
    YYa, XXa = np.mgrid[0:AH, 0:AW].astype(np.float32)
    Ua, Va = XXa / AW, 1.0 - YYa / AH

    fw, fh = AW // 2, AH // 2
    eval_flame = _make_flame_engine(
        fw, fh, F,
        bed_spots=[(0.36, 0.045, 0.58), (0.43, 0.055, 0.88), (0.50, 0.062, 1.00),
                   (0.57, 0.055, 0.86), (0.64, 0.045, 0.54)],
        root_fn=lambda u: 0.30 + 0.075 * np.exp(-((u - 0.50) / 0.11) ** 2),
        height_frac=0.47,
        seed=801,
        speeds=(7, 5, 3),
        warp_amp=14.0,
        stops=[
            (0.00, (0, 0, 0)),
            (0.14, (58, 10, 1)),
            (0.30, (175, 32, 3)),
            (0.50, (238, 86, 8)),
            (0.70, (255, 154, 22)),
            (0.88, (255, 212, 82)),
            (1.05, (255, 244, 185)),
        ],
    )
    # Secondary lower-lick flame peeking right between the front logs
    eval_low = _make_flame_engine(
        fw, fh, F,
        bed_spots=[(0.42, 0.04, 0.72), (0.50, 0.045, 0.90), (0.58, 0.04, 0.70)],
        root_fn=lambda u: np.full_like(u, 0.22),
        height_frac=0.26,
        seed=831,
        speeds=(6, 4, 2),
        warp_amp=10.0,
    )

    # Firelight bounce onto angled firebricks & grate
    d_fire = np.sqrt(((Ua - 0.50) * 1.2) ** 2 + ((Va - 0.42) * 1.4) ** 2)
    bounce = np.exp(-(d_fire / 0.58) ** 2)
    coal_mask = np.exp(-((Ua - 0.50) / 0.16) ** 2) * np.exp(-((Va - 0.16) / 0.07) ** 2)

    sparks = [
        (rng.uniform(0.37, 0.63), rng.uniform(0, 1), rng.uniform(0.35, 0.65),
         int(rng.integers(1, 4)), rng.uniform(0.006, 0.018), rng.uniform(1.8, 3.6))
        for _ in range(38)
    ]

    def frame(f):
        t = f / F
        img = bg.copy()
        heat, f_half = eval_flame(f)
        h_low, l_half = eval_low(f)
        f_comb = np.clip(f_half + l_half * 0.42, 0.0, 1.05)
        flame_full = _upsample_rgb(f_comb, AW, AH)

        flick = float(np.clip(heat.mean() * 14.0, 0.45, 1.25))
        coal_pulse = 0.72 + 0.28 * np.sin(2.0 * np.pi * 2 * t)
        img *= (1.0 + bounce[..., None] * (0.14 * (flick - 0.65)))
        img += (bounce * 0.06 * flick)[..., None] * np.array([1.0, 0.42, 0.10], np.float32)
        img += (coal_mask * (0.20 * coal_pulse + 0.10 * flick))[..., None] * np.array([1.0, 0.34, 0.04], np.float32)

        f_lum = np.clip(flame_full.max(axis=2, keepdims=True) * 1.08, 0.0, 1.0)
        img = img * (1.0 - 0.72 * f_lum) + flame_full * (0.98 + 0.08 * (1.0 - f_lum))

        for sx0, sp0, sph, scyc, swob, srad in sparks:
            p = (sp0 + t * scyc) % 1.0
            vy = 0.28 + p * sph
            vx = sx0 + swob * np.sin(2.0 * np.pi * (t * scyc * 2 + sp0))
            life = np.sin(np.pi * p) ** 1.6
            _glow_at(img, XXa, YYa, vx * AW, (1.0 - vy) * AH, srad, (1.0, 0.68, 0.18), 0.90 * life)

        return np.clip(img, 0.0, 1.0)

    frame.size = (AW, AH)
    frame.scale = "lanczos"
    return frame


# ---------------------------------------------------------------- miso & salem
def style_miso_salem():
    """Miso (snowshoe Siamese) and Salem (fluffy black cat) fast asleep on a plush
    sheepskin rug right at the lip of a full-bleed dark soot-stained brick firebox —
    with gentle sleeping breathing, lush oak hearth flames, rising sparks, and warm
    firelight dancing on their fur."""
    F = FPS * LOOP_S
    rng = np.random.default_rng(202)
    bg, AW, AH = _load_bg("miso_salem_bg.jpg")
    YYa, XXa = np.mgrid[0:AH, 0:AW].astype(np.float32)
    Ua, Va = XXa / AW, 1.0 - YYa / AH

    # Full-bleed firebox cavity above the sleeping cats (u=0.31..0.69, y=0.01..0.52)
    box_mask = (
        smoothstep(0.28, 0.34, Ua) * smoothstep(0.72, 0.66, Ua) *
        smoothstep(0.00, 0.05, 1.0 - Va) * smoothstep(0.54, 0.45, 1.0 - Va)
    )[..., None]

    fw, fh = AW // 2, AH // 2
    eval_flame = _make_flame_engine(
        fw, fh, F,
        bed_spots=[(0.40, 0.038, 0.64), (0.455, 0.046, 0.90), (0.50, 0.052, 1.00),
                   (0.548, 0.046, 0.88), (0.598, 0.036, 0.58)],
        root_fn=lambda u: 0.58 + 0.055 * np.exp(-((u - 0.50) / 0.085) ** 2),
        height_frac=0.31,
        seed=851,
        speeds=(6, 4, 2),
        warp_amp=12.0,
    )

    # Gentle sleeping breathing displacement masks on Miso (left) & Salem (right)
    # Miso curled torso: u=0.28..0.50, y=0.59..0.76
    miso_w = np.exp(-(((Ua - 0.395) / 0.082) ** 2 + (((1.0 - Va) - 0.670) / 0.062) ** 2))
    # Salem fluffy torso: u=0.52..0.82, y=0.59..0.77
    salem_w = np.exp(-(((Ua - 0.655) / 0.105) ** 2 + (((1.0 - Va) - 0.675) / 0.068) ** 2))

    by0, by1 = int(AH * 0.56), int(AH * 0.84)
    bx0, bx1 = int(AW * 0.22), int(AW * 0.88)
    cat_xx = XXa[by0:by1, bx0:bx1]
    cat_yy = YYa[by0:by1, bx0:bx1]
    cat_mw = miso_w[by0:by1, bx0:bx1]
    cat_sw = salem_w[by0:by1, bx0:bx1]

    # Firelight glow on dark angled firebricks & cat fur rims
    d_fire = np.sqrt(((Ua - 0.50) * 1.25) ** 2 + ((Va - 0.66) * 1.45) ** 2)
    bounce = np.exp(-(d_fire / 0.56) ** 2)
    fur_rim = (
        np.exp(-(((Ua - 0.39) / 0.14) ** 2 + (((1.0 - Va) - 0.61) / 0.06) ** 2)) +
        np.exp(-(((Ua - 0.66) / 0.17) ** 2 + (((1.0 - Va) - 0.60) / 0.06) ** 2))
    )
    coal_mask = np.exp(-((Ua - 0.50) / 0.12) ** 2) * np.exp(-((Va - 0.50) / 0.045) ** 2)

    sparks = [
        (rng.uniform(0.40, 0.60), rng.uniform(0, 1), rng.uniform(0.20, 0.36),
         int(rng.integers(1, 4)), rng.uniform(0.005, 0.014), rng.uniform(2.0, 3.6))
        for _ in range(30)
    ]

    def frame(f):
        t = f / F
        img = bg.copy()

        # Peaceful sleeping breathing (Miso: 5 breaths/20s, Salem: 4 breaths/20s)
        dy_miso = 3.2 * np.sin(2.0 * np.pi * 5 * t)
        dy_salem = 4.0 * np.sin(2.0 * np.pi * 4 * t + 1.1)
        sy = np.clip(cat_yy + cat_mw * dy_miso + cat_sw * dy_salem, 0, AH - 2)
        iy = sy.astype(np.int32)
        fy = (sy - iy)[..., None]
        ix = cat_xx.astype(np.int32)
        img[by0:by1, bx0:bx1] = bg[iy, ix] * (1.0 - fy) + bg[iy + 1, ix] * fy

        heat, f_half = eval_flame(f)
        flame_full = _upsample_rgb(f_half, AW, AH) * box_mask

        flick = float(np.clip(heat.mean() * 18.0, 0.45, 1.25))
        img *= (1.0 + bounce[..., None] * (0.14 * (flick - 0.65)))
        img += (bounce * 0.075 * flick)[..., None] * np.array([1.0, 0.44, 0.10], np.float32)
        img += (fur_rim * 0.11 * flick)[..., None] * np.array([1.0, 0.50, 0.14], np.float32)
        img += (coal_mask * (0.18 + 0.16 * flick))[..., None] * np.array([1.0, 0.36, 0.05], np.float32)

        f_lum = np.clip(flame_full.max(axis=2, keepdims=True) * 1.08, 0.0, 1.0)
        img = img * (1.0 - 0.74 * f_lum) + flame_full * (0.98 + 0.08 * (1.0 - f_lum))

        for sx0, sp0, sph, scyc, swob, srad in sparks:
            p = (sp0 + t * scyc) % 1.0
            vy = 0.62 + p * sph
            vx = sx0 + swob * np.sin(2.0 * np.pi * (t * scyc * 2 + sp0))
            life = np.sin(np.pi * p) ** 1.6
            _glow_at(img, XXa, YYa, vx * AW, (1.0 - vy) * AH, srad, (1.0, 0.70, 0.22), 0.88 * life)

        return np.clip(img, 0.0, 1.0)

    frame.size = (AW, AH)
    frame.scale = "lanczos"
    return frame


# ---------------------------------------------------------------- vaporwave / darkwave
def style_vaporwave():
    """Retro-80s vaporwave/darkwave terrace hearth: neon magenta-cyan plasma flames,
    pulsing sliced sunset sun, shimmering synthwave ocean reflections, neon crystal
    glow, and subtle CRT scanline shimmer."""
    F = FPS * LOOP_S
    rng = np.random.default_rng(1984)
    bg, AW, AH = _load_bg("vaporwave_bg.jpg")
    YYa, XXa = np.mgrid[0:AH, 0:AW].astype(np.float32)
    Ua, Va = XXa / AW, 1.0 - YYa / AH

    fw, fh = AW // 2, AH // 2
    vapor_stops = [
        (0.00, (0, 0, 0)),
        (0.14, (52, 6, 95)),       # deep ultraviolet
        (0.32, (195, 16, 175)),    # electric hot magenta
        (0.54, (255, 58, 168)),    # synthwave hot pink
        (0.74, (75, 220, 255)),    # electric cyan core
        (0.92, (215, 245, 255)),   # incandescent neon white-cyan
        (1.08, (255, 240, 255)),
    ]
    eval_flame = _make_flame_engine(
        fw, fh, F,
        bed_spots=[(0.39, 0.04, 0.62), (0.445, 0.048, 0.88), (0.50, 0.055, 1.00),
                   (0.555, 0.048, 0.88), (0.61, 0.04, 0.62)],
        root_fn=lambda u: 0.175 + 0.045 * np.exp(-((u - 0.50) / 0.09) ** 2),
        height_frac=0.36,
        seed=884,
        speeds=(6, 4, 2),
        warp_amp=12.0,
        stops=vapor_stops,
    )

    # Shimmering synthwave ocean band (restricted strictly to open water u=0.22..0.78!)
    wy0, wy1 = int(AH * 0.41), int(AH * 0.505)
    w_xx = XXa[wy0:wy1, :]
    w_yy = YYa[wy0:wy1, :]
    w_u = Ua[wy0:wy1, :]
    water_mask = smoothstep(0.20, 0.25, w_u) * smoothstep(0.80, 0.75, w_u)

    # Subtle CRT scanline texture (very gentle 4% contrast for authentic retro glow)
    scanlines = (1.0 - 0.045 * ((YYa.astype(np.int32) % 3) == 0).astype(np.float32))[..., None]

    # Neon bounce masks (hearth reflection, marble bust, crystal obelisk, sun halo)
    d_fire = np.sqrt(((Ua - 0.50) * 1.4) ** 2 + ((Va - 0.22) * 1.8) ** 2)
    hearth_glow = np.exp(-(d_fire / 0.42) ** 2)
    bust_glow = np.exp(-(((Ua - 0.105) / 0.09) ** 2 + (((1.0 - Va) - 0.48) / 0.14) ** 2))
    cryst_glow = np.exp(-(((Ua - 0.905) / 0.045) ** 2 + (((1.0 - Va) - 0.72) / 0.09) ** 2))
    sun_halo = np.exp(-(((Ua - 0.50) / 0.16) ** 2 + (((1.0 - Va) - 0.24) / 0.22) ** 2))

    sparks = [
        (rng.uniform(0.38, 0.62), rng.uniform(0, 1), rng.uniform(0.25, 0.50),
         int(rng.integers(1, 4)), rng.uniform(0.005, 0.015), rng.uniform(2.0, 3.8), i % 2)
        for i in range(32)
    ]
    sp_cols = [np.array([0.22, 0.95, 1.0], np.float32), np.array([1.0, 0.28, 0.85], np.float32)]

    stars = [
        (rng.uniform(0.04, 0.96) * AW, rng.uniform(0.02, 0.22) * AH,
         rng.uniform(0, 2 * np.pi), int(rng.integers(2, 5)))
        for _ in range(24)
    ]

    def frame(f):
        t = f / F
        img = bg.copy()

        # Shimmering synthwave water ripples (strictly inside ocean, marble bust & pillars stay razor straight)
        wave = water_mask * (4.2 * np.sin(2.0 * np.pi * (w_yy / 14.0 - 3.0 * t) + w_xx / 95.0))
        sx = np.clip(w_xx + wave, 0, AW - 2)
        ix = sx.astype(np.int32)
        fx = (sx - ix)[..., None]
        iy = w_yy.astype(np.int32)
        img[wy0:wy1, :] = bg[iy, ix] * (1.0 - fx) + bg[iy, ix + 1] * fx

        # Twinkling stars & gentle sun breathing glow
        for stx, sty, sph, scyc in stars:
            tw = 0.5 + 0.5 * np.sin(2.0 * np.pi * scyc * t + sph)
            _glow_at(img, XXa, YYa, stx, sty, 2.2, (0.95, 0.82, 1.0), 0.45 * (tw ** 3))
        sun_p = 0.5 + 0.5 * np.sin(2.0 * np.pi * 2 * t)
        img += (sun_halo * (0.06 + 0.06 * sun_p))[..., None] * np.array([1.0, 0.35, 0.72], np.float32)

        # Neon plasma flames
        heat, f_half = eval_flame(f)
        flame_full = _upsample_rgb(f_half, AW, AH)
        flick = float(np.clip(heat.mean() * 16.0, 0.45, 1.25))

        img += (hearth_glow * 0.13 * flick)[..., None] * np.array([0.85, 0.22, 1.0], np.float32)
        img += (bust_glow * 0.08 * flick)[..., None] * np.array([0.30, 0.85, 1.0], np.float32)
        cp = 0.5 + 0.5 * np.sin(2.0 * np.pi * 3 * t)
        img += (cryst_glow * (0.14 + 0.12 * cp))[..., None] * np.array([1.0, 0.25, 0.90], np.float32)

        f_lum = np.clip(flame_full.max(axis=2, keepdims=True) * 1.12, 0.0, 1.0)
        img = img * (1.0 - 0.76 * f_lum) + flame_full * (0.98 + 0.10 * (1.0 - f_lum))

        for sx0, sp0, sph, scyc, swob, srad, ci in sparks:
            p = (sp0 + t * scyc) % 1.0
            vy = 0.22 + p * sph
            vx = sx0 + swob * np.sin(2.0 * np.pi * (t * scyc * 2 + sp0))
            life = np.sin(np.pi * p) ** 1.5
            _glow_at(img, XXa, YYa, vx * AW, (1.0 - vy) * AH, srad, sp_cols[ci], 0.92 * life)

        return np.clip(img * scanlines, 0.0, 1.0)

    frame.size = (AW, AH)
    frame.scale = "lanczos"
    return frame


# ---------------------------------------------------------------- vaporwave firebox (v2)
def style_vaporwave_hearth():
    """TV-in-the-fireplace v2 of Vaporwave: matte-black obsidian grid firebox walls
    melting into the real hearth, neon chrome grate with magenta-cyan embers, electric
    plasma flames, pulsing sliced sunset sun, and shimmering neon ocean horizon."""
    F = FPS * LOOP_S
    rng = np.random.default_rng(1986)
    bg, AW, AH = _load_bg("vaporwave_v2_bg.jpg")
    YYa, XXa = np.mgrid[0:AH, 0:AW].astype(np.float32)
    Ua, Va = XXa / AW, 1.0 - YYa / AH

    fw, fh = AW // 2, AH // 2
    vapor_stops = [
        (0.00, (0, 0, 0)),
        (0.14, (52, 6, 95)),
        (0.32, (195, 16, 175)),
        (0.54, (255, 58, 168)),
        (0.74, (75, 220, 255)),
        (0.92, (215, 245, 255)),
        (1.08, (255, 240, 255)),
    ]
    eval_flame = _make_flame_engine(
        fw, fh, F,
        bed_spots=[(0.39, 0.042, 0.62), (0.445, 0.050, 0.90), (0.50, 0.056, 1.00),
                   (0.555, 0.050, 0.90), (0.61, 0.042, 0.62)],
        root_fn=lambda u: 0.235 + 0.038 * np.exp(-((u - 0.50) / 0.09) ** 2),
        height_frac=0.35,
        seed=889,
        speeds=(6, 4, 2),
        warp_amp=13.0,
        stops=vapor_stops,
    )

    # Shimmering neon grid reflection band strictly inside the back glass window (u=0.29..0.71, y=0.50..0.72)
    wy0, wy1 = int(AH * 0.50), int(AH * 0.66)
    w_xx = XXa[wy0:wy1, :]
    w_yy = YYa[wy0:wy1, :]
    w_u = Ua[wy0:wy1, :]
    water_mask = smoothstep(0.28, 0.31, w_u) * smoothstep(0.72, 0.69, w_u)

    scanlines = (1.0 - 0.04 * ((YYa.astype(np.int32) % 3) == 0).astype(np.float32))[..., None]
    d_fire = np.sqrt(((Ua - 0.50) * 1.25) ** 2 + ((Va - 0.30) * 1.65) ** 2)
    hearth_glow = np.exp(-(d_fire / 0.45) ** 2)
    floor_refl = np.exp(-((Ua - 0.50) / 0.16) ** 2) * np.exp(-(((1.0 - Va) - 0.87) / 0.07) ** 2)
    sun_halo = np.exp(-(((Ua - 0.50) / 0.14) ** 2 + (((1.0 - Va) - 0.41) / 0.16) ** 2))

    sparks = [
        (rng.uniform(0.38, 0.62), rng.uniform(0, 1), rng.uniform(0.26, 0.52),
         int(rng.integers(1, 4)), rng.uniform(0.005, 0.015), rng.uniform(2.2, 4.0), i % 2)
        for i in range(34)
    ]
    sp_cols = [np.array([0.22, 0.95, 1.0], np.float32), np.array([1.0, 0.28, 0.85], np.float32)]

    def frame(f):
        t = f / F
        img = bg.copy()

        wave = water_mask * (3.5 * np.sin(2.0 * np.pi * (w_yy / 14.0 - 3.0 * t) + w_xx / 110.0))
        sx = np.clip(w_xx + wave, 0, AW - 2)
        ix = sx.astype(np.int32)
        fx = (sx - ix)[..., None]
        iy = w_yy.astype(np.int32)
        img[wy0:wy1, :] = bg[iy, ix] * (1.0 - fx) + bg[iy, ix + 1] * fx

        sun_p = 0.5 + 0.5 * np.sin(2.0 * np.pi * 2 * t)
        img += (sun_halo * (0.06 + 0.07 * sun_p))[..., None] * np.array([1.0, 0.35, 0.72], np.float32)

        heat, f_half = eval_flame(f)
        flame_full = _upsample_rgb(f_half, AW, AH)
        flick = float(np.clip(heat.mean() * 15.0, 0.45, 1.25))

        img += (hearth_glow * 0.12 * flick)[..., None] * np.array([0.85, 0.22, 1.0], np.float32)
        img += (floor_refl * (0.14 * flick))[..., None] * np.array([0.75, 0.30, 1.0], np.float32)

        f_lum = np.clip(flame_full.max(axis=2, keepdims=True) * 1.12, 0.0, 1.0)
        img = img * (1.0 - 0.76 * f_lum) + flame_full * (0.98 + 0.10 * (1.0 - f_lum))

        for sx0, sp0, sph, scyc, swob, srad, ci in sparks:
            p = (sp0 + t * scyc) % 1.0
            vy = 0.26 + p * sph
            vx = sx0 + swob * np.sin(2.0 * np.pi * (t * scyc * 2 + sp0))
            life = np.sin(np.pi * p) ** 1.5
            _glow_at(img, XXa, YYa, vx * AW, (1.0 - vy) * AH, srad, sp_cols[ci], 0.92 * life)

        return np.clip(img * scanlines, 0.0, 1.0)

    frame.size = (AW, AH)
    frame.scale = "lanczos"
    return frame


# ---------------------------------------------------------------- 16-bit RPG tavern (full-bleed SNES stone firebox)
def style_rpg():
    """Full-bleed 16-bit SNES RPG medieval stone firebox (240x135 -> exact 8x integer
    nearest-neighbor scale to 1920x1080): angled dark soot-stained cobblestone firebox
    walls, hanging pixel cast-iron cauldron with rising pixel steam, wrought-iron grate
    & charred pixel oak logs, sleeping pixel tabby cat on the warm hearthstone corner,
    bold 6-color stepped SNES flames, and crisp 1-pixel rising sparks."""
    from PIL import Image
    PW, PH = 240, 135
    F = FPS * LOOP_S
    rng = np.random.default_rng(1995)
    YYp, XXp = np.mgrid[0:PH, 0:PW].astype(np.float32)
    Up, Vp = XXp / PW, 1.0 - YYp / PH

    # --- 1. Full-bleed angled medieval stone firebox (SNES 16-bit dithered stone blocks) ---
    stone_id = np.zeros((PH, PW), np.int32)
    is_mortar = np.zeros((PH, PW), dtype=bool)
    is_hi = np.zeros((PH, PW), dtype=bool)
    is_floor = YYp >= 112
    # Angled side walls taper inward from x=0..46 (left) and x=194..240 (right)
    wall_l = 44 - ((112 - np.minimum(YYp, 112)) * 0.10)
    wall_r = 196 + ((112 - np.minimum(YYp, 112)) * 0.10)
    is_side_l = (XXp < wall_l) & (~is_floor)
    is_side_r = (XXp >= wall_r) & (~is_floor)

    # Back cobblestone wall: 9px tall x 18px wide staggered stone blocks with beveled top highlights
    for y in range(112):
        row = y // 9
        by = y % 9
        for x in range(int(wall_l[y, 0]), int(wall_r[y, 0])):
            off = (row % 2) * 9
            bx = (x + off) % 18
            if bx == 0 or by == 0:
                is_mortar[y, x] = True
            else:
                if by == 1 or bx == 1:
                    is_hi[y, x] = True
                stone_id[y, x] = (((x + off) // 18) * 7 + row * 13) % 4

    # Angled left/right medieval stone walls with perspective slope
    for y in range(112):
        wl = int(wall_l[y, 0])
        wr = int(wall_r[y, 0])
        for x in range(wl):
            sy = y + (wl - x) // 3
            row = sy // 10
            bx = (x + (row % 2) * 7) % 14
            by = sy % 10
            if bx == 0 or by == 0:
                is_mortar[y, x] = True
            else:
                if by == 1:
                    is_hi[y, x] = True
                stone_id[y, x] = ((x // 14) * 5 + row * 11) % 4
        for x in range(wr, PW):
            dx = x - wr
            sy = y + dx // 3
            row = sy // 10
            bx = (dx + (row % 2) * 7) % 14
            by = sy % 10
            if bx == 0 or by == 0:
                is_mortar[y, x] = True
            else:
                if by == 1:
                    is_hi[y, x] = True
                stone_id[y, x] = ((dx // 14) * 5 + row * 11) % 4

    # Bayer 2x2 dither matrix for authentic 16-bit SNES lighting falloff
    bayer = ((((YYp.astype(np.int32) & 1) << 1) | (XXp.astype(np.int32) & 1)) / 4.0 - 0.375) * 0.10

    # Deep soot darkening at top/outer edges so it blends seamlessly into a real fireplace
    d_fire = np.sqrt(((XXp - 120.0) / 86.0) ** 2 + ((YYp - 86.0) / 62.0) ** 2)
    soot = np.clip(1.0 - 0.85 * np.exp(-(((XXp - 120.0) / 64.0) ** 2 + ((YYp - 12.0) / 34.0) ** 2)), 0.14, 1.0)
    edge_vig = np.clip(1.0 - 0.55 * (((XXp - 120.0) / 120.0) ** 4), 0.35, 1.0)

    stone_pal = np.array([
        [0.04, 0.03, 0.03],   # 0: deep pitch soot
        [0.08, 0.06, 0.05],   # 1: dark soot stone
        [0.14, 0.09, 0.07],   # 2: shadowed warm stone
        [0.22, 0.13, 0.08],   # 3: warm brown dungeon stone
        [0.32, 0.18, 0.10],   # 4: firelit tavern stone
        [0.44, 0.25, 0.12],   # 5: warm amber highlight stone
        [0.56, 0.34, 0.16],   # 6: bright edge highlight
    ], np.float32)
    mortar_col = np.array([0.03, 0.02, 0.02], np.float32)
    floor_pal = np.array([
        [0.07, 0.05, 0.04],
        [0.14, 0.09, 0.06],
        [0.22, 0.14, 0.09],
        [0.31, 0.20, 0.12],
    ], np.float32)
    floor_mortar = ((XXp.astype(np.int32) % 22) == 0) | ((YYp.astype(np.int32) % 8) == 0)
    floor_var = rng.integers(0, 2, size=(PH, PW))

    # --- 2. Pixel wrought-iron cauldron & crane arm on left firebox wall ---
    caul_mask = np.zeros((PH, PW), dtype=bool)
    caul_hi = np.zeros((PH, PW), dtype=bool)
    # Iron bracket & crane arm (x=22..58, y=42..60)
    caul_mask[44:66, 22:25] = True
    caul_mask[46:49, 24:60] = True
    caul_hi[46, 25:59] = True
    # Diagonal brace & hanging chain
    for k in range(14):
        caul_mask[60 - k:62 - k, 24 + k:26 + k] = True
    caul_mask[49:62, 52:54] = True
    # Rounded iron pot body centered at (53, 72), rx=12, ry=10
    cd = ((XXp - 53.0) / 12.0) ** 2 + ((YYp - 73.0) / 10.0) ** 2
    pot = (cd <= 1.0) & (YYp >= 64)
    caul_mask |= pot
    caul_mask[62:65, 43:64] = True  # rim
    caul_hi[63, 44:63] = True
    caul_hi |= pot & (XXp >= 58) & (XXp <= 63) & (YYp >= 66) & (YYp <= 79)  # warm firelight rim on pot!

    # --- 3. Chunky 16-bit oak logs + wrought-iron grate ---
    log_mask = np.zeros((PH, PW), dtype=bool)
    log_rgb = np.zeros((PH, PW, 3), np.float32)
    log_crack = np.zeros((PH, PW), dtype=bool)

    c_dk = np.array([0.07, 0.04, 0.03], np.float32)
    c_md = np.array([0.16, 0.09, 0.05], np.float32)
    c_hi = np.array([0.28, 0.16, 0.08], np.float32)
    c_cut = np.array([0.46, 0.27, 0.12], np.float32)

    def draw_log(ax, ay, bx, by, r, seed_l):
        lrng = np.random.default_rng(seed_l)
        vx, vy = bx - ax, by - ay
        l2 = vx * vx + vy * vy + 1e-6
        tp = np.clip(((XXp - ax) * vx + (YYp - ay) * vy) / l2, 0.0, 1.0)
        px, py = ax + tp * vx, ay + tp * vy
        dist = np.sqrt((XXp - px) ** 2 + (YYp - py) ** 2)
        inside = dist <= r
        ny = (YYp - py) / max(r, 0.5)
        tex = lrng.random((PH, PW))
        col = np.where(ny[..., None] < -0.25, c_hi, np.where(ny[..., None] < 0.35, c_md, c_dk))
        is_end = (tp < 0.12) | (tp > 0.88)
        col = np.where(is_end[..., None] & (dist[..., None] < r * 0.85), c_cut, col)
        log_mask[inside] = True
        log_rgb[inside] = col[inside]
        log_crack[inside & (tex > 0.90) & (ny > 0.15)] = True

    draw_log(84, 88, 114, 72, 7.2, 21)
    draw_log(116, 86, 138, 68, 7.6, 22)
    draw_log(134, 82, 166, 92, 6.8, 23)
    draw_log(74, 98, 116, 95, 7.8, 24)
    draw_log(124, 96, 168, 100, 7.8, 25)

    # Wrought-iron grate
    grate_mask = np.zeros((PH, PW), dtype=bool)
    grate_hi = np.zeros((PH, PW), dtype=bool)
    grate_mask[106:110, 62:178] = True
    grate_hi[106, 63:177] = True
    for dy in range(10):
        grate_mask[109 + dy, max(0, 62 - dy):max(0, 66 - dy)] = True
        grate_mask[109 + dy, min(PW - 4, 174 + dy):min(PW, 178 + dy)] = True
    for tx in (64, 80, 96, 112, 128, 144, 160, 174):
        top_t = 96 if tx in (64, 174) else 99
        grate_mask[top_t:110, tx:tx + 3] = True
        grate_hi[top_t:108, tx] = True

    # Coal bed under grate
    coal_pts = []
    for y in range(109, 120):
        span = 46 - (y - 109) * 3
        for x in range(120 - span, 120 + span, 2):
            if rng.random() < 0.72:
                coal_pts.append((x, y, rng.uniform(0, 2 * np.pi), int(rng.integers(1, 4)), rng.uniform(0.35, 1.0)))

    # --- 4. Extract cute sleeping pixel tabby cat from original rpg_bg.jpg & place on warm bottom-right hearthstone! ---
    src_rpg = Image.open(os.path.join(ASSETS, "rpg_bg.jpg")).convert("RGB")
    sw_r, sh_r = src_rpg.size
    cat_crop = src_rpg.crop((int(sw_r * 0.592), int(sh_r * 0.835), int(sw_r * 0.715), int(sh_r * 0.955)))
    cw, ch = 46, 26
    cat_rgb = np.asarray(cat_crop.resize((cw, ch), Image.Resampling.NEAREST), dtype=np.float32) / 255.0
    # Warm orange/black pixel cat sits on dark red rug; keep cat silhouette cleanly via warm-orange/outline luminance mask
    r_c, g_c, b_c = cat_rgb[..., 0], cat_rgb[..., 1], cat_rgb[..., 2]
    is_rug = (r_c > 0.25) & (g_c < 0.14) & (b_c < 0.14)
    cy_grid, cx_grid = np.mgrid[0:ch, 0:cw].astype(np.float32)
    cat_ell = (((cx_grid - cw * 0.50) / (cw * 0.46)) ** 2 + ((cy_grid - ch * 0.56) / (ch * 0.44)) ** 2) <= 1.0
    cat_mask = cat_ell & (~is_rug)
    cat_dx, cat_dy = 184, 105

    # --- 5. Bold 6-color stepped SNES pixel flames ---
    eval_flame = _make_flame_engine(
        PW, PH, F,
        bed_spots=[(0.36, 0.042, 0.62), (0.43, 0.052, 0.90), (0.50, 0.060, 1.02),
                   (0.57, 0.052, 0.88), (0.64, 0.042, 0.60)],
        root_fn=lambda u: 0.24 + 0.065 * np.exp(-((u - 0.50) / 0.12) ** 2),
        height_frac=0.54,
        seed=1996,
        speeds=(5, 3, 2),
        warp_amp=5.2,
    )
    eval_low = _make_flame_engine(
        PW, PH, F,
        bed_spots=[(0.41, 0.04, 0.75), (0.50, 0.05, 0.95), (0.59, 0.04, 0.72)],
        root_fn=lambda u: np.full_like(u, 0.17),
        height_frac=0.24,
        seed=1999,
        speeds=(4, 2, 1),
        warp_amp=3.5,
    )

    fire_pal = np.array([
        [0.46, 0.07, 0.04],
        [0.82, 0.18, 0.05],
        [0.98, 0.44, 0.08],
        [1.00, 0.72, 0.16],
        [1.00, 0.93, 0.48],
        [1.00, 0.99, 0.86],
    ], np.float32)

    sparks = [
        (rng.uniform(82, 158), rng.uniform(0, 1), rng.uniform(30, 76),
         int(rng.integers(1, 4)), rng.uniform(2.0, 5.0))
        for _ in range(28)
    ]

    def frame(f):
        pf = (f // 2) * 2
        t = pf / F
        heat, _ = eval_flame(pf)
        h_low, _ = eval_low(pf)
        flick = float(np.clip(heat.mean() * 10.5, 0.5, 1.3))

        # 1. Dithered 16-bit stone firebox walls & hearth floor
        lit = np.clip((1.12 - d_fire * 0.84) * soot * edge_vig * (0.80 + 0.28 * flick) + stone_id * 0.065 + bayer, 0.0, 1.0)
        s_idx = np.clip((lit * 5.8).astype(np.int32), 0, 5)
        s_idx = np.where(is_hi, np.minimum(s_idx + 1, 6), s_idx)
        img = stone_pal[s_idx]
        img[is_mortar] = mortar_col

        fl_lit = np.clip(((1.05 - np.abs(XXp - 120.0) / 120.0) * 2.4 + floor_var * 0.5 * (0.85 + 0.2 * flick)).astype(np.int32), 0, 3)
        img[is_floor] = floor_pal[fl_lit[is_floor]]
        img[is_floor & floor_mortar] = mortar_col

        # 2. Hanging cast-iron cauldron & rising 16-bit steam pixels
        img[caul_mask] = np.array([0.07, 0.06, 0.07], np.float32)
        img[caul_hi] = np.array([0.42, 0.22, 0.10], np.float32) * (0.8 + 0.35 * flick)
        for sk in range(4):
            sp = (t * 2 + sk * 0.25) % 1.0
            sy_p = int(round(60 - sp * 18))
            sx_p = int(round(53 + 2.5 * np.sin(2.0 * np.pi * (sp * 2 + sk))))
            if 2 <= sy_p < PH - 2 and 2 <= sx_p < PW - 2:
                img[sy_p, sx_p:sx_p + 2] = img[sy_p, sx_p:sx_p + 2] * 0.55 + np.array([0.45, 0.42, 0.40], np.float32) * (0.45 * np.sin(np.pi * sp))

        # 3. Main 16-bit stepped SNES flames
        tier = np.clip((heat * 6.3).astype(np.int32) - 1, -1, 5)
        fmask = tier >= 0
        img[fmask] = fire_pal[tier[fmask]]

        # 4. Chunky pixel logs & glowing cracks
        front_log = log_mask & ((YYp >= 85) | (tier < 2))
        img[front_log] = log_rgb[front_log] * (0.80 + 0.32 * flick)
        crack_pulse = 0.5 + 0.5 * np.sin(2.0 * np.pi * 3 * t)
        img[log_crack & front_log] = fire_pal[3 if crack_pulse > 0.5 else 2]

        # 5. Lower tongues between logs
        low_tier = np.clip((h_low * 5.5).astype(np.int32) - 1, -1, 4)
        low_mask = (low_tier >= 1) & (YYp >= 86) & (YYp <= 112) & (~grate_mask)
        img[low_mask] = fire_pal[low_tier[low_mask]]

        # 6. Glowing pixel coals under grate
        for cx, cy, cph, ccyc, cbase in coal_pts:
            v = cbase * (0.65 + 0.35 * np.sin(2.0 * np.pi * ccyc * t + cph))
            ci = min(4, max(0, int(v * 4.5)))
            img[cy:cy + 2, cx:cx + 2] = fire_pal[ci]

        # 7. Wrought-iron grate
        img[grate_mask] = np.array([0.05, 0.04, 0.04], np.float32)
        img[grate_hi] = np.array([0.30, 0.17, 0.09], np.float32) * (0.8 + 0.35 * flick)

        # 8. Sleeping pixel tabby cat on warm bottom-right hearthstone corner (gentle 1px breath)
        breath_dy = -1 if np.sin(2.0 * np.pi * 4 * t) > 0.35 else 0
        y0c = cat_dy + breath_dy
        patch = img[y0c:y0c + ch, cat_dx:cat_dx + cw]
        lit_cat = np.clip(cat_rgb * (0.82 + 0.22 * flick), 0.0, 1.0)
        patch[cat_mask] = lit_cat[cat_mask]
        img[y0c:y0c + ch, cat_dx:cat_dx + cw] = patch

        # 9. Crisp 1-pixel rising sparks
        for ex0, ep0, eh, ecyc, ewob in sparks:
            ep = (ep0 + t * ecyc) % 1.0
            ey = int(round(88 - ep * eh))
            ex = int(round(ex0 + ewob * np.sin(2.0 * np.pi * (t * ecyc * 2 + ep0))))
            if 4 <= ey <= 92 and 44 <= ex <= 195:
                img[ey, ex] = fire_pal[4 if ep < 0.45 else (2 if ep < 0.8 else 1)]

        return np.clip(img, 0.0, 1.0)

    frame.size = (PW, PH)
    frame.scale = "neighbor"
    return frame


# ---------------------------------------------------------------- hearth sprite (storybook watercolor firebox)
def style_hearth_sprite():
    """Full-bleed hand-painted storybook watercolor stone firebox with a cheeky,
    lively animated fire-sprite: dancing watercolor flames with blue magical heart,
    big expressive blinking & glancing eyes, animated grinning mouth, gentle kettle
    steam, and cozy stone hearth firelight."""
    F = FPS * LOOP_S
    rng = np.random.default_rng(2004)
    bg, AW, AH = _load_bg("hearth_sprite_bg.jpg")
    YYa, XXa = np.mgrid[0:AH, 0:AW].astype(np.float32)
    Ua, Va = XXa / AW, 1.0 - YYa / AH

    # Soft firebox interior mask (u=0.22..0.80, y=0.06..0.82)
    hearth_mask = (
        smoothstep(0.20, 0.26, Ua) * smoothstep(0.82, 0.76, Ua) *
        smoothstep(0.04, 0.10, 1.0 - Va) * smoothstep(0.84, 0.76, 1.0 - Va)
    )[..., None]

    fw, fh = AW // 2, AH // 2
    sprite_stops = [
        (0.00, (0, 0, 0)),
        (0.14, (135, 18, 12)),
        (0.32, (228, 52, 16)),
        (0.54, (255, 128, 22)),
        (0.76, (255, 198, 48)),
        (0.94, (255, 240, 130)),
        (1.08, (255, 252, 215)),
    ]
    eval_flame = _make_flame_engine(
        fw, fh, F,
        bed_spots=[(0.415, 0.044, 0.66), (0.470, 0.052, 0.96), (0.530, 0.052, 0.96), (0.585, 0.044, 0.66)],
        root_fn=lambda u: 0.22 + 0.05 * np.exp(-((u - 0.505) / 0.09) ** 2),
        height_frac=0.47,
        seed=904,
        speeds=(6, 4, 2),
        warp_amp=14.0,
        stops=sprite_stops,
    )

    d_fire = np.sqrt(((Ua - 0.505) * 1.15) ** 2 + ((Va - 0.42) * 1.35) ** 2)
    bounce = np.exp(-(d_fire / 0.58) ** 2)
    coal_mask = np.exp(-((Ua - 0.505) / 0.14) ** 2) * np.exp(-((Va - 0.17) / 0.05) ** 2)

    sparks = [
        (rng.uniform(0.40, 0.61), rng.uniform(0, 1), rng.uniform(0.24, 0.48),
         int(rng.integers(1, 4)), rng.uniform(0.007, 0.020), rng.uniform(2.6, 4.8))
        for _ in range(32)
    ]

    def paint_ellipse(img, cx, cy, rx, ry, col, alpha_mul=1.0):
        x0, x1 = max(0, int(cx - rx - 3)), min(AW, int(cx + rx + 4))
        y0, y1 = max(0, int(cy - ry - 3)), min(AH, int(cy + ry + 4))
        if x0 >= x1 or y0 >= y1:
            return
        d = np.sqrt(((XXa[y0:y1, x0:x1] - cx) / rx) ** 2 + ((YYa[y0:y1, x0:x1] - cy) / ry) ** 2)
        a = smoothstep(1.0 + 1.4 / min(rx, ry), 1.0 - 1.4 / min(rx, ry), d) * alpha_mul
        img[y0:y1, x0:x1] = img[y0:y1, x0:x1] * (1.0 - a[..., None]) + np.asarray(col, np.float32) * a[..., None]

    def frame(f):
        t = f / F
        img = bg.copy()

        sway = np.sin(2.0 * np.pi * 2 * t) * 18.0 + np.sin(2.0 * np.pi * 5 * t) * 6.0
        bob = np.sin(2.0 * np.pi * 4 * t) * 9.0

        heat, f_half = eval_flame(f, sway_x=sway * 0.55)
        flame_full = _upsample_rgb(f_half, AW, AH) * hearth_mask
        flick = float(np.clip(heat.mean() * 14.0, 0.45, 1.25))

        img *= (1.0 + bounce[..., None] * (0.14 * (flick - 0.65)))
        img += (bounce * 0.09 * flick)[..., None] * np.array([1.0, 0.48, 0.14], np.float32)
        img += (coal_mask * (0.18 + 0.14 * flick))[..., None] * np.array([1.0, 0.36, 0.05], np.float32)

        f_lum = np.clip(flame_full.max(axis=2, keepdims=True) * 1.10, 0.0, 1.0)
        img = img * (1.0 - 0.82 * f_lum) + flame_full * (0.98 + 0.06 * (1.0 - f_lum))

        # Big cozy spirit core + magical blue heart inside the firebox!
        cx = 0.505 * AW + sway
        cy = 0.555 * AH + bob
        _glow_at(img, XXa, YYa, cx, cy + 88, 68.0, (0.22, 0.56, 1.0), 0.72 + 0.18 * np.sin(2 * np.pi * 3 * t))
        _glow_at(img, XXa, YYa, cx, cy + 12, 82.0, (1.0, 0.78, 0.20), 0.42)

        # Cheeky animated storybook spirit face (scaled comfortably for full-bleed firebox!)
        look_x = 8.0 * np.sin(2.0 * np.pi * t + 0.4) + 2.8 * np.sin(2.0 * np.pi * 3 * t)
        look_y = 4.2 * np.sin(2.0 * np.pi * 2 * t)
        blink_p = (t * 3.0 + 0.15) % 1.0
        is_blink = blink_p < 0.045
        eye_sep = 40.0
        eye_y = cy - 12.0
        for side in (-1, 1):
            ex = cx + side * eye_sep
            if is_blink:
                paint_ellipse(img, ex, eye_y + 2, 26.0, 5.0, (0.22, 0.06, 0.03), 0.90)
            else:
                paint_ellipse(img, ex, eye_y, 28.0, 31.0, (0.34, 0.09, 0.03), 0.78)
                paint_ellipse(img, ex, eye_y, 24.0, 27.5, (1.0, 0.98, 0.90), 0.96)
                px = ex + look_x
                py = eye_y + look_y
                paint_ellipse(img, px, py, 10.2, 11.4, (0.09, 0.04, 0.05), 0.96)
                paint_ellipse(img, px - 3.8, py - 4.4, 3.8, 3.8, (1.0, 1.0, 1.0), 0.95)

        my0, my1 = max(0, int(cy + 8)), min(AH, int(cy + 84))
        mx0, mx1 = max(0, int(cx - 66)), min(AW, int(cx + 67))
        if my1 > my0 and mx1 > mx0:
            md_x = (XXa[my0:my1, mx0:mx1] - cx) / 50.0
            smile_open = 16.5 + 13.0 * (0.5 + 0.5 * np.sin(2.0 * np.pi * 3 * t))
            y_top = (cy + 26.0) + 7.0 * (1.0 - md_x * md_x)
            y_bot = (cy + 26.0) + (smile_open + 11.0) * np.clip(1.0 - md_x * md_x, 0.0, 1.0)
            ym = YYa[my0:my1, mx0:mx1]
            in_mouth = smoothstep(-2.5, 2.0, ym - y_top) * smoothstep(-2.5, 2.0, y_bot - ym) * smoothstep(1.04, 0.88, np.abs(md_x))
            rim_mouth = smoothstep(-6.0, 1.0, ym - y_top) * smoothstep(-6.0, 1.0, y_bot - ym) * smoothstep(1.12, 0.92, np.abs(md_x))
            tongue = smoothstep(y_bot - smile_open * 0.55, y_bot - 1.5, ym) * in_mouth * smoothstep(0.65, 0.25, np.abs(md_x))
            patch = img[my0:my1, mx0:mx1]
            patch = patch * (1.0 - 0.78 * rim_mouth[..., None]) + np.array([0.32, 0.06, 0.03], np.float32) * (0.78 * rim_mouth[..., None])
            patch = patch * (1.0 - 0.96 * in_mouth[..., None]) + np.array([0.52, 0.08, 0.07], np.float32) * (0.96 * in_mouth[..., None])
            patch = patch * (1.0 - 0.80 * tongue[..., None]) + np.array([0.96, 0.36, 0.26], np.float32) * (0.80 * tongue[..., None])
            img[my0:my1, mx0:mx1] = patch

        for i, (sx0, sp0, sph, scyc, swob, srad) in enumerate(sparks):
            p = (sp0 + t * scyc) % 1.0
            vy = 0.26 + p * sph
            vx = sx0 + swob * np.sin(2.0 * np.pi * (t * scyc * 2 + sp0))
            life = np.sin(np.pi * p) ** 1.5
            col = (0.45, 0.85, 1.0) if i % 6 == 0 else (1.0, 0.78, 0.22)
            _glow_at(img, XXa, YYa, vx * AW, (1.0 - vy) * AH, srad, col, 0.90 * life)

        # Gentle cozy steam puffs rising from the brass kettle spout on the left (u=0.354, y=0.49)
        for k in range(5):
            sp = (t * 2 + k * 0.2) % 1.0
            smx = (0.356 + 0.012 * sp + 0.006 * np.sin(2.0 * np.pi * (sp * 2 + k))) * AW
            smy = (0.485 - sp * 0.14) * AH
            _glow_at(img, XXa, YYa, smx, smy, 12.0 + 10.0 * sp, (0.92, 0.86, 0.78), 0.12 * np.sin(np.pi * sp))

        return np.clip(img, 0.0, 1.0)

    frame.size = (AW, AH)
    frame.scale = "lanczos"
    return frame


# ---------------------------------------------------------------- cyberpunk neon rain
def style_cyberpunk():
    """Cozy rainy cyberpunk loft hearth: linear architectural wood fireplace inside,
    animated neon rain streaks sliding down the panoramic window glass, tiny flying
    spinners gliding through the misty megacity, pulsing holograms, and steaming mug."""
    F = FPS * LOOP_S
    rng = np.random.default_rng(2049)
    bg, AW, AH = _load_bg("cyberpunk_bg.jpg")
    YYa, XXa = np.mgrid[0:AH, 0:AW].astype(np.float32)
    Ua, Va = XXa / AW, 1.0 - YYa / AH

    fw, fh = AW // 2, AH // 2
    # Wide architectural linear hearth (u=0.33..0.67, y=0.75..0.85)
    eval_flame = _make_flame_engine(
        fw, fh, F,
        bed_spots=[(0.36, 0.038, 0.66), (0.425, 0.044, 0.88), (0.50, 0.048, 0.95),
                   (0.575, 0.044, 0.88), (0.64, 0.038, 0.66)],
        root_fn=lambda u: np.full_like(u, 0.175),
        height_frac=0.27,
        seed=949,
        speeds=(6, 4, 2),
        warp_amp=11.0,
    )

    # Window glass bounds: u=0.12..0.88, y=0.0..0.71
    win_x0, win_x1 = int(AW * 0.122), int(AW * 0.878)
    win_y0, win_y1 = 0, int(AH * 0.708)

    # Periodic falling rain drops on the panoramic glass
    drops = [
        (rng.uniform(0.13, 0.87) * AW, rng.uniform(0, 1), int(rng.integers(2, 6)),
         rng.uniform(16, 42), rng.uniform(0.16, 0.42),
         rng.choice([0, 1, 2]))  # cyan, magenta, or warm-white reflection
        for _ in range(75)
    ]
    drop_cols = [
        np.array([0.45, 0.90, 1.0], np.float32),
        np.array([1.0, 0.45, 0.82], np.float32),
        np.array([0.92, 0.94, 1.0], np.float32),
    ]

    # Distant tiny flying spinners (cyberpunk cars gliding across the misty skyline)
    spinners = [
        (0.28, 1, 0.05, +1, (1.0, 0.25, 0.22)),
        (0.37, 2, 0.42, -1, (0.35, 0.95, 1.0)),
        (0.46, 1, 0.71, +1, (1.0, 0.45, 0.25)),
        (0.55, 2, 0.18, -1, (0.45, 0.88, 1.0)),
        (0.22, 1, 0.83, -1, (1.0, 0.32, 0.75)),
    ]

    # Neon sign glow anchors for gentle city pulse
    neons = [
        (0.17 * AW, 0.33 * AH, 68.0, (0.25, 0.90, 1.0), 0.1),
        (0.18 * AW, 0.10 * AH, 50.0, (1.0, 0.30, 0.78), 0.4),
        (0.68 * AW, 0.22 * AH, 62.0, (0.25, 0.95, 1.0), 0.65),
        (0.84 * AW, 0.42 * AH, 72.0, (0.25, 0.95, 1.0), 0.85),
        (0.82 * AW, 0.62 * AH, 68.0, (1.0, 0.38, 0.28), 0.25),
    ]

    d_fire = np.sqrt(((Ua - 0.50) * 1.2) ** 2 + ((Va - 0.20) * 2.1) ** 2)
    bounce = np.exp(-(d_fire / 0.46) ** 2)
    sparks = [
        (rng.uniform(0.35, 0.65), rng.uniform(0, 1), rng.uniform(0.14, 0.28),
         int(rng.integers(1, 4)), rng.uniform(0.004, 0.012), rng.uniform(1.6, 2.8))
        for _ in range(26)
    ]

    def frame(f):
        t = f / F
        img = bg.copy()

        # Distant flying cyberpunk spinners in the rain-fog
        for sy_f, scyc, sph, sdir, scol in spinners:
            p = (t * scyc + sph) % 1.0
            u_pos = 0.12 + (p if sdir > 0 else 1.0 - p) * 0.76
            sx = u_pos * AW
            sy = sy_f * AH
            _glow_at(img, XXa, YYa, sx, sy, 3.8, scol, 0.85)
            # Short light trail
            for k in range(1, 7):
                tx = sx - sdir * k * 5.5
                if win_x0 < tx < win_x1:
                    _glow_at(img, XXa, YYa, tx, sy, 2.2, scol, 0.35 * (1.0 - k / 7.0))

        # Subtle holographic neon city sign breathing
        for nx, ny, nr, ncol, nph in neons:
            np_ = 0.5 + 0.5 * np.sin(2.0 * np.pi * (2 * t + nph))
            _glow_at(img, XXa, YYa, nx, ny, nr, ncol, 0.09 * np_)

        # Animated falling rain streaks on glass
        for dx, dp0, dcyc, dlen, damp, dci in drops:
            p = (dp0 + t * dcyc) % 1.0
            y_head = int(p * (win_y1 + dlen))
            y_a = max(win_y0, y_head - int(dlen))
            y_b = min(win_y1, y_head)
            ix = int(dx)
            if y_b > y_a and win_x0 <= ix < win_x1 - 1:
                grad = np.linspace(0.0, 1.0, y_b - y_a, dtype=np.float32)[:, None] ** 1.5
                col = drop_cols[dci][None, :] * (grad * damp)
                img[y_a:y_b, ix] += col
                img[y_a:y_b, ix + 1] += col * 0.45
                if y_b < win_y1:
                    img[y_b - 1, ix] += drop_cols[dci] * (damp * 1.4)

        # Cozy warm architectural linear fire
        heat, f_half = eval_flame(f)
        flame_full = _upsample_rgb(f_half, AW, AH)
        flick = float(np.clip(heat.mean() * 18.0, 0.45, 1.25))
        img += (bounce * 0.11 * flick)[..., None] * np.array([1.0, 0.46, 0.12], np.float32)

        f_lum = np.clip(flame_full.max(axis=2, keepdims=True) * 1.08, 0.0, 1.0)
        img = img * (1.0 - 0.74 * f_lum) + flame_full * (0.98 + 0.08 * (1.0 - f_lum))

        for sx0, sp0, sph, scyc, swob, srad in sparks:
            p = (sp0 + t * scyc) % 1.0
            vy = 0.22 + p * sph
            vx = sx0 + swob * np.sin(2.0 * np.pi * (t * scyc * 2 + sp0))
            life = np.sin(np.pi * p) ** 1.6
            _glow_at(img, XXa, YYa, vx * AW, (1.0 - vy) * AH, srad, (1.0, 0.68, 0.20), 0.85 * life)

        # Subtle rising steam wisps from the ceramic mug (u=0.915, y=0.67)
        for k in range(5):
            sp = (t * 2 + k * 0.2) % 1.0
            smx = (0.914 + 0.006 * np.sin(2.0 * np.pi * (sp * 2 + k))) * AW
            smy = (0.69 - sp * 0.09) * AH
            _glow_at(img, XXa, YYa, smx, smy, 9.0 + 7.0 * sp, (0.85, 0.88, 0.92), 0.11 * np.sin(np.pi * sp))

        return np.clip(img, 0.0, 1.0)

    frame.size = (AW, AH)
    frame.scale = "lanczos"
    return frame


# ---------------------------------------------------------------- cyberpunk firebox (v2)
def style_cyberpunk_hearth():
    """TV-in-the-fireplace v2 of Neon Rain: zoomed straight inside the dark brushed-steel
    glass-backed cyberpunk firebox (no armchair/lamp/room), moody dark midnight neon skyline
    through the back glass, falling rain streaks, distant flying spinners, and big warm
    architectural flames rising from the glowing hardwood logs."""
    from PIL import Image
    F = FPS * LOOP_S
    rng = np.random.default_rng(2050)

    # Tightly crop inside the window + log firebox (removes armchair, side table, mug, loft walls!)
    im = Image.open(os.path.join(ASSETS, "cyberpunk_bg.jpg")).convert("RGB")
    sw, sh = im.size
    crop = im.crop((int(sw * 0.14), int(sh * 0.08), int(sw * 0.86), int(sh * 0.89)))
    AW, AH = 1376, 774
    bg = np.asarray(crop.resize((AW, AH), Image.Resampling.LANCZOS), dtype=np.float32) / 255.0
    YYa, XXa = np.mgrid[0:AH, 0:AW].astype(np.float32)
    Ua, Va = XXa / AW, 1.0 - YYa / AH

    # Frame outer left/right/top edges as deep matte-black steel firebox walls melting into the real fireplace
    steel_vig = (
        smoothstep(0.02, 0.16, Ua) * smoothstep(0.98, 0.84, Ua) *
        smoothstep(0.00, 0.14, 1.0 - Va)
    )
    # Darken slightly for richer cinematic blacks on the LCD inside the real fireplace
    bg = np.clip((bg ** 1.18) * (0.12 + 0.88 * steel_vig[..., None]), 0.0, 1.0)

    fw, fh = AW // 2, AH // 2
    eval_flame = _make_flame_engine(
        fw, fh, F,
        bed_spots=[(0.27, 0.045, 0.64), (0.37, 0.055, 0.90), (0.50, 0.064, 1.00),
                   (0.63, 0.055, 0.90), (0.73, 0.045, 0.64)],
        root_fn=lambda u: 0.13 + 0.04 * np.exp(-((u - 0.50) / 0.14) ** 2),
        height_frac=0.44,
        seed=955,
        speeds=(6, 4, 2),
        warp_amp=13.0,
    )

    win_x0, win_x1 = int(AW * 0.08), int(AW * 0.92)
    win_y0, win_y1 = int(AH * 0.04), int(AH * 0.77)

    drops = [
        (rng.uniform(0.10, 0.90) * AW, rng.uniform(0, 1), int(rng.integers(2, 6)),
         rng.uniform(18, 46), rng.uniform(0.16, 0.40), rng.choice([0, 1, 2]))
        for _ in range(80)
    ]
    drop_cols = [
        np.array([0.45, 0.90, 1.0], np.float32),
        np.array([1.0, 0.45, 0.82], np.float32),
        np.array([0.92, 0.94, 1.0], np.float32),
    ]
    spinners = [
        (0.24, 1, 0.05, +1, (1.0, 0.25, 0.22)),
        (0.34, 2, 0.42, -1, (0.35, 0.95, 1.0)),
        (0.45, 1, 0.71, +1, (1.0, 0.45, 0.25)),
        (0.54, 2, 0.18, -1, (0.45, 0.88, 1.0)),
    ]
    d_fire = np.sqrt(((Ua - 0.50) * 1.15) ** 2 + ((Va - 0.22) * 1.8) ** 2)
    bounce = np.exp(-(d_fire / 0.52) ** 2)
    sparks = [
        (rng.uniform(0.26, 0.74), rng.uniform(0, 1), rng.uniform(0.20, 0.46),
         int(rng.integers(1, 4)), rng.uniform(0.005, 0.015), rng.uniform(1.8, 3.4))
        for _ in range(34)
    ]

    def frame(f):
        t = f / F
        img = bg.copy()

        for sy_f, scyc, sph, sdir, scol in spinners:
            p = (t * scyc + sph) % 1.0
            u_pos = 0.09 + (p if sdir > 0 else 1.0 - p) * 0.82
            sx, sy = u_pos * AW, sy_f * AH
            _glow_at(img, XXa, YYa, sx, sy, 4.0, scol, 0.85)
            for k in range(1, 7):
                tx = sx - sdir * k * 6.0
                if win_x0 < tx < win_x1:
                    _glow_at(img, XXa, YYa, tx, sy, 2.2, scol, 0.35 * (1.0 - k / 7.0))

        for dx, dp0, dcyc, dlen, damp, dci in drops:
            p = (dp0 + t * dcyc) % 1.0
            y_head = int(p * (win_y1 + dlen))
            y_a, y_b = max(win_y0, y_head - int(dlen)), min(win_y1, y_head)
            ix = int(dx)
            if y_b > y_a and win_x0 <= ix < win_x1 - 1:
                grad = np.linspace(0.0, 1.0, y_b - y_a, dtype=np.float32)[:, None] ** 1.5
                col = drop_cols[dci][None, :] * (grad * damp)
                img[y_a:y_b, ix] += col
                img[y_a:y_b, ix + 1] += col * 0.45

        heat, f_half = eval_flame(f)
        flame_full = _upsample_rgb(f_half, AW, AH)
        flick = float(np.clip(heat.mean() * 14.0, 0.45, 1.25))
        img += (bounce * 0.12 * flick)[..., None] * np.array([1.0, 0.46, 0.12], np.float32)

        f_lum = np.clip(flame_full.max(axis=2, keepdims=True) * 1.08, 0.0, 1.0)
        img = img * (1.0 - 0.76 * f_lum) + flame_full * (0.98 + 0.08 * (1.0 - f_lum))

        for sx0, sp0, sph, scyc, swob, srad in sparks:
            p = (sp0 + t * scyc) % 1.0
            vy = 0.18 + p * sph
            vx = sx0 + swob * np.sin(2.0 * np.pi * (t * scyc * 2 + sp0))
            life = np.sin(np.pi * p) ** 1.6
            _glow_at(img, XXa, YYa, vx * AW, (1.0 - vy) * AH, srad, (1.0, 0.68, 0.20), 0.88 * life)

        return np.clip(img, 0.0, 1.0)

    frame.size = (AW, AH)
    frame.scale = "lanczos"
    return frame


# ---------------------------------------------------------------- fever dream bad-AI firebox
def style_bad_ai():
    """Full-bleed straight-on cursed early-2023 bad-AI firebox: subtly swimming
    optical-flow wobble on the braided challah & marinara spaghetti logs, Dali
    melting pocket watch, marshmallow-to-pepperoni-pizza fork, and uncanny cubbyhole
    hand, with surreal morphing fever-dream flames."""
    F = FPS * LOOP_S
    rng = np.random.default_rng(2023)
    bg, AW, AH = _load_bg("bad_ai_bg.jpg")
    YYa, XXa = np.mgrid[0:AH, 0:AW].astype(np.float32)
    Ua, Va = XXa / AW, 1.0 - YYa / AH

    box_mask = (
        smoothstep(0.28, 0.34, Ua) * smoothstep(0.72, 0.66, Ua) *
        smoothstep(0.05, 0.12, 1.0 - Va) * smoothstep(0.78, 0.70, 1.0 - Va)
    )[..., None]

    fw, fh = AW // 2, AH // 2
    fever_stops = [
        (0.00, (0, 0, 0)),
        (0.14, (75, 18, 65)),
        (0.32, (220, 48, 22)),
        (0.54, (255, 148, 18)),
        (0.76, (215, 255, 85)),
        (0.96, (255, 245, 210)),
        (1.08, (255, 255, 255)),
    ]
    eval_flame = _make_flame_engine(
        fw, fh, F,
        bed_spots=[(0.38, 0.042, 0.64), (0.445, 0.050, 0.90), (0.505, 0.054, 1.00),
                   (0.565, 0.048, 0.86), (0.62, 0.040, 0.60)],
        root_fn=lambda u: 0.31 + 0.055 * np.exp(-((u - 0.50) / 0.09) ** 2) + 0.02 * np.sin((u - 0.36) * 14.0),
        height_frac=0.41,
        seed=2023,
        speeds=(6, 4, 2),
        warp_amp=16.0,
        stops=fever_stops,
    )

    # Localized 2023 bad-AI swimming warp zones (challah/spaghetti, pizza-marshmallow, melting watch, cubby hand)
    warp_zone = (
        1.10 * np.exp(-(((Ua - 0.51) / 0.15) ** 2 + (((1.0 - Va) - 0.69) / 0.12) ** 2)) +
        1.25 * np.exp(-(((Ua - 0.665) / 0.08) ** 2 + (((1.0 - Va) - 0.52) / 0.14) ** 2)) +
        1.00 * np.exp(-(((Ua - 0.19) / 0.075) ** 2 + (((1.0 - Va) - 0.53) / 0.12) ** 2)) +
        0.75 * np.exp(-(((Ua - 0.82) / 0.08) ** 2 + (((1.0 - Va) - 0.50) / 0.11) ** 2))
    )

    d_fire = np.sqrt(((Ua - 0.50) * 1.25) ** 2 + ((Va - 0.44) * 1.45) ** 2)
    bounce = np.exp(-(d_fire / 0.55) ** 2)
    coal_mask = np.exp(-((Ua - 0.50) / 0.16) ** 2) * np.exp(-((Va - 0.14) / 0.05) ** 2)

    sparks = [
        (rng.uniform(0.38, 0.62), rng.uniform(0, 1), rng.uniform(0.24, 0.50),
         int(rng.integers(1, 4)), rng.uniform(0.008, 0.022), rng.uniform(2.2, 4.2))
        for _ in range(28)
    ]

    def frame(f):
        t = f / F

        dx = warp_zone * (6.5 * np.sin(2.0 * np.pi * (2 * t + Ua * 3.0 + Va * 2.0)) +
                          3.0 * np.sin(2.0 * np.pi * (5 * t - Va * 4.0)))
        dy = warp_zone * (5.2 * np.cos(2.0 * np.pi * (2 * t + Ua * 2.5 - Va * 3.0)) +
                          2.4 * np.sin(2.0 * np.pi * (3 * t + Ua * 5.0)))
        sx = np.clip(XXa + dx, 0, AW - 2)
        sy = np.clip(YYa + dy, 0, AH - 2)
        ix, iy = sx.astype(np.int32), sy.astype(np.int32)
        fx, fy = (sx - ix)[..., None], (sy - iy)[..., None]
        img = (bg[iy, ix] * (1 - fx) * (1 - fy) +
               bg[iy, ix + 1] * fx * (1 - fy) +
               bg[iy + 1, ix] * (1 - fx) * fy +
               bg[iy + 1, ix + 1] * fx * fy)

        diff_flick = 1.0 + 0.028 * np.sin(2.0 * np.pi * 13 * t) + 0.018 * np.cos(2.0 * np.pi * 23 * t)
        img *= diff_flick

        heat, f_half = eval_flame(f)
        flame_full = _upsample_rgb(f_half, AW, AH) * box_mask
        flick = float(np.clip(heat.mean() * 15.0, 0.45, 1.25))
        img *= (1.0 + bounce[..., None] * (0.14 * (flick - 0.65)))
        img += (bounce * 0.08 * flick)[..., None] * np.array([1.0, 0.50, 0.14], np.float32)
        img += (coal_mask * (0.18 + 0.14 * flick))[..., None] * np.array([1.0, 0.34, 0.05], np.float32)

        f_lum = np.clip(flame_full.max(axis=2, keepdims=True) * 1.08, 0.0, 1.0)
        img = img * (1.0 - 0.78 * f_lum) + flame_full * (0.98 + 0.08 * (1.0 - f_lum))

        for sx0, sp0, sph, scyc, swob, srad in sparks:
            p = (sp0 + t * scyc) % 1.0
            vy = 0.30 + p * sph
            vx = sx0 + swob * np.sin(2.0 * np.pi * (t * scyc * 2 + sp0))
            life = np.sin(np.pi * p) ** 1.6
            _glow_at(img, XXa, YYa, vx * AW, (1.0 - vy) * AH, srad, (1.0, 0.85, 0.25), 0.88 * life)

        if np.sin(2.0 * np.pi * 3 * t) > 0.78:
            img[..., 0] = np.roll(img[..., 0], 3, axis=1)
            img[..., 2] = np.roll(img[..., 2], -3, axis=1)

        return np.clip(img, 0.0, 1.0)

    frame.size = (AW, AH)
    frame.scale = "lanczos"
    return frame


# ---------------------------------------------------------------- 8-bit chonky pixel firebox (96x54 -> exact 20x integer pixels at 1080p)
def style_arcade():
    """Full-screen straight-on firebox (like Realistic) built entirely out of huge
    chonky 1980-arcade pixels: 96x54 grid scaled with exact 20x integer nearest-neighbor
    to 1920x1080. Angled pixel firebrick walls with quantized firelight, wrought-iron
    pixel grate, stacked oak pixel logs with glowing ember cracks, breathing pixel
    coal bed, bold 6-color stepped flames, and single-pixel rising sparks."""
    PW, PH = 96, 54
    F = FPS * LOOP_S
    rng = np.random.default_rng(1981)
    YYp, XXp = np.mgrid[0:PH, 0:PW].astype(np.float32)
    Up, Vp = XXp / PW, 1.0 - YYp / PH

    # --- 1. Perspective dark soot-stained pixel firebrick firebox (no living room, pure firebox!) ---
    brick_id = np.zeros((PH, PW), np.int32)
    is_mortar = np.zeros((PH, PW), dtype=bool)
    is_floor = YYp >= 46
    is_side_l = (XXp < 18) & (~is_floor)
    is_side_r = (XXp >= 78) & (~is_floor)
    is_back = (~is_side_l) & (~is_side_r) & (~is_floor)

    # Back wall bricks: 4px tall x 8px wide staggered courses
    for y in range(46):
        row = y // 4
        for x in range(18, 78):
            bx = (x - 18 + (row % 2) * 4) % 8
            by = y % 4
            if bx == 0 or by == 0:
                is_mortar[y, x] = True
            else:
                brick_id[y, x] = ((x - 18 + (row % 2) * 4) // 8 + row * 3) % 3

    # Angled side walls: subtle perspective slope downward toward center
    for y in range(46):
        for x in range(18):
            sy = y + (18 - x) // 4
            row = sy // 4
            bx = (x + (row % 2) * 3) % 6
            if bx == 0 or (sy % 4) == 0:
                is_mortar[y, x] = True
            else:
                brick_id[y, x] = (x // 6 + row * 2) % 3
        for x in range(78, PW):
            dx = x - 78
            sy = y + dx // 4
            row = sy // 4
            bx = (dx + (row % 2) * 3) % 6
            if bx == 0 or (sy % 4) == 0:
                is_mortar[y, x] = True
            else:
                brick_id[y, x] = (dx // 6 + row * 2) % 3

    # Soot darkening in upper back arch + radial distance from fire center (u=0.50, y=32)
    d_fire = np.sqrt(((XXp - 48.0) / 36.0) ** 2 + ((YYp - 34.0) / 26.0) ** 2)
    soot = np.clip(1.0 - np.exp(-(((XXp - 48.0) / 24.0) ** 2 + ((YYp - 8.0) / 14.0) ** 2)), 0.20, 1.0)
    side_boost = np.where(is_side_l | is_side_r, 1.28, 1.0)

    # Quantized retro brick palette (dark soot -> warm brick -> firelit amber brick)
    brick_pal = np.array([
        [0.05, 0.03, 0.03],   # 0: pitch soot
        [0.10, 0.05, 0.04],   # 1: dark soot brick
        [0.18, 0.08, 0.05],   # 2: dim warm brick
        [0.29, 0.12, 0.06],   # 3: warm firebrick
        [0.42, 0.18, 0.08],   # 4: lit terracotta brick
        [0.56, 0.26, 0.10],   # 5: bright firelit brick
    ], np.float32)
    mortar_col = np.array([0.04, 0.025, 0.02], np.float32)
    floor_pal = np.array([
        [0.09, 0.07, 0.06],
        [0.16, 0.11, 0.08],
        [0.24, 0.16, 0.10],
    ], np.float32)

    # --- 2. Stacked chonky pixel oak logs + wrought-iron grate ---
    log_mask = np.zeros((PH, PW), dtype=bool)
    log_rgb = np.zeros((PH, PW, 3), np.float32)
    log_crack = np.zeros((PH, PW), dtype=bool)

    c_bark_dk = np.array([0.08, 0.05, 0.04], np.float32)
    c_bark_md = np.array([0.16, 0.10, 0.06], np.float32)
    c_bark_hi = np.array([0.28, 0.17, 0.09], np.float32)
    c_cut = np.array([0.46, 0.27, 0.12], np.float32)
    c_ash = np.array([0.36, 0.31, 0.28], np.float32)

    def draw_log(ax, ay, bx, by, r, seed_l):
        lrng = np.random.default_rng(seed_l)
        vx, vy = bx - ax, by - ay
        l2 = vx * vx + vy * vy + 1e-6
        t_proj = np.clip(((XXp - ax) * vx + (YYp - ay) * vy) / l2, 0.0, 1.0)
        px = ax + t_proj * vx
        py = ay + t_proj * vy
        dist = np.sqrt((XXp - px) ** 2 + (YYp - py) ** 2)
        inside = dist <= r
        # Top-lit cylinder shading + cut ends + charred bark texture
        ny = (YYp - py) / max(r, 0.5)
        tex = lrng.random((PH, PW))
        col = np.where(ny[..., None] < -0.25, c_bark_hi, np.where(ny[..., None] < 0.35, c_bark_md, c_bark_dk))
        # Subtle white-ash charring & split cut ends
        is_end = (t_proj < 0.14) | (t_proj > 0.86)
        col = np.where(is_end[..., None] & (dist[..., None] < r * 0.85), c_cut, col)
        col = np.where((tex > 0.84)[..., None] & (ny > -0.1)[..., None], c_ash, col)
        cracks = inside & (tex > 0.88) & (ny > 0.15)
        log_mask[inside] = True
        log_rgb[inside] = col[inside]
        log_crack[cracks] = True

    # Pyramid of 5 chunky oak logs (back-to-front, matching Realistic composition!)
    draw_log(34, 34, 46, 28, 3.2, 11)   # upper-left angled log
    draw_log(47, 33, 55, 25, 3.5, 12)   # tall center-back peak log
    draw_log(55, 32, 66, 36, 3.0, 13)   # upper-right angled log
    draw_log(28, 39, 46, 38, 3.4, 14)   # front-left thick log
    draw_log(51, 39, 68, 40, 3.4, 15)   # front-right thick log

    # Heavy matte-black wrought-iron grate in front of the logs
    grate_mask = np.zeros((PH, PW), dtype=bool)
    grate_hi = np.zeros((PH, PW), dtype=bool)
    # Main front iron rail (y=43..44, x=21..74)
    grate_mask[43:45, 21:75] = True
    grate_hi[43, 22:74] = True
    # Splayed legs down to hearth floor
    for dy in range(5):
        grate_mask[44 + dy, max(0, 21 - dy):max(0, 23 - dy)] = True
        grate_mask[44 + dy, min(PW - 2, 73 + dy):min(PW, 75 + dy)] = True
    # Vertical iron basket tines (7 tines across the front!)
    for tx in (22, 30, 38, 46, 54, 62, 70, 74):
        top_t = 39 if tx in (22, 74) else 40
        grate_mask[top_t:45, tx:tx + 2] = True
        grate_hi[top_t:44, tx] = True

    # Coal / ash pile pixels underneath the iron grate (y=44..48, x=28..68)
    coal_pts = []
    for y in range(44, 49):
        span = 20 - (y - 44) * 2
        for x in range(48 - span, 48 + span):
            if rng.random() < 0.78:
                coal_pts.append((x, y, rng.uniform(0, 2 * np.pi), int(rng.integers(1, 4)), rng.uniform(0.3, 1.0)))

    # --- 3. Bold 6-color stepped chonky-pixel flame engine ---
    eval_flame = _make_flame_engine(
        PW, PH, F,
        bed_spots=[(0.33, 0.045, 0.62), (0.41, 0.055, 0.90), (0.50, 0.065, 1.05),
                   (0.59, 0.055, 0.88), (0.67, 0.045, 0.60)],
        root_fn=lambda u: 0.22 + 0.065 * np.exp(-((u - 0.50) / 0.13) ** 2),
        height_frac=0.58,
        seed=1982,
        speeds=(5, 3, 2),
        warp_amp=3.2,
    )
    # Secondary lower tongues peeking between the bottom logs & iron tines
    eval_low = _make_flame_engine(
        PW, PH, F,
        bed_spots=[(0.40, 0.04, 0.75), (0.50, 0.05, 0.95), (0.60, 0.04, 0.72)],
        root_fn=lambda u: np.full_like(u, 0.15),
        height_frac=0.28,
        seed=1985,
        speeds=(4, 2, 1),
        warp_amp=2.4,
    )

    fire_pal = np.array([
        [0.45, 0.05, 0.02],   # 0: deep dark crimson edge
        [0.82, 0.15, 0.03],   # 1: bold red-orange
        [0.98, 0.38, 0.04],   # 2: vibrant arcade orange
        [1.00, 0.68, 0.08],   # 3: bright golden amber
        [1.00, 0.92, 0.36],   # 4: sunny yellow
        [1.00, 0.99, 0.86],   # 5: hot cream-white core
    ], np.float32)

    # Single-pixel rising arcade sparks
    sparks = [
        (rng.uniform(30, 66), rng.uniform(0, 1), rng.uniform(14, 34),
         int(rng.integers(1, 4)), rng.uniform(1.0, 3.0))
        for _ in range(22)
    ]

    # Floor stone texture variation
    floor_var = rng.integers(0, 3, size=(PH, PW))
    floor_mortar = ((XXp.astype(np.int32) % 9) == 0) | ((YYp.astype(np.int32) % 4) == 2)

    def frame(f):
        # Authentic 15fps retro arcade pixel step cadence
        pf = (f // 2) * 2
        t = pf / F

        heat, _ = eval_flame(pf)
        h_low, _ = eval_low(pf)
        flick = float(np.clip(heat.mean() * 9.5, 0.5, 1.3))

        # 1. Quantized firelit pixel firebrick walls & hearth floor
        lit = np.clip((1.15 - d_fire * 0.88) * soot * side_boost * (0.78 + 0.30 * flick) + brick_id * 0.09, 0.0, 1.0)
        b_idx = np.clip((lit * 5.6).astype(np.int32), 0, 5)
        img = brick_pal[b_idx]
        img[is_mortar] = mortar_col

        # Hearth floor stones lit warmly near the coals
        fl_lit = np.clip(((1.1 - np.abs(XXp - 48.0) / 48.0) * 1.9 + floor_var * 0.45 * (0.85 + 0.2 * flick)).astype(np.int32), 0, 2)
        img[is_floor] = floor_pal[fl_lit[is_floor]]
        img[is_floor & floor_mortar] = mortar_col

        # 2. Main chonky pixel flames rising behind/above the top logs
        tier = np.clip((heat * 6.3).astype(np.int32) - 1, -1, 5)
        fmask = tier >= 0
        img[fmask] = fire_pal[tier[fmask]]

        # 3. Stacked chonky pixel oak logs (front logs sit crisply in front of back flame root,
        #    while tall flames lick over the upper log edges!)
        front_log = log_mask & ((YYp >= 34) | (tier < 2))
        img[front_log] = log_rgb[front_log] * (0.82 + 0.32 * flick)
        # Glowing ember cracks on the charred logs
        crack_pulse = 0.5 + 0.5 * np.sin(2.0 * np.pi * 3 * t)
        img[log_crack & front_log] = fire_pal[3 if crack_pulse > 0.5 else 2]

        # 4. Lower flame tongues peeking right between the front logs
        low_tier = np.clip((h_low * 5.5).astype(np.int32) - 1, -1, 4)
        low_mask = (low_tier >= 1) & (YYp >= 35) & (YYp <= 45) & (~grate_mask)
        img[low_mask] = fire_pal[low_tier[low_mask]]

        # 5. Breathing glowing pixel coal bed underneath grate
        for cx, cy, cph, ccyc, cbase in coal_pts:
            v = cbase * (0.65 + 0.35 * np.sin(2.0 * np.pi * ccyc * t + cph))
            ci = min(4, max(0, int(v * 4.5)))
            img[cy, cx] = fire_pal[ci]

        # 6. Matte-black wrought-iron pixel grate in front with firelit top edge
        img[grate_mask] = np.array([0.05, 0.04, 0.04], np.float32)
        img[grate_hi] = np.array([0.24, 0.14, 0.09], np.float32) * (0.8 + 0.35 * flick)

        # 7. Crisp single-pixel rising arcade sparks
        for ex0, ep0, eh, ecyc, ewob in sparks:
            ep = (ep0 + t * ecyc) % 1.0
            ey = int(round(36 - ep * eh))
            ex = int(round(ex0 + ewob * np.sin(2.0 * np.pi * (t * ecyc * 2 + ep0))))
            if 2 <= ey <= 38 and 18 <= ex <= 77:
                img[ey, ex] = fire_pal[4 if ep < 0.45 else (2 if ep < 0.8 else 1)]

        return np.clip(img, 0.0, 1.0)

    frame.size = (PW, PH)
    frame.scale = "neighbor"
    return frame


STYLES = {
    "armageddon": ("Armageddon", style_armageddon),
    "armageddon-cavern": ("Armageddon Cavern", style_armageddon_cavern),
    "miso-salem": ("Miso & Salem", style_miso_salem),
    "realistic": ("Realistic", style_realistic),
    "hearth-sprite": ("Hearth Sprite", style_hearth_sprite),
    "vaporwave": ("Vaporwave", style_vaporwave),
    "vaporwave-hearth": ("Vaporwave Firebox", style_vaporwave_hearth),
    "arcade": ("8-Bit Hearth", style_arcade),
    "rpg": ("16-Bit Tavern", style_rpg),
    "cyberpunk": ("Neon Rain", style_cyberpunk),
    "cyberpunk-hearth": ("Neon Rain Firebox", style_cyberpunk_hearth),
    "bad-ai": ("Fever Dream AI", style_bad_ai),
    "classic": ("Classic", style_classic),
    "embers": ("Embers", style_embers),
    "cartoon": ("Cartoon", style_cartoon),
    "pixel": ("Pixel", style_pixel),
}


# ---------------------------------------------------------------- audio
def crackle(path, seconds=LOOP_S, sr=44100, seed=1):
    """Periodic fire crackle: filtered rumble + random pops, as AAC."""
    rng = np.random.default_rng(seed)
    n = seconds * sr
    spec = np.fft.rfft(rng.standard_normal(n))
    fr = np.fft.rfftfreq(n, 1 / sr)
    spec *= 1 / np.sqrt(1 + (fr / 180) ** 2) * (fr > 25)       # warm rumble
    hiss = np.fft.rfft(rng.standard_normal(n)) * ((fr > 1500) & (fr < 7000)) * 0.03
    sig = np.fft.irfft(spec + hiss, n)
    sig /= np.abs(sig).max() + 1e-9
    sig *= 0.18
    t = np.arange(int(0.05 * sr)) / sr
    for _ in range(seconds * 9):
        at = rng.integers(0, n)
        amp = rng.uniform(0.05, 0.6) ** 1.6
        dec = rng.uniform(0.002, 0.012)
        burst = rng.standard_normal(t.size) * np.exp(-t / dec) * amp
        idx = (at + np.arange(t.size)) % n                          # wraps: seamless
        sig[idx] += burst
    for _ in range(seconds * 3):                                   # soft hiss-pops
        at = rng.integers(0, n)
        tt = np.arange(int(0.3 * sr)) / sr
        b = rng.standard_normal(tt.size) * np.exp(-tt / 0.08) * 0.03
        sig[(at + np.arange(tt.size)) % n] += b
    sig = np.clip(sig, -1, 1)
    stereo = np.stack([sig, np.roll(sig, 331)], 1)
    pcm = (stereo * 32767 * 0.8).astype(np.int16)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "s16le", "-ar", str(sr),
                    "-ac", "2", "-i", "-", "-c:a", "aac", "-b:a", "128k", path],
                   input=pcm.tobytes(), check=True)


# ---------------------------------------------------------------- encode
def render(key, seconds=LOOP_S):
    name, make = STYLES[key]
    frame = make()
    gw, gh = getattr(frame, "size", (W, H))
    scale = getattr(frame, "scale", "lanczos")
    os.makedirs(OUT, exist_ok=True)
    mp4 = os.path.join(OUT, f"{key}.mp4")
    audio = os.path.join(OUT, "crackle.m4a")
    if not os.path.exists(audio):
        crackle(audio)
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{gw}x{gh}", "-r", str(FPS), "-i", "-",
           "-i", audio,
           "-vf", f"scale=1920:1080:flags={scale},format=yuv420p",
           "-c:v", "libx264", "-profile:v", "high", "-level", "4.0", "-preset", "slow",
           "-bf", "0", "-g", "30", "-crf", "19", "-maxrate", "9M", "-bufsize", "14M",
           "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
           "-c:a", "copy", "-t", f"{seconds}", "-fps_mode", "cfr", "-movflags", "+faststart", mp4]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for f in range(seconds * FPS):
        img = frame(f)
        p.stdin.write((np.clip(img, 0, 1) * 255).astype(np.uint8).tobytes())
        if f % 60 == 0:
            print(f"  {key} {f}/{seconds * FPS}", flush=True)
    p.stdin.close()
    p.wait()
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "3", "-i", mp4,
                    "-frames:v", "1", "-vf", "scale=480:-2", os.path.join(OUT, f"{key}.jpg")],
                   check=True)
    with open(os.path.join(OUT, f"{key}.txt"), "w") as fh:
        fh.write(name + "\n")
    print("wrote", mp4)


if __name__ == "__main__":
    keys = [sys.argv[1]] if len(sys.argv) > 1 else list(STYLES)
    secs = int(sys.argv[2]) if len(sys.argv) > 2 else LOOP_S
    for k in keys:
        render(k, secs)
