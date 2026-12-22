#!/usr/bin/env python3
"""wand.py start IN_FOLDER WORK_FOLDER   make 4 looks per photo (round 1)
wand.py review WORK_FOLDER            open the review page (this computer only)
wand.py next WORK_FOLDER              learn from the feedback, make a tighter round
wand.py apply WORK_FOLDER IN_FOLDER OUT_FOLDER   full-size finals (reviewed or not)
"""
import argparse, json, os, re, sys, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse
import engine as E, learn

HERE = os.path.dirname(os.path.abspath(__file__))
EXT = (".jpg", ".jpeg", ".png", ".tif", ".tiff")


def photos(folder):
    key = lambda s: [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]
    fs = sorted((f for f in os.listdir(folder) if f.lower().endswith(EXT) and not f.startswith(".")), key=key)
    if not fs:
        sys.exit(f"No JPEG, PNG or TIFF photos in {folder}")
    stems = [os.path.splitext(f)[0] for f in fs]
    twice = {s for s in stems if stems.count(s) > 1}
    if twice:
        sys.exit(f"Same name in two formats: {', '.join(sorted(twice))}. Use a folder with one file per photo.")
    return fs


def read(p, default=None):
    if not os.path.exists(p):
        return default
    with open(p) as f:
        return json.load(f)


def write(p, d):
    with open(p + ".tmp", "w") as f:
        json.dump(d, f, indent=1)
    os.replace(p + ".tmp", p)


def rounds(work):
    return sorted(int(d[5:]) for d in os.listdir(work) if re.fullmatch(r"round\d+", d)
                  and os.path.exists(os.path.join(work, d, "looks.json"))) if os.path.isdir(work) else []


def make_round(src, work, n, looks):
    out = os.path.join(work, f"round{n}")
    os.makedirs(out, exist_ok=True)
    table = {}
    for f in photos(src):
        stem = os.path.splitext(f)[0]
        rgb = E.shrink(E.load(os.path.join(src, f))[0], 1600)
        E.save_jpeg(rgb, os.path.join(out, f"{stem}__original.jpg"), 90)
        table[stem] = looks
        for i, p in enumerate(looks.values()):
            E.save_jpeg(E.enhance(rgb, p), os.path.join(out, f"{stem}__{i}.jpg"), 90)
        print(f"  {stem}")
    write(os.path.join(out, "looks.json"), {"source": os.path.abspath(src), "looks": table})
    print(f"Round {n}: {len(table)} photos, {len(looks)} looks each")


def start(a):
    if rounds(a.work):
        sys.exit(f"{a.work} already has rounds. Use 'next', or a new work folder.")
    looks = dict(E.ROUND1)
    if E.has_apple():
        looks.pop("Warm")
        looks["Apple auto"] = E.APPLE
    make_round(a.src, a.work, 1, looks)


def nxt(a):
    n = (rounds(a.work) or sys.exit("Run 'start' first."))[-1]
    d = os.path.join(a.work, f"round{n}")
    data = read(os.path.join(d, "looks.json"))
    prof, why = learn.profile(data["looks"], read(os.path.join(d, "feedback.json"), {}))
    write(os.path.join(a.work, "profile.json"), {"profile": prof, "from_round": n, **why})
    print("Profile:", {k: v for k, v in prof.items() if v}, why)
    make_round(data["source"], a.work, n + 1, learn.next_looks(prof))


def apply(a):
    if os.path.realpath(a.src) == os.path.realpath(a.out):
        sys.exit("Output folder must differ from the input folder.")
    n = (rounds(a.work) or sys.exit("Run 'start' first."))[-1]
    mine = {}
    for r in range(1, n + 1):  # the latest pick for each photo wins
        d = os.path.join(a.work, f"round{r}")
        looks = read(os.path.join(d, "looks.json"))["looks"]
        for s, f in read(os.path.join(d, "feedback.json"), {}).items():
            if f.get("pick") == "Original":
                mine[s] = None
            elif f.get("pick") in looks.get(s, {}):
                mine[s] = learn.nudged(looks[s][f["pick"]], f.get("note"))
    prof = None
    for r in range(n, 0, -1):
        d = os.path.join(a.work, f"round{r}")
        fb = read(os.path.join(d, "feedback.json"), {})
        if any(f.get("pick") not in (None, "Original") for f in fb.values()):
            prof = learn.profile(read(os.path.join(d, "looks.json"))["looks"], fb)[0]
            break
    os.makedirs(a.out, exist_ok=True)
    log = {}
    for f in photos(a.src):
        stem = os.path.splitext(f)[0]
        have = [x for x in (stem + ".jpg", stem + ".tif") if os.path.exists(os.path.join(a.out, x))]
        if have:
            print(f"  {stem}: already done, skipped")
            continue
        if stem not in mine and prof is None:
            sys.exit("No picks saved yet, so there is no profile for unreviewed photos.")
        p = mine.get(stem, prof)
        rgb, deep, exif = E.load(os.path.join(a.src, f))
        res = rgb if p is None else E.enhance(rgb, p)
        if deep:
            E.save_tiff16(res, os.path.join(a.out, stem + ".tif"))
        else:
            E.save_jpeg(res, os.path.join(a.out, stem + ".jpg"), 96, exif)
        log[stem] = {"from": "your pick" if stem in mine else "profile", "look": p or "original"}
        print(f"  {stem}: {log[stem]['from']}")
    path = os.path.join(a.out, "applied.json")
    write(path, {**read(path, {}), **log})


def review(a):
    n = (rounds(a.work) or sys.exit("Run 'start' first."))[-1]
    d = os.path.join(a.work, f"round{n}")
    data, fpath, lock = read(os.path.join(d, "looks.json")), os.path.join(d, "feedback.json"), threading.Lock()
    hosts = {f"127.0.0.1:{a.port}", f"localhost:{a.port}"}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *_): pass

        def send(self, body, kind="application/json", code=200):
            body = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            for k, v in {"Content-Type": kind, "Content-Length": len(body), "Cache-Control": "no-store",
                         "Content-Security-Policy": "default-src 'self' 'unsafe-inline'"}.items():
                self.send_header(k, str(v))
            self.end_headers()
            self.wfile.write(body)

        def ok(self):  # other websites must not read photos or write feedback
            if self.headers.get("Host") in hosts and self.headers.get("Origin", "http://" + self.headers["Host"]) == "http://" + self.headers["Host"]:
                return True
            self.send({"error": "refused"}, code=403)

        def do_GET(self):
            if not self.ok():
                return
            p = unquote(urlparse(self.path).path)
            if p == "/":
                with open(os.path.join(HERE, "review.html"), "rb") as f:
                    return self.send(f.read(), "text/html; charset=utf-8")
            if p == "/data":
                return self.send({"round": n, "photos": [{"id": s, "looks": list(l)} for s, l in data["looks"].items()],
                                  "feedback": read(fpath, {})})
            m = re.fullmatch(r"/img/(.+)__(original|\d)\.jpg", p)
            f = os.path.join(d, f"{m[1]}__{m[2]}.jpg") if m and m[1] in data["looks"] else ""
            if os.path.isfile(f):
                with open(f, "rb") as h:
                    return self.send(h.read(), "image/jpeg")
            self.send({"error": "not found"}, code=404)

        def do_POST(self):
            if not self.ok():
                return
            try:
                b = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 20000)))
                s, pick, note = b["id"], b.get("pick"), str(b.get("note", ""))[:4000]
                assert s in data["looks"] and (pick in (None, "Original") or pick in data["looks"][s])
            except (ValueError, KeyError, AssertionError, TypeError):
                return self.send({"error": "bad request"}, code=400)
            with lock:
                fb = read(fpath, {})
                fb[s] = {"pick": pick, "note": note}
                write(fpath, fb)
            self.send({"heard": learn.read_note(note)})

    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    url = f"http://127.0.0.1:{a.port}/"
    print(f"Round {n} review: {url}  (Ctrl-C to stop; feedback saves as you go)", flush=True)
    if not a.no_open:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)
    for name, fn, args in [("start", start, ["src", "work"]), ("review", review, ["work"]),
                           ("next", nxt, ["work"]), ("apply", apply, ["work", "src", "out"])]:
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        for x in args:
            s.add_argument(x)
        if name == "review":
            s.add_argument("--port", type=int, default=8791)
            s.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    a.fn(a)
