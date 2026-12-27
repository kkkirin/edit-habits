"""粗編と完成版を比べ、「何を・どこに・いくつ」したかを出す。"""
from __future__ import annotations

import json
from bisect import bisect_left, bisect_right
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
        return c["name"], c["in"], c["e"] - c["s"], c.get("speed", 1), _move_keys(c), sorted(_effects(c))

    ka, kb, pairs = [key(c) for c in a], [key(c) for c in b], []
    sa, sb, la = [_span(c) for c in a], [_span(c) for c in b], [_loose(c) for c in a]

    def value(i: int, j: int) -> int:
        """組にしてよい度合い。ぴったり同じ物は、近い物をいくつ組にするより優先する。"""
        p, q = ka[i], kb[j]
        if p[0] != q[0] or (not la[i] and (sb[j][1] <= sa[i][0] or sb[j][0] >= sa[i][1])):
            return 0
        if p[:5] == q[:5]:
            return 1000 + (p[5] == q[5])
        return 10 + 3 * (p[1] == q[1]) + 3 * (p[2] == q[2]) + (p[3] == q[3]) + 2 * (p[4] == q[4])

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
        got = {j - lo: v for j in where[ka[i][0]] if (v := value(i, j))}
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
    names = defaultdict(list)
    for i in left_a:
        names[ka[i][0]].append(i)
    rest = [(-v, abs(a[i]["s"] - b[j]["s"]), i, j) for j in left_b for i in names[kb[j][0]] if (v := value(i, j))]
    for _, _, i, j in sorted(rest):
        if i in left_a and j in left_b:
            left_a.remove(i)
            left_b.remove(j)
            pairs.append((i, j))
    return pairs


def _words_of(c: dict) -> str:
    return roles.text_of(c) or c.get("name") or ""


def _match_words(a: list[dict], b: list[dict], to_rough) -> list[tuple[int, int]]:
    """文字を組にする。同じ時間に出ている同じ文、同じ時間の別の文（書きかえ）、離れた所の同じ文、の順。"""
    when = [(to_rough(y["s"]), to_rough(y["s"]) + y["e"] - y["s"]) for y in b]
    same, rows = defaultdict(list), []
    for i, x in enumerate(a):
        same[(x["kind"], _words_of(x))].append(i)
    order = sorted(range(len(a)), key=lambda i: a[i]["s"])
    starts, longest = [a[i]["s"] for i in order], max((x["e"] - x["s"] for x in a), default=0)

    def far(i: int, j: int) -> int:
        return abs(a[i]["s"] - when[j][0]) + abs(a[i]["e"] - when[j][1])

    for j, y in enumerate(b):
        s, e = when[j]
        for i in order[bisect_left(starts, s - longest) : bisect_left(starts, e)]:
            x = a[i]
            if x["kind"] == y["kind"] and min(x["e"], e) - max(x["s"], s) > 0.5 * min(x["e"] - x["s"], e - s):
                rows.append((0 if _words_of(x) == _words_of(y) else 1, far(i, j), i, j))
        rows += [(2, far(i, j), i, j) for i in same[(y["kind"], _words_of(y))]]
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
    rows = [sorted(roles.pictures(s), key=lambda t: (t[1]["s"], t[0])) for s in (rough, final)]
    a, b = ([c for _, c in r] for r in rows)
    pairs = paired = _match(a, b)
    ops: list[dict] = []
    same_length = same_part = 0
    shift = sorted((b[j]["s"], a[i]["s"] - b[j]["s"]) for i, j in pairs)
    shift_at = [s for s, _ in shift]

    def to_rough(f: int) -> int:
        """完成版のコマを、いちばん近い前の素材のずれを使って、粗編のコマに直す。"""
        k = bisect_right(shift_at, f)
        d = shift[k - 1][1] if k else 0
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
    pieces = defaultdict(list)
    for i, j in pairs:
        pieces[i].append(b[j])

    def split_of(i: int, y: dict) -> bool:
        """元の1本を割った残りか。同じ所をもう一度使った物は、割ったのではなく、新しく足した絵。"""
        x, there = a[i], pieces[i]
        if _loose(x):
            return sum(c["e"] - c["s"] for c in there) + y["e"] - y["s"] <= x["e"] - x["s"]
        low, high = _span(y)
        return _overlap(x, y) > 0 and all(_overlap(c, y) <= 0.5 * (high - low) for c in there)

    for i, x in enumerate(a):
        if i not in used_a:
            add("delete", x["s"], x["name"], i)
    for j, y in enumerate(b):
        if j in used_b:
            continue
        at = to_rough(y["s"])
        parents = [(-_overlap(x, y), abs(x["s"] - at), i) for i, x in enumerate(a) if x["name"] == y["name"] and split_of(i, y)]
        of = min(parents)[2] if parents else None
        if of is not None:
            pieces[of].append(y)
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
    had = [x["cut"] for x in roles.all_transitions(rough)]
    origin = {id(b[j]): rows[0][i] for i, j in paired}
    for x in roles.all_transitions(final):
        at = to_rough(x["cut"])
        near = next((h for h in had if abs(h - at) <= 12), None)
        if near is None:
            add("transition", at, x["n"])
            left, right = (origin.get(id(c)) if c else None for c in (x["left"], x["right"]))
            if left and right and left[0] == right[0] and abs(left[1]["e"] - right[1]["s"]) <= 1:
                ops[-1]["joint"] = (left[0], left[1]["e"])  # 粗編にも、もともとあった切れ目
        else:
            had.remove(near)
    ops.sort(key=lambda o: (o["at"], o["op"]))
    return {"ops": ops, "same_length": same_length, "same_part": same_part, "pictures": len(a), "final": len(b)}
