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


def _flat(seq: dict) -> list[dict]:
    return [c for _, c in roles.live(seq) if roles.is_picture(c) or roles.is_text(c)]


def _match(a: list[dict], b: list[dict]) -> list[tuple[int, int]]:
    """同じ素材どうしを組にする。ぴったり同じ物が先、次に使う所が重なる近い物。"""
    index = defaultdict(list)
    for i, x in enumerate(a):
        index[(x["name"], roles.is_text(x))].append(i)
    order = sorted(range(len(b)), key=lambda j: b[j]["s"])
    used, done, pairs = set(), set(), []
    for step in ("same", "near"):
        for j in order:
            if j in done:
                continue
            y, best = b[j], None
            for i in index[(y["name"], roles.is_text(y))]:
                if i in used:
                    continue
                x = a[i]
                if step == "same":
                    if (x["s"], x["e"], x["in"]) != (y["s"], y["e"], y["in"]):
                        continue
                    cost = 0.0
                else:
                    overlap = min(x["in"] + x["e"] - x["s"], y["in"] + y["e"] - y["s"]) - max(x["in"], y["in"])
                    if overlap <= 0 and x["kind"] == "media" and not roles.is_still(x):
                        continue
                    cost = abs(x["in"] - y["in"]) + abs(x["s"] - y["s"]) * 0.05
                if best is None or cost < best[0]:
                    best = (cost, i)
            if best:
                used.add(best[1])
                done.add(j)
                pairs.append((best[1], j))
    return pairs


def _still_frame(c: dict) -> dict:
    return {k: v for k, v in roles.motion(c).items() if k in ("pos", "scale", "rot") and not isinstance(v, dict)}


def _move_keys(c: dict) -> str:
    return json.dumps({k: roles.moving_keys(roles.motion(c).get(k)) for k in ("pos", "scale", "scale_w", "rot")})


def _effects(c: dict) -> set[str]:
    return {f["m"] for f in c.get("fx", []) if f["m"] not in ("AE.ADBE Motion", "AE.ADBE Opacity", "AE.ADBE Text", "AE.ADBE Graphic Group")}


def compare(rough: dict, final: dict) -> dict:
    """返す物：ops＝直しの一覧（at は粗編のコマ）、same＝長さがそのままの絵、pictures＝組にできた絵。"""
    a, b = _flat(rough), _flat(final)
    pairs = _match(a, b)
    ops: list[dict] = []
    same = matched = 0
    shift = sorted((b[j]["s"], a[i]["s"] - b[j]["s"]) for i, j in pairs)

    def to_rough(f: int) -> int:
        """完成版のコマを、いちばん近い前の素材のずれを使って、粗編のコマに直す。"""
        d = 0
        for s, move in shift:
            if s > f:
                break
            d = move
        return max(0, f + d)

    def add(op: str, at: int, what: str) -> None:
        ops.append({"op": op, "at": int(at), "what": (what or "")[:80]})

    for i, j in pairs:
        x, y = a[i], b[j]
        length = x["e"] - x["s"] != y["e"] - y["s"]
        if roles.is_text(x):
            if length or roles.text_of(x) != roles.text_of(y):
                add("text_edit", x["s"], roles.text_of(y) or y["name"])
            continue
        matched += 1
        if length or x["in"] != y["in"]:
            add("trim", x["s"], y["name"])
        else:
            same += 1
        if x.get("speed", 1) != y.get("speed", 1):
            add("speed", x["s"], y["name"])
        if roles.moves(y) and _move_keys(x) != _move_keys(y):
            add("zoom", x["s"], y["name"])
        elif _still_frame(x) != _still_frame(y) and _still_frame(y):
            before = {**{"pos": [0.5, 0.5], "scale": 100.0, "rot": 0.0}, **_still_frame(x)}
            if any(before.get(k) != v for k, v in _still_frame(y).items()):
                add("transform", x["s"], y["name"])
        for m in sorted(_effects(y) - _effects(x)):
            add("effect", x["s"], m)
    used_a, used_b = {i for i, _ in pairs}, {j for _, j in pairs}
    names = {x["name"] for x in a if not roles.is_text(x)}
    for i, x in enumerate(a):
        if i not in used_a:
            add("text_delete" if roles.is_text(x) else "delete", x["s"], roles.text_of(x) or x["name"])
    for j, y in enumerate(b):
        if j in used_b:
            continue
        at = to_rough(y["s"])
        if roles.is_text(y):
            add("text_add", at, roles.text_of(y) or y["name"])
            continue
        add("cut" if y["name"] in names else "insert", at, y["name"])
        if roles.moves(y):
            add("zoom", at, y["name"])
    old = [to_rough(x["cut"]) for x in roles.picture_transitions(final)]
    had = [x["cut"] for x in roles.picture_transitions(rough)]
    for at, x in zip(old, roles.picture_transitions(final)):
        near = next((h for h in had if abs(h - at) <= 12), None)
        if near is None:
            add("transition", at, x["n"])
        else:
            had.remove(near)
    ops.sort(key=lambda o: (o["at"], o["op"]))
    return {"ops": ops, "same": same, "pictures": matched, "rough": len(a), "final": len(b)}
