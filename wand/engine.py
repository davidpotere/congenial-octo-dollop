"""Light and colour balancing for restored prints. Global/smooth adjustments only: no
sharpening, denoising, or invented detail. Each knob is a strength; the amount actually
applied is measured from the photo, so one profile suits many different photos."""
import io, os, sys, tempfile
import cv2
import numpy as np
from PIL import Image, ImageCms, ImageOps

# knob: (min, max)
KNOBS = {
    "cast": (0, 1),        # remove colour cast / ageing (Photos: White Balance)
    "levels": (0, 1),      # restore faded black and white points (Black Point)
    "light": (-1, 1),      # midtone brightness toward a natural middle (Exposure/Brightness)
    "shadows": (0, 1),     # open dark areas, keeping local contrast (Shadows/Brilliance)
    "highlights": (0, 1),  # calm the brightest areas (Highlights)
    "contrast": (-.5, 1),  # gentle S-curve (Contrast)
    "vibrance": (-1, 1),   # lift weak colours most, skin least (Vibrance)
    "warmth": (-1, 1),     # taste: cooler / warmer (Warmth)
    "apple": (0, 1),       # blend of macOS Core Image auto-enhance, applied first
}
ZERO = {k: 0.0 for k in KNOBS}


def look(**kw):
    p = {**ZERO, **kw}
    return {k: round(float(np.clip(p[k], *KNOBS[k])), 3) for k in KNOBS}


ROUND1 = {
    "Gentle": look(cast=.4, levels=.45, light=.3, shadows=.15, highlights=.2, contrast=.1, vibrance=.12),
    "Balanced": look(cast=.7, levels=.75, light=.6, shadows=.3, highlights=.35, contrast=.22, vibrance=.28),
    "Rich": look(cast=.75, levels=.95, light=.6, shadows=.35, highlights=.4, contrast=.5, vibrance=.6, warmth=.1),
    "Warm": look(cast=.45, levels=.75, light=.65, shadows=.3, highlights=.35, contrast=.2, vibrance=.25, warmth=.4),
}
APPLE = look(apple=1)


def load(path):
    """-> (float32 RGB 0..1 in sRGB, was16bit, exif bytes)"""
    im = Image.open(path)
    icc = im.info.get("icc_profile")
    exif = im.getexif()
    raw = None
    if path.lower().endswith((".tif", ".tiff", ".png")):
        raw = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    if raw is not None and raw.dtype == np.uint16 and raw.ndim == 3:
        if icc:
            name = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(icc)))
            if "srgb" not in name.lower():
                sys.exit(f"{path}: 16-bit with a non-sRGB profile ({name.strip()}). Convert it to sRGB first.")
        if exif.get(274, 1) != 1:
            sys.exit(f"{path}: 16-bit with a rotation tag. Bake the rotation in first.")
        return raw[..., 2::-1].astype(np.float32) / 65535, True, exif.tobytes()
    im = ImageOps.exif_transpose(im).convert("RGB")
    if icc:
        im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                                       ImageCms.createProfile("sRGB"), outputMode="RGB")
    exif = im.getexif()
    return np.asarray(im, np.float32) / 255, False, exif.tobytes()


def save_jpeg(rgb, path, quality=95, exif=b""):
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    im = Image.fromarray((np.clip(rgb, 0, 1) * 255 + .5).astype(np.uint8))
    im.save(path, quality=quality, subsampling=0, icc_profile=srgb, **({"exif": exif} if exif else {}))


def save_tiff16(rgb, path):
    if not cv2.imwrite(path, (np.clip(rgb, 0, 1)[..., ::-1] * 65535 + .5).astype(np.uint16)):
        raise OSError(f"could not write {path}")


def shrink(rgb, edge):
    s = edge / max(rgb.shape[:2])
    return rgb if s >= 1 else cv2.resize(rgb, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)


def lab(rgb):
    return cv2.cvtColor(rgb.astype(np.float32), cv2.COLOR_RGB2LAB)


def skin(L):
    """Soft 0..1 likelihood from hue, chroma and lightness. Covers light to dark skin."""
    h = np.degrees(np.arctan2(L[..., 2], L[..., 1]))
    c = np.hypot(L[..., 1], L[..., 2])
    m = np.exp(-((h - 50) / 22) ** 2) * np.clip((c - 6) / 8, 0, 1) * np.clip((62 - c) / 15, 0, 1)
    return (m * np.clip((L[..., 0] - 12) / 12, 0, 1)).astype(np.float32)


def analyse(rgb):
    """Measure the photo. The outer 8% is ignored so white print borders don't skew it."""
    s = shrink(rgb, 700)
    h, w = s.shape[:2]
    L = lab(s[int(h * .08):max(int(h * .92), 1), int(w * .08):max(int(w * .92), 1)])
    l, ab = L[..., 0], L[..., 1:].reshape(-1, 2)
    spread = float(np.mean(np.std(ab, 0)))
    # Black-and-white or sepia: one hue throughout. Keep its tone, never "correct" it.
    mono = spread < 3.2
    mid = (l.ravel() > 12) & (l.ravel() < 97)
    near = ab[mid] if mid.sum() > 500 else ab
    # Neutral estimate: repeatedly average the pixels closest to the current neutral, starting at
    # grey, so grass or a red dress doesn't count as a cast. Skin is down-weighted.
    wgt = (1 - .85 * skin(L)).ravel()
    wgt = wgt[mid] if mid.sum() > 500 else wgt
    c = np.zeros(2)
    for _ in range(12):
        k = wgt * np.exp(-((near - c) ** 2).sum(1) / (2 * 10 ** 2))
        c = (near * k[:, None]).sum(0) / (k.sum() + 1e-6)
    # Highlights are the referee: warm wood or skin isn't a cast if the whites are already clean,
    # so never correct further than the brightest near-neutral pixels agree with.
    flat = l.ravel()
    top = (flat > np.percentile(flat, 82)) & (flat < 99) & (np.hypot(*ab.T) < 28)
    if top.sum() > 200:
        c = c * np.clip(np.median(ab[top], 0) @ c / (c @ c + 1e-6), 0, 1)
    n = float(np.hypot(*c))
    c = c * min(1, 16 / (n + 1e-6))
    lo, hi = np.percentile(l, [.4, 99.6])
    return {"mono": bool(mono), "cast": [float(c[0]), float(c[1])],
            "lo": float(min(lo, 28)), "hi": float(max(hi, 58)), "median": float(np.median(l))}


def apple_auto(rgb):
    """macOS only: Apple's public Core Image auto-enhance. Returns (image, what it did)."""
    import Quartz
    from Foundation import NSURL
    d = tempfile.mkdtemp()
    a, b = os.path.join(d, "a.png"), os.path.join(d, "b.png")
    try:
        srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        Image.fromarray((np.clip(rgb, 0, 1) * 255 + .5).astype(np.uint8)).save(a, icc_profile=srgb)
        im = Quartz.CIImage.imageWithContentsOfURL_(NSURL.fileURLWithPath_(a))
        extent, did = im.extent(), []
        for f in im.autoAdjustmentFiltersWithOptions_({Quartz.kCIImageAutoAdjustRedEye: False}):
            f.setValue_forKey_(im, "inputImage")
            im = f.outputImage()
            did.append(str(f.name()))
        ctx = Quartz.CIContext.contextWithOptions_(None)
        space = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
        ok, err = ctx.writePNGRepresentationOfImage_toURL_format_colorSpace_options_error_(
            im.imageByCroppingToRect_(extent), NSURL.fileURLWithPath_(b), Quartz.kCIFormatRGBA8, space, {}, None)
        if not ok:
            raise RuntimeError(str(err))
        return np.asarray(Image.open(b).convert("RGB"), np.float32) / 255, did
    finally:
        for p in (a, b):
            if os.path.exists(p):
                os.remove(p)
        os.rmdir(d)


def has_apple():
    try:
        import Quartz  # noqa: F401
        return True
    except ImportError:
        return False


def enhance(rgb, p):
    p = {**ZERO, **p}
    if p["apple"] > 0:
        rgb = rgb + (apple_auto(rgb)[0] - rgb) * p["apple"]
    if not any(v for k, v in p.items() if k != "apple"):
        return np.clip(rgb, 0, 1)
    m = analyse(rgb)
    L = lab(rgb)
    l, a, b = L[..., 0], L[..., 1].copy(), L[..., 2].copy()

    # White balance: fade the shift out at pure black/white, where a cast can't exist.
    if not m["mono"]:
        w = np.clip(l / 20, 0, 1) * np.clip((101 - l) / 8, 0, 1) * p["cast"]
        a -= m["cast"][0] * w
        b -= m["cast"][1] * w

    # Black/white points, bounded in analyse() so deliberately soft or dark photos stay that way.
    lo, hi = m["lo"] * p["levels"] * .9, 100 - (100 - m["hi"]) * p["levels"] * .85
    x = np.clip((l - lo) / (hi - lo), 0, 1)
    # Midtones: move part-way to a natural middle. Night scenes and snow keep their character.
    med = np.clip((m["median"] - lo) / (hi - lo), .08, .92)
    want = med + (np.clip(.52, med - .14, med + .2) - med) * abs(p["light"]) if p["light"] >= 0 \
        else med + .14 * p["light"]
    x = x ** float(np.log(np.clip(want, .05, .95)) / np.log(med))
    # Shadows/highlights act on an edge-aware base so faces lift without haloes or flat texture.
    if p["shadows"] or p["highlights"]:
        base = guided(x, max(4, int(max(x.shape) * .025)), .012)
        x = x + p["shadows"] * .20 * np.clip(1 - base / .5, 0, 1) ** 1.3 * np.clip(base / .12, .25, 1)
        x = x - p["highlights"] * .10 * np.clip((base - .68) / .32, 0, 1) ** 1.2
        x = np.clip(x, 0, 1)
    k = p["contrast"] * .55
    x = np.clip(x + k * x * (1 - x) * (2 * x - 1), 0, 1)
    out = x * 100

    # Colour follows tone (or lifted shadows look grey), then vibrance.
    gain = np.clip((out + 12) / (l + 12), .75, 1.3) ** .6
    if not m["mono"]:
        c = np.hypot(a, b)
        room = np.exp(-c / 42)
        s = skin(np.dstack([out, a, b]))
        v = p["vibrance"]
        gain = gain * (1 + v * (.75 * room + .08) * (1 - .7 * s)) if v >= 0 else gain * (1 + .6 * v)
    a, b = a * gain, b * gain
    if not m["mono"]:
        b = b + 9 * p["warmth"] * np.clip(out / 30, 0, 1) * np.clip((102 - out) / 14, 0, 1)
        a = a + 1.8 * p["warmth"] * np.clip(out / 30, 0, 1) * np.clip((102 - out) / 14, 0, 1)
    # Out-of-range colours lose chroma, not hue or brightness.
    grey = cv2.cvtColor(np.dstack([out, a * 0, b * 0]).astype(np.float32), cv2.COLOR_LAB2RGB)
    rgb2 = lab2rgb_raw(out, a, b)
    over = np.maximum((rgb2 - 1) / np.maximum(rgb2 - grey, 1e-4), -rgb2 / np.maximum(grey - rgb2, 1e-4)).max(-1)
    t = np.clip(over, 0, 1)[..., None]
    return np.clip(rgb2 + (grey - rgb2) * t, 0, 1).astype(np.float32)


def lab2rgb_raw(l, a, b):
    """CIELAB (D65) -> sRGB without clipping, so overshoot can be measured."""
    fy = (l + 16) / 116
    f = np.stack([fy + a / 500, fy, fy - b / 200], -1)
    xyz = np.where(f > 6 / 29, f ** 3, 3 * (6 / 29) ** 2 * (f - 4 / 29)) * [.950456, 1, 1.088754]
    M = np.array([[3.240479, -1.53715, -.498535], [-.969256, 1.875991, .041556], [.055648, -.204043, 1.057311]])
    r = xyz @ M.T
    return np.where(r > .0031308, 1.055 * np.maximum(r, 1e-9) ** (1 / 2.4) - .055, 12.92 * r).astype(np.float32)


def guided(x, r, eps):
    f = lambda i: cv2.boxFilter(i, -1, (2 * r + 1, 2 * r + 1), borderType=cv2.BORDER_REFLECT)
    x = x.astype(np.float32)
    mu = f(x)
    var = f(x * x) - mu * mu
    k = var / (var + eps)
    return f(k) * x + f(mu * (1 - k))
