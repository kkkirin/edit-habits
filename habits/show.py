"""シーケンスを、1クリップ1行の短い表にする。AI が読むための形。"""
from __future__ import annotations

from . import roles

STANDARD = {"AE.ADBE Motion", "AE.ADBE Opacity", "AE.ADBE Text"}
DEFAULT = {"scale": 100.0, "pos": [0.5, 0.5], "rot": 0.0}


def _keys(v: dict) -> str:
    rows = [f"{k[0]}:{k[1]}" for k in v["kf"][:5]]
    return "→".join(rows) + ("…" if len(v["kf"]) > 5 else "")


def row(track: str, c: dict) -> str:
    out = [track, f"{c['s']}-{c['e']}", f"{c['e'] - c['s']}f", c.get("kind", "?"), (c.get("name") or "")[:46]]
    if c.get("kind") == "media":
        out.append(f"in{c.get('in')}")
    if c.get("speed", 1) != 1:
        out.append(f"速度x{c['speed']}")
    if c.get("off"):
        out.append("非表示")
    if c.get("blend"):
        out.append(c["blend"])
    text = roles.text_of(c)
    if text:
        out.append(f"「{text[:120]}」")
    if roles.fonts_of(c):
        out.append("<" + ",".join(roles.fonts_of(c)) + ">")
    for key, usual in DEFAULT.items():
        v = roles.motion(c).get(key)
        if isinstance(v, dict) and "kf" in v:
            out.append(f"{key}[{_keys(v)}]")
        elif v is not None and v != usual:
            out.append(f"{key}={v}")
    op = roles.opacity(c)
    if isinstance(op, dict) and "kf" in op:
        out.append(f"opacity[{_keys(op)}]")
    elif op not in (None, 100.0):
        out.append(f"opacity={op}")
    out += ["+" + (f["n"] or f["m"]) for f in c.get("fx", []) if f["m"] not in STANDARD and not f["m"].startswith("Internal")]
    return " ".join(out)[:420]


def lines(seq: dict, a: int = 0, b: int = 10**9, sides: str = "VA", clock: bool = False) -> list[str]:
    """clock を付けると、行の頭に 分:秒:コマ を書く（根拠の時刻を書き写すため）。"""
    out = []
    for side in sides:
        for t in seq[side]:
            name = f"{side}{t['i'] + 1}{'(消音)' if t.get('mute') else ''}"
            for c in t["clips"]:
                if c["s"] < b and c["e"] > a:
                    out.append((c["s"], side == "A", t["i"], row(name, c)))
            for x in t.get("tr", []):
                if x["s"] < b and x["e"] > a:
                    out.append((x["s"], side == "A", t["i"], f"{name} {x['s']}-{x['e']} つなぎ {x['n']}"))
    if "V" in sides:
        out += [(c["s"], False, 99, f"字幕 {c['s']}-{c['e']} 「{(c['t'] or '')[:120]}」") for c in seq.get("cap", []) if c["s"] < b and c["e"] > a]
    return [(roles.tc(r[0], seq["fps"]) + " " if clock else "") + r[3] for r in sorted(out, key=lambda r: r[:3])]


def head(seq: dict) -> str:
    size = "x".join(str(x) for x in seq.get("size", []))
    return f"{seq['name']}｜{size}｜{seq['fps']}fps｜{seq['sec']}秒（{seq['end']}コマ）"
