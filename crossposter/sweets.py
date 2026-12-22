"""Pickmix's drawings: the sweets that stand for what a feed rewards, the paper bag each feed gets, and the logo.

Every part of a feed's score() is a sweet, in the order the feed lists them, so the first part is always the liquorice
allsort, the second the wrapped sweet, and so on. A feed's bag holds those sweets, and each post shows which of them put
it there. Shared by the app and the website, so this module returns plain SVG strings and imports nothing from either.
"""
from __future__ import annotations

import ast
import hashlib
import math
from html import escape

LIQUORICE, COBALT, BANANA, CHERRY, MINT, SHRIMP = "#17132b", "#2438e0", "#ffd02b", "#ff5a4e", "#8be3c0", "#ffc2d6"

# Each is drawn around 0,0 and fits a circle of radius 56.
SHAPES = {
    "allsort": f'<rect x="-42" y="-42" width="84" height="84" rx="17" fill="var(--liquorice,{LIQUORICE})"/>'
               f'<path d="M-42-14v-11a17 17 0 0 1 17-17h50a17 17 0 0 1 17 17v11z" fill="{BANANA}"/>'
               f'<path d="M-42 14v11a17 17 0 0 0 17 17h50a17 17 0 0 0 17-17v-11z" fill="{CHERRY}"/>',
    "wrapped": f'<path d="M-26 0-56-24q8 24 0 48zM26 0l30-24q-8 24 0 48z" fill="var(--wrapper,{COBALT})"/>'
               f'<circle r="33" fill="var(--wrapper,{COBALT})"/>'
               f'<path d="M-12-31Q8 0-12 31A33 33 0 0 0 10 31.5Q28 0 10-31.5A33 33 0 0 0-12-31z" fill="{BANANA}"/>',
    "gobstopper": f'<circle r="44" fill="{MINT}"/><circle r="32" fill="#fff"/><circle r="21" fill="{CHERRY}"/>'
                  f'<circle r="10" fill="{BANANA}"/>',
    "ring": f'<circle r="31" fill="none" stroke="#f5a800" stroke-width="25"/>'
            f'<path d="M-29-11A31 31 0 0 1-11-29" stroke="#fff" stroke-width="6" stroke-linecap="round" fill="none"/>',
    "cola": '<path d="M-11-48h22v14c0 12 17 16 17 38v32c0 8-5 12-12 12h-32c-7 0-12-4-12-12v-32c0-22 17-26 17-38z" '
            'fill="#7a3a22"/><path d="M-28 4c0-22 17-26 17-38v-14h22v10h-12c0 16-14 22-14 44v40h-1c-7 0-12-4-12-10z" '
            'fill="#c4683a"/>',
    "heart": f'<path d="M0 42C-34 18-46 2-46-16-46-44-10-46 0-20 10-46 46-44 46-16 46 2 34 18 0 42z" fill="{CHERRY}"/>'
             '<path d="M-32-14c0-8 5-12 10-13" stroke="#fff" stroke-width="6" stroke-linecap="round" fill="none"/>',
    "bean": '<g transform="rotate(-28)"><path d="M-44 4c0-22 16-32 34-28 10 2 14 2 24-2 18-6 32 6 32 24 0 20-18 32-44 32S-44 24-44 4z" '
            'fill="#8a63e6"/><path d="M-30 0c2-9 8-12 16-11" stroke="#fff" stroke-width="7" stroke-linecap="round" fill="none"/></g>',
    "gumdrop": '<path d="M-40 34c0-46 16-76 40-76s40 30 40 76c0 8-80 8-80 0z" fill="#1fa06c"/>'
               '<g fill="#d8f7e8"><circle cx="-12" cy="-12" r="5"/><circle cx="12" cy="-20" r="5"/><circle cx="4" cy="6" r="5"/>'
               '<circle cx="-22" cy="16" r="5"/><circle cx="24" cy="14" r="5"/></g>',
}
ORDER = ("allsort", "wrapped", "gobstopper", "cola", "heart", "ring", "bean", "gumdrop")
TILT = (-10, 8, -4, 14)

# Where sweets poke out of a bag: x, y, size, tilt. The first is the feed's main ingredient, so it sits at the front.
SEATS = ((33, 29, .34, -14), (64, 27, .36, 12), (48, 16, .32, 30), (77, 36, .27, -20))
BAGS = ((COBALT, "#fff"), (MINT, "#fff"), (BANANA, "#fff"), (CHERRY, "#fff"), ("#fff", "#ff9dbb"), ("#7a5cd6", "#fff"))
# The starter feeds keep the bags they were designed with; everyone else's comes from the feed's name.
BAG_OF = {"your_mix": 5, "combined": 4, "across_networks": 1, "links_and_reading": 2, "links_worth_reading": 2,
          "popular_in_my_network": 0, "quiet_posters": 3}
NETWORK_BAG = {"bluesky": ("#cfe6ff", "#1272e6"), "mastodon": ("#e3dcff", "#6a4bd8"), "x": ("#d9d6e2", LIQUORICE)}


def sprite() -> str:
    """The shapes once per page; everything else points at them with <use>."""
    return ('<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>'
            + "".join(f'<g id="sweet-{k}">{v}</g>' for k, v in SHAPES.items()) + "</defs></svg>")


def _place(kind: str, x: float, y: float, size: float, tilt: float) -> str:
    return f'<use href="#sweet-{kind}" transform="translate({x} {y}) rotate({tilt}) scale({size})"/>'


def kind_of(i: int) -> str:
    return ORDER[i % len(ORDER)]


def sweet(kind: str, tilt: int = 0) -> str:
    return (f'<svg class="sweet" viewBox="-58 -58 116 116" aria-hidden="true">'
            f'<use href="#sweet-{kind}" transform="rotate({tilt})"/></svg>')


def row(kind: str, count: int) -> str:
    return '<span class="sweets" aria-hidden="true">' + "".join(sweet(kind, TILT[i % 4]) for i in range(count)) + "</span>"


def bag(slug: str, kinds: list[str] | None = None, network: str = "") -> str:
    """A feed's own bag. A network's built-in feed gets that network's colour; the rest are striped by name."""
    if network:
        paper, stripe = NETWORK_BAG.get(network, BAGS[4])
        inside = f'<circle cx="50" cy="28" r="19" fill="{stripe}"/><path d="M39 24a12 12 0 0 1 7-7" stroke="#fff" ' \
                 'stroke-width="4" stroke-linecap="round" fill="none"/>'
    else:
        i = BAG_OF.get(slug.replace("-", "_"), hashlib.sha256(slug.replace("-", "_").encode()).digest()[0] % len(BAGS))
        paper, stripe = BAGS[i]
        kinds = [k for k in kinds or () if k in SHAPES][:len(SEATS)] or ["allsort", "wrapped", "heart"]
        inside = "".join(_place(k, *seat) for k, seat in reversed(list(zip(kinds, SEATS))))
    return (f'<svg class="bag" viewBox="0 0 100 100" aria-hidden="true">{inside}'
            f'<path d="M14 38l8-7 8 7 8-7 8 7 8-7 8 7 8-7 8 7 8-7V94a6 6 0 0 1-6 6H20a6 6 0 0 1-6-6z" fill="{paper}"/>'
            f'<path d="M26 35v65h10V33zM46 33v67h10V33zM66 33v67h10V35z" fill="{stripe}"/></svg>')


LOGO = (f'<g transform="rotate(-12 50 50)"><rect x="21" y="21" width="58" height="58" rx="13" fill="#fff"/>'
        f'<path d="M21 40v-6a13 13 0 0 1 13-13h32a13 13 0 0 1 13 13v6z" fill="{BANANA}"/>'
        f'<path d="M21 60v6a13 13 0 0 0 13 13h32a13 13 0 0 0 13-13v-6z" fill="{CHERRY}"/></g>')


def logo() -> str:
    """The mark: one allsort, three layers in a single sweet."""
    return f'<svg class="logo" viewBox="0 0 100 100" aria-hidden="true"><rect width="100" height="100" rx="24" fill="{COBALT}"/>{LOGO}</svg>'


# ---------- what's in a feed ----------

def _factor(node: ast.AST) -> float | None:
    """The plain number a part is multiplied by: 10 in `10 * ctx.engagement(post) * decay`, 0.5 in `0.5 / age`."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        inner = _factor(node.operand)
        return -(inner or 1.0) if isinstance(node.op, ast.USub) else inner
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        found = [f for f in (_factor(node.left), _factor(node.right)) if f is not None]
        return math.prod(found) if found else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return _factor(node.left)
    return None


def ingredients(source: str) -> list[tuple[str, float]]:
    """The named parts a feed's score() adds up, with the number each is multiplied by (1 when there isn't one)."""
    try:
        tree = ast.parse(source or "")
    except (SyntaxError, ValueError):
        return []
    fn = next((x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == "score"), None)
    parts: dict[str, float] = {}
    for node in ast.walk(fn) if fn else ():
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            for k, v in zip(node.value.keys, node.value.values):
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    factor = _factor(v)
                    parts.setdefault(k.value, 1.0 if factor is None else factor)
    return list(parts.items())


def kinds(source: str) -> list[str]:
    return [kind_of(i) for i, _ in enumerate(ingredients(source))]


def how_many(weight: float, top: float, most: int = 7) -> int:
    """Sweets for a part. Square-rooted, so a part worth a tenth of the biggest still shows up beside it."""
    return max(1, round(most * math.sqrt(abs(weight) / top))) if top and weight else 1


def recipe(source: str) -> str:
    """What's in the bag: each part's name, its number and a row of its sweet."""
    parts = ingredients(source)
    top = max((abs(w) for _, w in parts), default=0)
    return "".join(f'<li><span class="part"><span>{escape(name[:1].upper() + name[1:])}</span><span>{w:g}</span></span>'
                   f'{row(kind_of(i), how_many(w, top))}</li>' for i, (name, w) in enumerate(parts))


def handful(terms: dict[str, float], most: int = 5) -> str:
    """A post's own few sweets: which parts of the score earned it its place, in proportion."""
    good = [(i, v) for i, v in enumerate(terms.values()) if v > 0]
    total = sum(v for _, v in good)
    if not total:
        return ""
    out = [kind_of(i) for i, v in good for _ in range(round(most * v / total))]
    return "".join(sweet(k, TILT[n % 4]) for n, k in enumerate(out[:most] or [kind_of(max(good, key=lambda g: g[1])[0])]))
