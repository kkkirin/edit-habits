"""クリップを「絵・文字・それ以外」に分け、見えている物だけを取り出す。"""
from __future__ import annotations

import re
from collections import defaultdict

TEXT_IMAGE = re.compile(r"telop|テロップ|字幕|肩書|caption|subtitle|lower.?third|title|タイトル|logo|ロゴ", re.I)
STILL = re.compile(r"\.(jpe?g|png|psd|ai|tiff?|bmp|gif|heic|webp)$", re.I)
ALPHA = re.compile(r"\.(png|psd|ai|gif|webp|aep)\b", re.I)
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
    """下の絵を隠す絵。透ける物（重ね方・不透明度・透過のある画像）と小窓は、隠さないとみなす。
    素材の大きさは分からないので、小窓は「真ん中に無い」か「40％より小さい」で見分ける（4K素材を50％で置いた物は全面とみなす）。"""
    if c.get("blend") or opacity(c) not in (None, 100, 100.0) or ALPHA.search(c.get("name") or ""):
        return False
    size = motion(c).get("scale", 100.0)
    return motion(c).get("pos", [0.5, 0.5]) == [0.5, 0.5] and (isinstance(size, dict) or size >= 40)


def picture_transitions(seq: dict) -> list[dict]:
    """両側に絵があり、上の絵に隠れていないつなぎだけ（字や1枚だけの出し入れは数えない）。"""
    pics = pictures(seq)
    ends = {(i, c["e"]) for i, c in pics}
    starts = {(i, c["s"]) for i, c in pics}

    def near(where: set, i: int, cut: int) -> bool:
        return any((i, cut + d) in where for d in (-1, 0, 1))

    def hidden(i: int, x: dict) -> bool:
        at = x["s"]
        for s, e in sorted((c["s"], c["e"]) for k, c in pics if k > i and c["e"] > x["s"] and c["s"] < x["e"] and _hides(c)):
            if s > at:
                return False
            at = max(at, e)
        return at >= x["e"]

    return [x for i, x in transitions(seq) if near(ends, i, x["cut"]) and near(starts, i, x["cut"]) and not hidden(i, x)]


def fades_alone(seq: dict, i: int, c: dict) -> bool:
    """この絵の頭か尻に、隣の絵とつながらない（片側だけの）つなぎが付いているか。"""
    track = next(t for t in seq["V"] if t["i"] == i)
    clips = [x for x in track["clips"] if x is not c and not x.get("off")]
    for x in track.get("tr", []):
        head = abs(x["cut"] - c["s"]) <= 1 or x["s"] == c["s"]
        tail = abs(x["cut"] - c["e"]) <= 1 or x["e"] == c["e"]
        if (head and not any(abs(o["e"] - c["s"]) <= 1 for o in clips)) or (tail and not any(abs(o["s"] - c["e"]) <= 1 for o in clips)):
            return True
    return False


def tc(frame: int, fps: float) -> str:
    """分:秒:コマ。"""
    n = max(1, round(fps))
    return f"{frame // n // 60:02d}:{frame // n % 60:02d}:{frame % n:02d}"
