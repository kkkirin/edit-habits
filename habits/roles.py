"""クリップを「絵・文字・それ以外」に分け、見えている物だけを取り出す。"""
from __future__ import annotations

import re
from collections import defaultdict

TEXT_IMAGE = re.compile(r"telop|テロップ|字幕|肩書|caption|subtitle|lower.?third|title|タイトル|logo|ロゴ", re.I)
STILL = re.compile(r"\.(jpe?g|png|psd|ai|tiff?|bmp|gif|heic|webp)$", re.I)
OPAQUE = re.compile(r"\.(mp4|m4v|mts|m2ts|mpe?g|wmv|jpe?g|bmp)$", re.I)
SEE_THROUGH = re.compile(r"key|キー|crop|クロップ|matte|マット|mask|マスク|wipe|ワイプ", re.I)
DISSOLVE = re.compile(r"ディゾルブ|フェード|dissolve|fade", re.I)
AE_LINK = re.compile(r"\.aep\b", re.I)


def texts_of(c: dict) -> list[dict]:
    return [v for f in c.get("fx", []) for v in f.get("p", {}).values() if isinstance(v, dict) and "text" in v]


def text_of(c: dict) -> str:
    return " / ".join(v["text"].replace("\r", " ").replace("\n", " ") for v in texts_of(c))


def fonts_of(c: dict) -> list[str]:
    return sorted({v["font"] for v in texts_of(c) if v.get("font")})


def is_text(c: dict) -> bool:
    if c.get("kind") in ("text", "mogrt", "caption"):
        return True
    return bool(c.get("kind") in ("media", "graphic") and TEXT_IMAGE.search(c.get("name") or ""))


def is_picture(c: dict) -> bool:
    return c.get("kind") in ("media", "nest") and not is_text(c)


def is_still(c: dict) -> bool:
    return bool(STILL.search(c.get("name") or ""))


def live(seq: dict, side: str = "V") -> list[tuple[int, dict]]:
    """消音・非表示でない物を (段, クリップ) で返す。"""
    return [(t["i"], c) for t in seq[side] if not t.get("mute") for c in t["clips"] if not c.get("off")]


def pictures(seq: dict) -> list[tuple[int, dict]]:
    return [(i, c) for i, c in live(seq) if is_picture(c)]


def words(seq: dict) -> list[dict]:
    """文字のクリップと、キャプションの段の両方。"""
    out = [c for _, c in live(seq) if is_text(c)]
    out += [{"s": c["s"], "e": c["e"], "name": c["t"] or "", "kind": "caption"} for c in seq.get("cap", [])]
    return sorted(out, key=lambda c: (c["s"], c["e"]))


def shots(seq: dict) -> list[tuple[int, int, dict]]:
    """いちばん上に見えている絵で区切った、カットの並び [(頭, 尻, クリップ)]。"""
    pics = pictures(seq)
    marks = sorted({f for _, c in pics for f in (c["s"], c["e"])})
    starts = defaultdict(list)
    for i, c in pics:
        starts[c["s"]].append((i, c))
    active: list[tuple[int, dict]] = []
    out: list[tuple[int, int, dict]] = []
    for a, b in zip(marks, marks[1:]):
        active = [(i, c) for i, c in active if c["e"] > a] + starts[a]
        if not active:
            continue
        top = max(active, key=lambda t: t[0])[1]
        if out and out[-1][2] is top and out[-1][1] == a:
            out[-1] = (out[-1][0], b, top)
        else:
            out.append((a, b, top))
    return out


def motion(c: dict) -> dict:
    for f in c.get("fx", []):
        if f["m"] == "AE.ADBE Motion":
            return f.get("p", {})
    return {}


def opacity(c: dict):
    for f in c.get("fx", []):
        if f["m"] == "AE.ADBE Opacity":
            return f.get("p", {}).get("opacity")
    return None


def moving_keys(v) -> list:
    """値が変わるキーだけを返す（同じ値が並ぶだけのキーは、動きではない）。"""
    keys = v.get("kf", []) if isinstance(v, dict) else []
    values = [k[1] for k in keys]
    return keys if any(x != values[0] for x in values[1:]) else []


def moves(c: dict) -> bool:
    return any(moving_keys(motion(c).get(k)) for k in ("pos", "scale", "scale_w", "rot"))


def transitions(seq: dict) -> list[tuple[int, dict]]:
    return [(t["i"], x) for t in seq["V"] if not t.get("mute") for x in t.get("tr", [])]


def _hides(c: dict) -> bool:
    """下の絵を、確かに隠す絵。透過を持てない形式（mp4・jpg など）で、抜き・切り抜き・重ね方・不透明度・小窓のどれも無い物だけ。
    .mov や入れ子は透けている事があり、ファイルからは分からないので、隠すとみなさない。"""
    if not OPAQUE.search(c.get("name") or "") or c.get("blend") or opacity(c) not in (None, 100, 100.0):
        return False
    if any(SEE_THROUGH.search(f"{f['m']} {f['n']}") for f in c.get("fx", [])):
        return False
    size = motion(c).get("scale", 100.0)
    return motion(c).get("pos", [0.5, 0.5]) == [0.5, 0.5] and (isinstance(size, dict) or size >= 40)


def _hidden(pics: list[tuple[int, dict]], i: int, a: int, b: int) -> bool:
    """i 段の a〜b コマが、上の段の絵で全部隠れているか。"""
    at = a
    for s, e in sorted((c["s"], c["e"]) for k, c in pics if k > i and c["e"] > a and c["s"] < b and _hides(c)):
        if s > at:
            return False
        at = max(at, e)
    return at >= b


def joints(seq: dict) -> list[tuple[int, int]]:
    """同じ段で絵と絵がじかに隣り合う、見えている切れ目 [(段, コマ)]。"""
    pics = pictures(seq)
    starts = {(i, c["s"] + d) for i, c in pics for d in (-1, 0, 1)}
    return sorted({(i, c["e"]) for i, c in pics if (i, c["e"]) in starts and not _hidden(pics, i, c["e"] - 1, c["e"] + 1)})


def all_transitions(seq: dict) -> list[dict]:
    """絵に付いた、見えているつなぎ。left・right は両側の絵（片側だけの出し入れなら、無い側は None）。"""
    pics, out = pictures(seq), []
    for i, x in transitions(seq):
        left = next((c for k, c in pics if k == i and abs(c["e"] - x["cut"]) <= 1), None)
        right = next((c for k, c in pics if k == i and abs(c["s"] - x["cut"]) <= 1), None)
        if (left or right) and not _hidden(pics, i, x["s"], x["e"]):
            out.append({**x, "i": i, "left": left, "right": right})
    return out


def picture_transitions(seq: dict) -> list[dict]:
    """両側に絵があるつなぎだけ（字や1枚だけの出し入れは数えない）。"""
    return [x for x in all_transitions(seq) if x["left"] and x["right"]]


def faded_alone(seq: dict) -> set[int]:
    """隣の絵とつながらずに、溶けて出るか消える絵（id の集まり）。"""
    return {id(x["left"] or x["right"]) for x in all_transitions(seq) if not (x["left"] and x["right"]) and DISSOLVE.search(x["n"] or "")}


def tc(frame: int, fps: float) -> str:
    """分:秒:コマ。"""
    n = max(1, round(fps))
    return f"{frame // n // 60:02d}:{frame // n % 60:02d}:{frame % n:02d}"
