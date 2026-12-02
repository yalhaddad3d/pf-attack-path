# Pathfynder plate comp (v10 route plates): Arnold PNG frames -> the web mp4, finished like film.
#   python pf_plate_comp.py <frames_dir> <reference.png> <out.mp4> [--home 193] [--fps 24]
# Needs numpy, opencv-python, ffmpeg on PATH.
#
#  1 tone lock   the home frame (8 s, frame 193) is cropped to the reference frame (the right 1134 x 791 of the plate)
#                and a per-channel curve is fitted so its tones land on the reference (paper #f2f3ee, the lines' ink).
#                The same curve goes on every frame: the ACES roll-off and the haze stay, the paper is the reference's.
#  2 halation    highlights isolated, blurred wide, tinted red-orange, added back at low opacity (dark lines on the
#                bright paper pick up the warm film glow at their edges)
#  3 vignette    gentle darkening to the corners, plus a little edge softness
#  4 grain       last, per frame, varying with luminance (more in the shadows), slightly coloured
import os
import sys
import glob
import subprocess
import argparse
import numpy as np
import cv2

ap = argparse.ArgumentParser()
ap.add_argument("frames")
ap.add_argument("reference")
ap.add_argument("out")
ap.add_argument("--home", type=int, default=193)
ap.add_argument("--fps", type=int, default=24)
ap.add_argument("--halation", type=float, default=0.07)
ap.add_argument("--grain", type=float, default=0.018)
ap.add_argument("--vignette", type=float, default=0.0)    # the page draws the vignette over plate and live alike
ap.add_argument("--crf", type=int, default=20)
a = ap.parse_args()

files = sorted(glob.glob(os.path.join(a.frames, "*.png")) + glob.glob(os.path.join(a.frames, "*.jpg")))
if not files:
    sys.exit("no frames in " + a.frames)
home = next((f for f in files if f.rstrip(".pngjpg").endswith("%04d" % a.home)), files[min(a.home - 1, len(files) - 1)])
first = cv2.imread(files[0], cv2.IMREAD_COLOR)
H, W = first.shape[:2]

# ---- 1 tone lock against the reference
ref = cv2.imread(a.reference, cv2.IMREAD_COLOR)
if ref.shape[1] == 1145:          # the screenshot with its bezel: the page area is (5, 5) 1134 x 791
    ref = ref[5:796, 5:1139]
hf = cv2.imread(home, cv2.IMREAD_COLOR).astype(np.float32) / 255
x0 = W - int(round(1134 * H / 791.0))          # the reference frame: the right 1134 x 791 of the plate (any aspect)
crop = cv2.resize(hf[:, x0:], (ref.shape[1], ref.shape[0]), interpolation=cv2.INTER_AREA)
r = ref.astype(np.float32) / 255
mask = np.zeros(r.shape[:2], bool)
mask[90:, 420:] = True             # the land (the copy and header on the left are the page's, not the plate's)
qs = np.linspace(0, 1, 257)
LUT = []
for c in range(3):
    src = np.quantile(crop[..., c][mask], qs)
    dst = np.quantile(r[..., c][mask], qs)
    src = np.maximum.accumulate(src + np.arange(len(src)) * 1e-6)
    LUT.append((src, dst))
print("tone lock: paper %s -> %s" % (np.round(np.quantile(crop[mask], .9, axis=0) * 255), np.round(np.quantile(r[mask], .9, axis=0) * 255)))


def tone(img):
    out = np.empty_like(img)
    for c in range(3):
        out[..., c] = np.interp(img[..., c], *LUT[c])
    return out


yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
rad = np.hypot((xx - W / 2) / (W / 2), (yy - H / 2) / (H / 2)) / np.sqrt(2)
vig = 1 - a.vignette * np.clip(rad, 0, 1) ** 2.2
edge = np.clip((rad - 0.55) / 0.45, 0, 1)[..., None] ** 2
TINT = np.array([0.16, 0.38, 1.0], np.float32)          # BGR: red-orange
PAPER_BGR = np.array([238, 243, 242], np.float32) / 255  # #f2f3ee: what the page is, so live <-> render is seamless


def look(img):
    """halation, vignette, edge softness (everything before grain)"""
    lum = img @ np.array([0.0722, 0.7152, 0.2126], np.float32)
    hi = np.clip((lum - 0.72) / 0.28, 0, 1)
    glow = cv2.GaussianBlur(hi, (0, 0), H * 0.012)
    img = img + a.halation * (glow - hi * 0.85)[..., None] * TINT     # the glow spills past the highlights
    soft = cv2.GaussianBlur(img, (0, 0), 1.2)
    return (img * (1 - edge * 0.6) + soft * edge * 0.6) * vig[..., None]


# paper re-balance: after the look, the open paper (upper left of the plate, empty in every frame) must be #f2f3ee again
hl = look(tone(hf)) / vig[..., None]      # balance the paper as it is at the centre; the vignette stays on top
pz = hl[int(H * 0.06):int(H * 0.3), int(W * 0.04):int(W * 0.3)].reshape(-1, 3)
BAL = PAPER_BGR / np.median(pz, 0)
print("paper balance (BGR gains)", np.round(BAL, 4))
rng = np.random.default_rng(1)
tmp = a.out + ".frames"
os.makedirs(tmp, exist_ok=True)
for i, f in enumerate(files):
    img = look(tone(cv2.imread(f, cv2.IMREAD_COLOR).astype(np.float32) / 255)) * BAL   # 2 halation, 3 vignette, paper
    lum = img @ np.array([0.0722, 0.7152, 0.2126], np.float32)
    # ---- 4 grain: more in the shadows, a little chroma
    g = rng.standard_normal((H, W), dtype=np.float32)
    gc = rng.standard_normal((H, W, 3), dtype=np.float32) * 0.25
    g = cv2.GaussianBlur(g, (0, 0), 0.6)
    amt = a.grain * (0.35 + 0.65 * (1 - np.clip(lum, 0, 1)) ** 1.5)
    img = img + (g[..., None] + gc) * amt[..., None]
    cv2.imwrite(os.path.join(tmp, "f%04d.png" % (i + 1)), np.clip(img * 255 + 0.5, 0, 255).astype(np.uint8))
    if i % 48 == 0:
        print("comp %d / %d" % (i + 1, len(files)))
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(a.fps), "-i", os.path.join(tmp, "f%04d.png"),
                "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-c:v", "libx264", "-preset", "slow", "-crf", str(a.crf),
                "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                "-color_range", "tv", "-movflags", "+faststart", a.out], check=True)   # tagged: browsers decode the paper exactly
print("wrote", a.out)
