#!/usr/bin/env python3
"""One album file in; a digital book now, and print-shop files later.

  album.py init  PHOTOS_DIR PROJECT_DIR     draft album.yaml + contact.html
  album.py check PROJECT_DIR                problems, per print shop
  album.py build PROJECT_DIR --target digital|printique|printique12|milk|prestophoto
  album.py looks PROJECT_DIR                the same pages in every look, to compare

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
    # printique.com Premium Album 10x10: 6000x3000 px spread templates, trimmed about 1/8 in inside.
    # Every sheet is a spread, so page 1 gets a blank facing page and so does the last.
    # 50 is the limit for Heavy pages; the minimum is assumed from their photo books.
    "printique": dict(ppi=300, page=10, spread=20, trim=10, pages=(8, 48)),
    "printique12": dict(ppi=300, page=12, spread=24, trim=12, pages=(8, 48)),   # 7200x3600 px
    # support.milkbooks.com/knowledge/uploading  (Premium range, Large Square)
    "milk": dict(ppi=300, page=285.4 * MM, spread=564.8 * MM, trim=279.4 * MM, pages=(24, 80)),
}
HERE = Path(__file__).resolve().parent
# How a page is drawn. margin, gap, border are fractions of the finished page; sizes are type heights.
#   layout centre:  photos centred on the page        edge: photos run off the outer edge
LOOKS = {
    "gallery": dict(background="#fcfbf8", ink="#35322e", cover="#fcfbf8", cover_ink="#35322e",
                    font="EBGaramond-Regular.ttf", title_font="EBGaramond-Regular.ttf",
                    layout="centre", margin=.13, gap=.022, border=0, corners=None,
                    caption=.024, title=.056),
    "keepsake": dict(background="#26231f", ink="#ece4d3", cover="#38213f", cover_ink="#ecd9b0",
                     font="LaBelleAurore-Regular.ttf", title_font="EBGaramond-Regular.ttf",
                     layout="centre", margin=.12, gap=.05, border=.011, corners="#100e0c",
                     caption=.032, title=.05),
    "story": dict(background="#f3efe9", ink="#38213f", cover="#a1285c", cover_ink="#f9efe6",
                  font="Jost-Regular.ttf", title_font="BodoniModa-Medium.ttf",
                  layout="edge", margin=.075, gap=.008, border=0, corners=None,
                  caption=.022, title=.085),
}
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
    def __init__(self, project, look=None):
        self.dir = Path(project).expanduser().resolve()
        self.cfg = yaml.safe_load((self.dir / "album.yaml").read_text(encoding="utf-8"))
        self.photos = Path(self.cfg["photos_dir"]).expanduser()
        name = look or self.cfg.get("look", "gallery")
        if name not in LOOKS:
            sys.exit(f"Unknown look {name!r}. Choose from: {', '.join(LOOKS)}")
        # Any look setting can be overridden at the top of album.yaml.
        self.look = {k: self.cfg.get(k, v) for k, v in LOOKS[name].items() if k != "title"}
        self.look["title"] = LOOKS[name]["title"]
        self.bg, self.ink = self.look["background"], self.look["ink"]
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
        for i, p in enumerate(self.pages):
            p["right"] = i % 2 == 0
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

    def font(self, px, title=False):
        f = Path(self.look["title_font" if title else "font"]).expanduser()
        return ImageFont.truetype(str(f if f.is_absolute() else HERE / "fonts" / f), max(8, round(px)))

    def text(self, im, text, x, top, size, width, title=False, left=False, ink=None):
        """Wrapped text, centred on x or starting at it. Returns the y below it."""
        d, f, lines = ImageDraw.Draw(im), self.font(size, title), []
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
            d.text((x, top), line, font=f, fill=ink or self.ink, anchor="la" if left else "ma")
            top += size * (1.2 if title else 1.45)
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

    def fill(self, name, size, page):
        """Crop to fill. zoom > 1 leaves room for focus to slide faces away from the fold."""
        fx, fy = page.get("focus", (.5, .5))
        im, r, z = load(self.a.photos / name), size[0] / size[1], page.get("zoom", 1)
        w = min(im.width, im.height * r) / z
        x, y = (im.width - w) * fx, (im.height - w / r) * fy
        return im.resize(size, Image.LANCZOS, box=(x, y, x + w, y + w / r))

    def boxes(self, page):
        """Photo rectangles on a page canvas, and the caption as (x, y, width, left-aligned)."""
        T, P, L, cap = self.trim, self.pw, self.a.look, bool(page.get("caption"))
        ratios = [aspect(self.a.photos / n) for n in self.a.of(page)]
        gap, b = L["gap"] * T, L["border"] * T
        if L["layout"] == "edge":
            room = P - (.16 * T if cap else 0)
            rel = rows_for(ratios, P, room, gap)
            x0, y0 = min(x for x, *_ in rel), min(y for _, y, *_ in rel)
            w = max(x + bw for x, _, bw, _ in rel) - x0
            h = max(y + bh for _, y, _, bh in rel) - y0
            if cap and w < .74 * P:                    # room beside: run the full height instead
                k = min(P / h, .74 * P / w)
                rel, x0, y0, w, h = [[v * k for v in r] for r in rel], x0 * k, y0 * k, w * k, h * k
            right = page["right"]
            dx = P - w if right else 0
            out = [(x - x0 + dx, y - y0, bw, bh) for x, y, bw, bh in rel]
            pad = .045 * T
            if P - w > .2 * T:                         # caption in the column beside the photo
                x = self.bleed + pad * 1.4 if right else w + pad
                return out, (x, P - self.bleed - .2 * T, P - w - self.bleed - pad * 2.2, True)
            return out, (self.bleed + L["margin"] * T, h + pad, T * .8, True)
        margin = page.get("margin", L["margin"])
        inner = T - 2 * margin * T
        ch = 3.4 * L["caption"] * T if cap else 0
        rel = rows_for(ratios, inner - 2 * b, inner - ch - 2 * b, gap + 2 * b)
        o = self.bleed + margin * T + b
        rel = [(o + x, o + y, w, h) for x, y, w, h in rel]
        return rel, (P / 2, max(y + h for _, y, _, h in rel) + b + 1.1 * L["caption"] * T, T * .72, False)

    def mount(self, im, name, box):
        """One photo, with the look's white border and paper corners."""
        L, T = self.a.look, self.trim
        x, y, w, h = (round(v) for v in box)
        b, d = round(L["border"] * T), ImageDraw.Draw(im)
        if b:
            d.rectangle((x - b, y - b, x + w + b - 1, y + h + b - 1), fill="#f6f1e6")
        im.paste(load(self.a.photos / name).resize((w, h), Image.LANCZOS), (x, y))
        if L["corners"]:
            c, o = round(.036 * T), b + round(.003 * T)
            for cx, cy, sx, sy in ((x - o, y - o, 1, 1), (x + w + o, y - o, -1, 1),
                                   (x - o, y + h + o, 1, -1), (x + w + o, y + h + o, -1, -1)):
                d.polygon([(cx, cy), (cx + sx * c, cy), (cx, cy + sy * c)], fill=L["corners"])
                d.line([(cx + sx * c, cy), (cx, cy + sy * c)], fill="#4a443c", width=max(1, round(.0012 * T)))

    def page(self, page):
        P, T, L = self.pw, self.trim, self.a.look
        if "spread" in page:
            im = self.fill(page["spread"], (self.sw, P), page)
            return im.crop((0, 0, P, P) if page["half"] == 0 else (self.sw - P, 0, self.sw, P))
        if "bleed" in page:
            return self.fill(page["bleed"], (P, P), page)
        im = Image.new("RGB", (P, P), self.a.bg)
        if "text" in page:
            # First line is the heading, the rest is body text.
            head, _, body = str(page["text"]).strip().partition("\n")
            left = L["layout"] == "edge"
            x = self.bleed + L["margin"] * T if left else P / 2
            y = self.a.text(im, head, x, P * (.2 if left else .4), L["title"] * T, T * .8, True, left)
            self.a.text(im, body, x, y + .025 * T, L["caption"] * 1.25 * T, T * .62, left=left)
        elif self.a.of(page):
            boxes, (cx, cy, cw, left) = self.boxes(page)
            for name, box in zip(self.a.of(page), boxes):
                self.mount(im, name, box)
            if page.get("caption"):
                self.a.text(im, page["caption"], cx, cy, L["caption"] * T, cw, left=left)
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
                    ppi = min(w / ww, h / self.pw) * self.ppi / p.get("zoom", 1)
                out.append((name, i, ppi))
        return out

    def cover(self, w, h, back=False):
        a, L = self.a, self.a.look
        im = Image.new("RGB", (w, h), L["cover"])
        if back:
            return im
        y = h * .38
        if a.cfg.get("cover_photo"):
            r = aspect(a.photos / a.cfg["cover_photo"])
            pw = min(w * .5, h * .42 * r)
            box = ((w - pw) / 2, h * .17, pw, pw / r)
            self.mount(im, a.cfg["cover_photo"], box)
            y = box[1] + box[3] + h * .07
        ink = L["cover_ink"]
        y = a.text(im, a.cfg.get("title", ""), w / 2, y, L["title"] * w, w * .8, True, ink=ink)
        if a.cfg.get("subtitle"):
            a.text(im, a.cfg["subtitle"], w / 2, y + .015 * w, L["caption"] * 1.1 * w, w * .7, ink=ink)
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
    if target == "milk" or target.startswith("printique"):
        # MILK takes the first and last pages singly; Printique takes only whole spreads.
        pages, whole = list(album.pages), target != "milk"
        if whole:
            pages = [{"blank": True}, *pages, {"blank": True}]
        n = len(pages)
        groups = ([[i, i + 1] for i in range(0, n, 2)] if whole else
                  [[0]] + [[i, i + 1] for i in range(1, n - 1, 2)] + [[n - 1]])
        for k, g in enumerate(groups, 1):
            im = r.page(pages[g[0]])
            if len(g) == 2:
                left, right, w = im, r.page(pages[g[1]]), r.sw // 2
                im = Image.new("RGB", (r.sw, r.pw))
                im.paste(left.crop((0, 0, w, r.pw)), (0, 0))
                im.paste(right.crop((r.pw - (r.sw - w), 0, r.pw, r.pw)), (w, 0))
            save_jpg(im, out / f"upload-{k:03d}.jpg", 300)
        print(f"{len(groups)} files in {out}. Upload in order. Make the cover in the shop's own editor.")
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


def looks(project):
    """The first pages, in every look, as spread images."""
    out = Path(project).expanduser().resolve() / "output" / "looks"
    out.mkdir(parents=True, exist_ok=True)
    for name in LOOKS:
        album = Album(project, name)
        if album.errors:
            sys.exit("\n".join(album.errors))
        r = Renderer(album, "digital")
        save_jpg(r.cover(r.pw, r.pw), out / f"{name}-cover.jpg", 150, 88)
        for i in range(1, min(len(album.pages) - 1, 13), 2):
            im = Image.new("RGB", (r.pw * 2, r.pw))
            im.paste(r.page(album.pages[i]), (0, 0))
            im.paste(r.page(album.pages[i + 1]), (r.pw, 0))
            save_jpg(im, out / f"{name}-{i + 1:02d}.jpg", 150, 88)
    print(f"{', '.join(LOOKS)}: images are in {out}")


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
    cfg = dict(look="gallery", title="Our Wedding", subtitle="", photos_dir=str(photos), cover_photo=files[0].name, pages=pages)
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
    s = sub.add_parser("looks"); s.add_argument("project")
    a = ap.parse_args()
    if a.cmd == "init":
        init(a.photos, a.project)
    elif a.cmd == "looks":
        looks(a.project)
    elif a.cmd == "check":
        album = Album(a.project)
        sys.exit(0 if all([check(album, t) for t in TARGETS]) else 1)
    else:
        build(Album(a.project), a.target)


if __name__ == "__main__":
    main()
