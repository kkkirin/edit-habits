"""粗編と完成版を比べ、「何を・どこに・いくつ」したかを出す。"""
from __future__ import annotations

import json
from collections import defaultdict

from . import roles

# 直しの種類。試験の答案も、この言葉で書く
OPS = {
    "trim": "カットの長さか、使う所を変えた",
    "cut": "1つの素材を割って増やした",
    "insert": "粗編に無い絵を足した",
    "delete": "粗編の絵を消した",
    "transition": "つなぎ（ディゾルブなど）を足した",
    "zoom": "絵に、位置・大きさ・回転の動きを付けた",
    "transform": "動かさずに、位置・大きさ・回転を変えた",
    "speed": "速度を変えた",
    "effect": "色やぼかしなどのエフェクトを足した",
    "text_add": "文字を足した",
    "text_edit": "文字の中身か出る長さを変えた",
    "text_delete": "文字を消した",
}


START = {"pos": [0.5, 0.5], "scale": 100.0, "rot": 0.0}


def _span(c: dict) -> tuple[float, float]:
    """素材のどこからどこまでを使ったか。Premiere の「入り」は、速度を変えた後のコマで入っている。"""
    k = c.get("speed", 1) or 1
    a, b = c["in"] * k, (c["in"] + c["e"] - c["s"]) * k
    return min(a, b), max(a, b)


def _overlap(x: dict, y: dict) -> float:
    (a, b), (c, d) = _span(x), _span(y)
    return min(b, d) - max(a, c)


def _loose(c: dict) -> bool:
    """使う所に意味が無い物（写真など）。"""
    return c["kind"] not in ("media", "nest") or roles.is_still(c)


def _same_part(x: dict, y: dict) -> bool:
    if _loose(x):
        return True
    near = 0 if x.get("speed", 1) == y.get("speed", 1) else max(abs(x.get("speed", 1)), abs(y.get("speed", 1)), 1)
    return all(abs(p - q) <= near for p, q in zip(_span(x), _span(y)))


def _match(a: list[dict], b: list[dict]) -> list[tuple[int, int]]:
    """絵を、並び順を守って組にする（全体が後ろへずれても、同じ素材を取り違えない）。残りは、使う所が近い物どうし。"""

    def key(c: dict) -> tuple:
        return c["name"], c["in"], c["e"] - c["s"], c.get("speed", 1), _move_keys(c)

    def value(p: tuple, q: tuple, x: dict, y: dict) -> int:
        if p[0] != q[0] or (not _loose(x) and _overlap(x, y) <= 0):
            return 0
        return 10 + 3 * (p[1] == q[1]) + 3 * (p[2] == q[2]) + (p[3] == q[3]) + 2 * (p[4] == q[4])

    ka, kb, pairs = [key(c) for c in a], [key(c) for c in b], []
    lo, hi_a, hi_b = 0, len(a), len(b)
    while lo < min(hi_a, hi_b) and ka[lo] == kb[lo]:
        pairs.append((lo, lo))
        lo += 1
    while hi_a > lo and hi_b > lo and ka[hi_a - 1] == kb[hi_b - 1]:
        hi_a, hi_b = hi_a - 1, hi_b - 1
        pairs.append((hi_a, hi_b))
    where = defaultdict(list)
    for j in range(lo, hi_b):
        where[kb[j][0]].append(j)
    wide = hi_b - lo + 1
    prev, steps = [0] * wide, []
    for i in range(lo, hi_a):
        got = {j - lo: v for j in where[ka[i][0]] if (v := value(ka[i], kb[j], a[i], b[j]))}
        row, step = [0] * wide, bytearray(wide)
        for j in range(1, wide):
            best, how = (prev[j], 1) if prev[j] >= row[j - 1] else (row[j - 1], 2)
            v = got.get(j - 1)
            if v and prev[j - 1] + v > best:
                best, how = prev[j - 1] + v, 3
            row[j], step[j] = best, how
        prev = row
        steps.append(step)
    i, j = hi_a - lo, hi_b - lo
    while i and j:
        how = steps[i - 1][j]
        if how == 3:
            i, j = i - 1, j - 1
            pairs.append((lo + i, lo + j))
        elif how == 1:
            i -= 1
        else:
            j -= 1
    left_a, left_b = set(range(len(a))) - {i for i, _ in pairs}, set(range(len(b))) - {j for _, j in pairs}
    rest = [(-value(ka[i], kb[j], a[i], b[j]), abs(a[i]["s"] - b[j]["s"]), i, j) for j in left_b for i in left_a if ka[i][0] == kb[j][0]]
    for v, _, i, j in sorted(rest):
        if v and i in left_a and j in left_b:
            left_a.remove(i)
            left_b.remove(j)
            pairs.append((i, j))
    return pairs


def _words_of(c: dict) -> str:
    return roles.text_of(c) or c.get("name") or ""


def _match_words(a: list[dict], b: list[dict], to_rough) -> list[tuple[int, int]]:
    """文字を組にする。同じ文が先、次に同じ時間に出ている同じ種類の物。"""
    rows = []
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            if x["kind"] != y["kind"]:
                continue
            s, e = to_rough(y["s"]), to_rough(y["s"]) + y["e"] - y["s"]
            if _words_of(x) == _words_of(y):
                rows.append((0, abs(x["s"] - s) + abs(x["e"] - e), i, j))
            elif min(x["e"], e) - max(x["s"], s) > 0.5 * min(x["e"] - x["s"], e - s):
                rows.append((1, abs(x["s"] - s) + abs(x["e"] - e), i, j))
    used_a, used_b, pairs = set(), set(), []
    for _, _, i, j in sorted(rows):
        if i not in used_a and j not in used_b:
            used_a.add(i)
            used_b.add(j)
            pairs.append((i, j))
    return pairs


def _still_frame(c: dict) -> dict:
    return {**START, **{k: v for k, v in roles.motion(c).items() if k in START and not isinstance(v, dict)}}


def _move_keys(c: dict) -> str:
    return json.dumps({k: roles.moving_keys(roles.motion(c).get(k)) for k in ("pos", "scale", "scale_w", "rot")})


def _effects(c: dict) -> set[str]:
    return {f["m"] for f in c.get("fx", []) if f["m"] not in ("AE.ADBE Motion", "AE.ADBE Opacity", "AE.ADBE Text", "AE.ADBE Graphic Group")}


def compare(rough: dict, final: dict) -> dict:
    """返す物：ops＝直しの一覧（at は粗編のコマ、of は元になった粗編の絵の番号。新しい絵なら None）、
    pictures＝粗編の絵の本数、same_length・same_part＝そのうち、長さ・使う所がそのままの本数。"""
    a, b = ([c for _, c in sorted(roles.pictures(s), key=lambda t: (t[1]["s"], t[0]))] for s in (rough, final))
    pairs = _match(a, b)
    ops: list[dict] = []
    same_length = same_part = 0
    shift = sorted((b[j]["s"], a[i]["s"] - b[j]["s"]) for i, j in pairs)

    def to_rough(f: int) -> int:
        """完成版のコマを、いちばん近い前の素材のずれを使って、粗編のコマに直す。"""
        d = 0
        for s, move in shift:
            if s > f:
                break
            d = move
        return min(max(0, f + d), rough["end"])

    def add(op: str, at: int, what: str, of: int | None = None) -> None:
        ops.append({"op": op, "at": int(at), "what": (what or "")[:80], "of": of})

    def changes(x: dict | None, y: dict, at: int, of: int | None) -> None:
        old = x or {"fx": []}
        if x and x.get("speed", 1) != y.get("speed", 1):
            add("speed", at, y["name"], of)
        if roles.moves(y) and _move_keys(old) != _move_keys(y):
            add("zoom", at, y["name"], of)
        elif x and not roles.moves(y) and _still_frame(x) != _still_frame(y):
            add("transform", at, y["name"], of)
        if x:
            for m in sorted(_effects(y) - _effects(x)):
                add("effect", at, m, of)

    for i, j in pairs:
        x, y = a[i], b[j]
        length, part = x["e"] - x["s"] == y["e"] - y["s"], _same_part(x, y)
        same_length += length
        same_part += part
        if not part or (not length and (_loose(x) or x.get("speed", 1) == y.get("speed", 1))):
            add("trim", x["s"], y["name"], i)
        changes(x, y, x["s"], i)
    used_a, used_b = {i for i, _ in pairs}, {j for _, j in pairs}
    for i, x in enumerate(a):
        if i not in used_a:
            add("delete", x["s"], x["name"], i)
    for j, y in enumerate(b):
        if j in used_b:
            continue
        at = to_rough(y["s"])
        parents = [(-_overlap(x, y), abs(x["s"] - at), i) for i, x in enumerate(a) if x["name"] == y["name"] and (_loose(x) or _overlap(x, y) > 0)]
        of = min(parents)[2] if parents else None
        add("insert" if of is None else "cut", at, y["name"], of)
        changes(None if of is None else a[of], y, at, of)
    wa, wb = roles.words(rough), roles.words(final)
    pairs = _match_words(wa, wb, to_rough)
    for i, j in pairs:
        x, y = wa[i], wb[j]
        if x["e"] - x["s"] != y["e"] - y["s"] or _words_of(x) != _words_of(y):
            add("text_edit", x["s"], _words_of(y))
    used_a, used_b = {i for i, _ in pairs}, {j for _, j in pairs}
    for i, x in enumerate(wa):
        if i not in used_a:
            add("text_delete", x["s"], _words_of(x))
    for j, y in enumerate(wb):
        if j not in used_b:
            add("text_add", to_rough(y["s"]), _words_of(y))
    had = [x["cut"] for x in roles.picture_transitions(rough)]
    for x in roles.picture_transitions(final):
        at = to_rough(x["cut"])
        near = next((h for h in had if abs(h - at) <= 12), None)
        if near is None:
            add("transition", at, x["n"])
        else:
            had.remove(near)
    ops.sort(key=lambda o: (o["at"], o["op"]))
    return {"ops": ops, "same_length": same_length, "same_part": same_part, "pictures": len(a), "final": len(b)}
