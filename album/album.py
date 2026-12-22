#!/usr/bin/env python3
"""One album file in; a digital book now, and print-shop files later.

  album.py init  PHOTOS_DIR PROJECT_DIR     draft album.yaml + contact.html
  album.py check PROJECT_DIR                problems, per print shop
  album.py build PROJECT_DIR --target digital|prestophoto|milk

Source photos are only ever read. Everything runs locally.
"""
import argparse, base64, html, io, json, re, sys
from pathlib import Path

import yaml
from PIL import Image, ImageCms, ImageDraw, ImageFont, ImageOps

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".heic"}
SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
MM = 1 / 25.4

# Sizes in inches, bleed included, as published by each shop on 2026-12-22.
# page: one page. spread: two facing pages. trim: finished page.
TARGETS = {
    "digital": dict(ppi=150, page=12, spread=24, trim=12, pages=(1, 999)),
    # prestophoto.com/help/12x12+Layflat+Photo+Book
    "prestophoto": dict(ppi=300, page=12.25, spread=24.25, trim=12, pages=(4, 100),
                        cover=(12.25, 12.5)),
    # support.milkbooks.com/knowledge/uploading  (Premium range, Large Square)
    "milk": dict(ppi=300, page=285.4 * MM, spread=564.8 * MM, trim=279.4 * MM, pages=(24, 80)),
}
FONTS = ["/System/Library/Fonts/Supplemental/Baskerville.ttc",
         "/System/Library/Fonts/Supplemental/Georgia.ttf",
         "C:/Windows/Fonts/georgia.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"]
MARGIN, GAP = 0.09, 0.018      # fractions of the finished page
LOW_PPI, POOR_PPI = 200, 150


def natural(p):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", Path(p).name)]


def load(path):
    im = Image.open(path)
    icc = im.info.get("icc_profile")
    im = ImageOps.exif_transpose(im)
    if icc and im.mode in ("RGB", "CMYK", "L"):
        try:
            return ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                                             SRGB, outputMode="RGB")
        except ImageCms.PyCMSError:
            pass
    return im.convert("RGB")


def aspect(path):
    with Image.open(path) as im:
        w, h = im.size
        return h / w if im.getexif().get(0x0112, 1) in (5, 6, 7, 8) else w / h


class Album:
    def __init__(self, project):
        self.dir = Path(project).expanduser().resolve()
        self.cfg = yaml.safe_load((self.dir / "album.yaml").read_text(encoding="utf-8"))
        self.photos = Path(self.cfg["photos_dir"]).expanduser()
        self.bg = self.cfg.get("background", "#fbf9f5")
        self.ink = self.cfg.get("ink", "#3a3631")
        fonts = ([self.cfg["font"]] if self.cfg.get("font") else []) + FONTS
        self.font_path = next((f for f in fonts if Path(f).expanduser().exists()), None)
        if not self.font_path:
            sys.exit("No font found. Set `font:` in album.yaml to a .ttf or .ttc file.")
        self.errors, self.pages = [], []
        self._expand()

    def _expand(self):
        """Flatten entries to single pages; a spread becomes a left and a right half."""
        for n, e in enumerate(self.cfg.get("pages") or [], 1):
            e = {"blank": True} if e == "blank" else e
            if not isinstance(e, dict) or not {"photos", "bleed", "spread", "text", "blank"} & set(e):
                self.errors.append(f"entry {n}: needs photos, bleed, spread, text or blank")
                continue
            if "spread" in e:
                if len(self.pages) % 2 == 0:
                    self.errors.append(f"entry {n}: spread would start on page {len(self.pages) + 1}, "
                                       "a right-hand page. Add or remove one page before it.")
                self.pages += [dict(e, half=0), dict(e, half=1)]
            else:
                self.pages.append(e)
        if len(self.pages) % 2:
            self.pages.append({"blank": True})
        for name in self.names():
            if not (self.photos / name).is_file():
                self.errors.append(f"photo not found: {name}")

    @staticmethod
    def of(page):
        got = page.get("photos") or page.get("bleed") or page.get("spread") or []
        return [got] if isinstance(got, str) else list(got)

    def names(self):
        out = [n for p in self.pages if p.get("half") != 1 for n in self.of(p)]
        return out + ([self.cfg["cover_photo"]] if self.cfg.get("cover_photo") else [])

    def font(self, px):
        return ImageFont.truetype(str(Path(self.font_path).expanduser()), max(8, round(px)))

    def text(self, im, text, cx, top, size, width):
        """Centred, wrapped text. Returns the y below it."""
        d, f, lines = ImageDraw.Draw(im), self.font(size), []
        for para in str(text).strip().split("\n"):
            line = ""
            for word in para.split():
                trial = f"{line} {word}".strip()
                if line and d.textlength(trial, font=f) > width:
                    lines.append(line)
                    line = word
                else:
                    line = trial
            lines.append(line)
        for line in lines:
            d.text((cx, top), line, font=f, fill=self.ink, anchor="ma")
            top += size * 1.45
        return top


def rows_for(ratios, w, h, gap):
    """Uncropped photos in justified rows; keep the split that fills the most area."""
    best, n = None, len(ratios)
    for mask in range(1 << (n - 1)):
        rows, cur = [], [0]
        for i in range(1, n):
            if mask >> (i - 1) & 1:
                rows.append(cur)
                cur = []
            cur.append(i)
        rows.append(cur)
        heights = [(w - gap * (len(r) - 1)) / sum(ratios[i] for i in r) for r in rows]
        k = min(1, (h - gap * (len(rows) - 1)) / sum(heights))
        if k <= 0:
            continue
        sizes = [x * k for x in heights]
        area = sum(s * s * ratios[i] for r, s in zip(rows, sizes) for i in r)
        if best is None or area > best[0]:
            y = (h - sum(sizes) - gap * (len(rows) - 1)) / 2
            boxes = []
            for r, s in zip(rows, sizes):
                x = (w - s * sum(ratios[i] for i in r) - gap * (len(r) - 1)) / 2
                for i in r:
                    boxes.append((x, y, s * ratios[i], s))
                    x += s * ratios[i] + gap
                y += s + gap
            best = (area, boxes)
    return best[1]


class Renderer:
    def __init__(self, album, target):
        self.a, self.t = album, TARGETS[target]
        self.ppi = self.t["ppi"]
        self.pw = round(self.t["page"] * self.ppi)
        self.sw = round(self.t["spread"] * self.ppi)
        self.trim = self.sw - self.pw
        self.bleed = (self.pw - self.trim) / 2

    def fill(self, name, size, focus):
        return ImageOps.fit(load(self.a.photos / name), size, Image.LANCZOS, centering=tuple(focus))

    def boxes(self, page):
        """Photo rectangles on a page canvas, plus where the caption starts."""
        T, m = self.trim, MARGIN * self.trim
        cap = 0.07 * T if page.get("caption") else 0
        inner = T - 2 * m
        rel = rows_for([aspect(self.a.photos / n) for n in self.a.of(page)], inner, inner - cap, GAP * T)
        o = self.bleed + m
        return [(o + x, o + y, w, h) for x, y, w, h in rel], o + max(y + h for _, y, _, h in rel) + 0.022 * T

    def page(self, page):
        P, T = self.pw, self.trim
        if "spread" in page:
            im = self.fill(page["spread"], (self.sw, P), page.get("focus", (.5, .5)))
            return im.crop((0, 0, P, P) if page["half"] == 0 else (self.sw - P, 0, self.sw, P))
        if "bleed" in page:
            return self.fill(page["bleed"], (P, P), page.get("focus", (.5, .5)))
        im = Image.new("RGB", (P, P), self.a.bg)
        if "text" in page:
            size = page.get("size", 0.03) * T
            probe = self.a.text(Image.new("RGB", (P, 10)), page["text"], P / 2, 0, size, T * .66)
            self.a.text(im, page["text"], P / 2, (P - probe) / 2, size, T * .66)
        elif self.a.of(page):
            boxes, below = self.boxes(page)
            for name, (x, y, w, h) in zip(self.a.of(page), boxes):
                im.paste(load(self.a.photos / name).resize((round(w), round(h)), Image.LANCZOS),
                         (round(x), round(y)))
            if page.get("caption"):
                self.a.text(im, page["caption"], P / 2, below, .019 * T, T * .75)
        return im

    def quality(self):
        """(photo, page number, pixels per printed inch at finished size)."""
        out = []
        for i, p in enumerate(self.a.pages, 1):
            if p.get("half") == 1:
                continue
            names = self.a.of(p)
            boxes = self.boxes(p)[0] if p.get("photos") else [None] * len(names)
            for name, box in zip(names, boxes):
                with Image.open(self.a.photos / name) as im:
                    long, short = max(im.size), min(im.size)
                r = aspect(self.a.photos / name)
                w, h = (long, short) if r >= 1 else (short, long)
                if box:
                    ppi = w / (box[2] / self.ppi)
                else:
                    ww = self.sw if "spread" in p else self.pw
                    ppi = min(w / ww, h / self.pw) * self.ppi
                out.append((name, i, ppi))
        return out

    def cover(self, w, h, back=False):
        a = self.a
        im = Image.new("RGB", (w, h), a.bg)
        if back:
            return im
        y = h * .40
        if a.cfg.get("cover_photo"):
            ph = load(a.photos / a.cfg["cover_photo"])
            ph.thumbnail((w * .62, h * .52), Image.LANCZOS)
            if ph.width < w * .4 and ph.height < h * .4:
                k = min(w * .62 / ph.width, h * .52 / ph.height)
                ph = ph.resize((round(ph.width * k), round(ph.height * k)), Image.LANCZOS)
            im.paste(ph, ((w - ph.width) // 2, round(h * .14)))
            y = h * .14 + ph.height + h * .06
        y = a.text(im, a.cfg.get("title", ""), w / 2, y, .048 * w, w * .7)
        if a.cfg.get("subtitle"):
            a.text(im, a.cfg["subtitle"], w / 2, y + .01 * w, .022 * w, w * .7)
        return im


def check(album, target, out=print):
    t = TARGETS[target]
    errors, warns = list(album.errors), []
    lo, hi = t["pages"]
    if not lo <= len(album.pages) <= hi:
        errors.append(f"{len(album.pages)} pages; {target} takes {lo} to {hi}")
    if not album.errors:
        if target != "digital":
            for name, page, ppi in Renderer(album, target).quality():
                if ppi < LOW_PPI:
                    warns.append(f"p{page} {name}: {ppi:.0f} ppi, "
                                 + ("will look soft; use it smaller" if ppi < POOR_PPI else "slightly soft"))
        names = [n for p in album.pages if p.get("half") != 1 for n in album.of(p)]
        for n in sorted({n for n in names if names.count(n) > 1}):
            warns.append(f"{n} is used more than once")
        unused = [p.name for p in album.photos.iterdir()
                  if p.suffix.lower() in EXTS and p.name not in album.names()]
        if unused:
            warns.append(f"{len(unused)} photos not used: " + ", ".join(sorted(unused, key=natural)[:12])
                         + (" ..." if len(unused) > 12 else ""))
    out(f"[{target}] {len(album.pages)} pages, {len(errors)} errors, {len(warns)} warnings")
    for e in errors:
        out("  ERROR " + e)
    for w in warns:
        out("  warn  " + w)
    return not errors


def save_jpg(im, path, ppi, quality=95):
    im.save(path, quality=quality, subsampling=0 if quality > 90 else 2, dpi=(ppi, ppi),
            icc_profile=SRGB.tobytes())


def save_pdf(jpgs, path, inches):
    import img2pdf
    size = (img2pdf.in_to_pt(inches[0]), img2pdf.in_to_pt(inches[1]))
    with open(path, "wb") as f:
        img2pdf.convert([str(j) for j in jpgs], outputstream=f, layout_fun=img2pdf.get_layout_fun(size))


def build(album, target):
    if not check(album, target):
        sys.exit("Fix the errors above, then build again.")
    out = album.dir / "output" / target
    out.mkdir(parents=True, exist_ok=True)
    for old in [*out.glob("page-*.jpg"), *out.glob("upload-*.jpg")]:   # our own earlier renders
        old.unlink()
    r, t, jpgs = Renderer(album, target), TARGETS[target], []
    q = 85 if target == "digital" else 95
    if target == "milk":
        # First and last pages upload singly, everything between as whole spreads.
        n = len(album.pages)
        groups = [[0]] + [[i, i + 1] for i in range(1, n - 1, 2)] + [[n - 1]]
        for k, g in enumerate(groups, 1):
            im = r.page(album.pages[g[0]])
            if len(g) == 2:
                left, right, w = im, r.page(album.pages[g[1]]), r.sw // 2
                im = Image.new("RGB", (r.sw, r.pw))
                im.paste(left.crop((0, 0, w, r.pw)), (0, 0))
                im.paste(right.crop((r.pw - (r.sw - w), 0, r.pw, r.pw)), (w, 0))
            label = "-".join(f"{i + 1:03d}" for i in g)
            save_jpg(im, out / f"upload-{k:03d}_p{label}.jpg", 300)
        print(f"{len(groups)} files in {out}. Upload in order. Choose the cover in MILK's Design Studio.")
        return
    for i, p in enumerate(album.pages, 1):
        f = out / f"page-{i:03d}.jpg"
        save_jpg(r.page(p), f, r.ppi, q)
        jpgs.append(f)
    if target == "prestophoto":
        w, h = (round(x * 300) for x in t["cover"])
        for name in ("front", "back"):
            save_jpg(r.cover(w, h, name == "back"), out / f"cover-{name}.jpg", 300)
        save_pdf(jpgs, out / "interior.pdf", (t["page"], t["page"]))
        print(f"interior.pdf, cover-front.jpg and cover-back.jpg are in {out}")
        return
    fc, bc = out / "cover-front.jpg", out / "cover-back.jpg"
    save_jpg(r.cover(r.pw, r.pw), fc, r.ppi, q)
    save_jpg(r.cover(r.pw, r.pw, True), bc, r.ppi, q)
    save_pdf([fc, *jpgs, bc], out / "album.pdf", (12, 12))
    data = [dict(src="data:image/jpeg;base64," + base64.b64encode(f.read_bytes()).decode(), note=note)
            for f, note in [(fc, "Cover"), *((f, f"p{i}: " + (", ".join(album.of(p)) or "no photo"))
                            for i, (f, p) in enumerate(zip(jpgs, album.pages), 1)), (bc, "Back cover")]]
    page = (Path(__file__).parent / "viewer.html").read_text(encoding="utf-8")
    page = page.replace("__TITLE__", html.escape(str(album.cfg.get("title", "Album"))))
    (out / "album.html").write_text(page.replace("__PAGES__", json.dumps(data).replace("<", "\\u003c")),
                                    encoding="utf-8")
    print(f"album.html and album.pdf are in {out}")


def init(photos, project):
    photos, project = Path(photos).expanduser().resolve(), Path(project).expanduser().resolve()
    for d in (project, *project.parents):
        if (d / ".git").exists():
            sys.exit(f"{project} is inside the git repository {d}. Keep family photos outside it.")
    if project == photos or photos in project.parents:
        sys.exit("Put the project outside the photo folder; that folder stays untouched.")
    if (project / "album.yaml").exists():
        sys.exit(f"{project / 'album.yaml'} already exists; not overwriting it.")
    files = sorted((p for p in photos.iterdir() if p.suffix.lower() in EXTS and p.name[0] != "."), key=natural)
    if not files:
        sys.exit(f"No photos in {photos}")
    project.mkdir(parents=True, exist_ok=True)
    pages, i, pattern, k = [{"text": "Title\n\nPlace and date"}], 0, (1, 2, 1, 3, 2, 1, 4, 2), 0
    while i < len(files):
        n = pattern[k % len(pattern)]
        pages.append({"photos": [f.name for f in files[i:i + n]]})
        i, k = i + n, k + 1
    cfg = dict(title="Our Wedding", subtitle="", photos_dir=str(photos), cover_photo=files[0].name, pages=pages)
    (project / "album.yaml").write_text(
        "# Page kinds: photos (1-6, never cropped), bleed (one photo fills the page),\n"
        "# spread (one photo across two pages), text, blank. Optional: caption, focus: [x, y].\n"
        "# Page 1 is a right-hand page. See album/README.md.\n"
        + yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")
    cells = []
    for f in files:
        im = load(f)
        im.thumbnail((360, 360))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=80)
        cells.append(f'<figure><img src="data:image/jpeg;base64,{base64.b64encode(b.getvalue()).decode()}">'
                     f"<figcaption>{html.escape(f.name)}</figcaption></figure>")
    (project / "contact.html").write_text(
        "<!doctype html><meta charset=utf-8><title>Contact sheet</title><style>body{font:13px system-ui;"
        "display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:20px;margin:24px}"
        "figure{margin:0}img{width:100%;height:200px;object-fit:contain}figcaption{text-align:center;"
        "overflow-wrap:anywhere}</style>" + "".join(cells), encoding="utf-8")
    print(f"{len(files)} photos. Edit {project / 'album.yaml'}; contact.html shows each photo with its filename.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("init"); s.add_argument("photos"); s.add_argument("project")
    s = sub.add_parser("check"); s.add_argument("project")
    s = sub.add_parser("build"); s.add_argument("project")
    s.add_argument("--target", choices=TARGETS, default="digital")
    a = ap.parse_args()
    if a.cmd == "init":
        init(a.photos, a.project)
    elif a.cmd == "check":
        album = Album(a.project)
        sys.exit(0 if all([check(album, t) for t in TARGETS]) else 1)
    else:
        build(Album(a.project), a.target)


if __name__ == "__main__":
    main()
