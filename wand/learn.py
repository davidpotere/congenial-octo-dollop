"""Turn picks and spoken notes into the next round's looks. Rules are deliberately simple and
their reading is shown on the page, so a misheard note can be corrected on the spot."""
import re
import numpy as np
from engine import KNOBS, look

TOPICS = [  # words, {knob: direction when there is MORE of it}
    (r"warm\w*|orange|yellow\w*|golden", {"warmth": 1}),
    (r"cool\w*|cold\w*|blue|bluish", {"warmth": -1}),
    (r"bright\w*|light|lighter|overexposed|blown", {"light": 1}),
    (r"dark\w*|dim|gloomy|underexposed", {"light": -1}),
    (r"shadows?", {"shadows": 1}),
    (r"contrast\w*|punch\w*|harsh\w*|pop", {"contrast": 1}),
    (r"flat\w*|washed|faded|hazy|dull", {"contrast": -1, "levels": -1, "vibrance": -.5}),
    (r"saturat\w*|colou?r|colou?rs|colou?rful|vivid|vibrant|intense|garish", {"vibrance": 1}),
    (r"muted|desaturated", {"vibrance": -1}),
]
STEP = {"warmth": .25, "light": .3, "shadows": .25, "contrast": .22, "vibrance": .25, "levels": .2}
FAULTS = r"orange|yellow\w*|bluish|blue|gloomy|dim|overexposed|underexposed|blown|harsh\w*|flat|washed|faded|hazy|dull|garish"
COMPARATIVE = r"warmer|cooler|colder|brighter|lighter|darker|flatter|punchier"


def read_note(text):
    """'too orange but a bit brighter' -> {'warmth': -.25, 'light': .15}"""
    d = {}
    for part in re.split(r"[,.;!?\n]|\bbut\b|\band\b|\bthough\b", (text or "").lower()):
        size = .5 if re.search(r"\b(bit|little|slightly|touch|hair|tad)\b", part) else \
            1.6 if re.search(r"\b(much|way|far|lot|really)\b", part) else 1
        for words, moves in TOPICS:
          for hit in re.finditer(rf"\b({words})\b", part):
            w, before = hit.group(1), part[:hit.start()]
            if re.search(r"\b(not|isn't|isnt|never) (too|overly|at all)\b", before):
                continue
            if re.search(r"\b(not|isn't|isnt|n't) .*\benough\b|\bneeds?\b|\bmore\b|\bwant\b|\bcould be\b|\bincrease\b|\badd\b|\bboost\b", part) \
                    and not re.search(r"\b(less|too)\b", before):
                s = 1
            elif re.search(r"\b(too|less|reduce|lower|over|overly)\b", before):
                s = -1
            elif re.fullmatch(COMPARATIVE, w):
                s = 1
            elif re.fullmatch(FAULTS, w):
                s = -1
            else:
                continue  # "love the colour": praise, no change
            for k, v in moves.items():
                d[k] = d.get(k, 0) + s * v * STEP[k] * size
            break  # one move per topic per phrase
    return {k: round(v, 3) for k, v in d.items() if v}


def nudged(p, note):
    d = read_note(note)
    return look(**{k: p[k] + d.get(k, 0) for k in KNOBS})


def profile(looks, feedback):
    """Centre of the chosen looks after each note is applied. Returns (profile, summary)."""
    got = [(looks[n][f["pick"]], f) for n, f in feedback.items() if f.get("pick") in looks.get(n, {})]
    if not got:
        raise SystemExit("No picks saved yet.")
    apple = [g for g in got if g[0]["apple"] >= .5]
    use = apple if len(apple) * 2 > len(got) else [g for g in got if g[0]["apple"] < .5]
    v = np.median([[nudged(p, f.get("note"))[k] for k in KNOBS] for p, f in use], axis=0)
    return look(**dict(zip(KNOBS, v))), {"picks": len(got), "apple_picks": len(apple), "used": len(use)}


def next_looks(c):
    s = lambda **k: look(**{n: c[n] + k.get(n, 0) for n in KNOBS})
    return {"Your look": c,
            "Softer": s(contrast=-.12, vibrance=-.14, levels=-.12, highlights=.1),
            "Richer": s(contrast=.14, vibrance=.16, levels=.1),
            "Lighter": s(light=.2, shadows=.15, warmth=.05)}
