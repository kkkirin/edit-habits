"""After Effects の .aep を、AE を開かずに表（辞書）にする。読むだけ。"""
from __future__ import annotations

import py_aep


def _try(fn, default=None):
    """壊れた項目が1つあっても、残りは読む。"""
    try:
        return fn()
    except Exception:  # noqa: BLE001 - 部品の側の例外は種類が決まっていない
        return default


def _num(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return round(v, 3)
    if isinstance(v, (list, tuple)):
        return [_num(x) for x in v][:4]
    return None


def _enum(x):
    return getattr(x, "name", None) or (str(x) if x is not None else None)


def _ease(e):
    return round(e[0].influence, 1) if e else None


def _prop(q, fr: float) -> dict:
    o = {"n": _try(lambda: q.name), "m": q.match_name}
    keys = _try(lambda: list(q.keyframes), []) or []
    if keys:
        # [コマ, 値, 入りの形, 出の形, 入りの影響, 出の影響]
        o["kf"] = [
            [
                round(k.time * fr),
                _num(_try(lambda: k.value)),
                _enum(_try(lambda: k.in_interpolation_type)),
                _enum(_try(lambda: k.out_interpolation_type)),
                _try(lambda: _ease(k.in_temporal_ease)),
                _try(lambda: _ease(k.out_temporal_ease)),
            ]
            for k in keys[:80]
        ]
    x = _try(lambda: q.expression)
    if x and _try(lambda: q.expression_enabled, True):
        o["x"] = x[:300]
    return o


def _walk(group, fr: float, depth: int = 0) -> list[dict]:
    out = []
    for q in group:
        if hasattr(q, "keyframes") and hasattr(q, "value"):
            r = _try(lambda: _prop(q, fr))
            if r and ("kf" in r or "x" in r):
                out.append(r)
        elif depth < 6:
            out += _try(lambda: _walk(q, fr, depth + 1), [])
    return out


def _font(layer):
    for q in _try(lambda: list(layer.text), []):
        if q.match_name == "ADBE Text Document":
            v = q.value or (q.keyframes[0].value if q.keyframes else None)
            return {"t": str(v.text)[:200], "font": _try(lambda: str(v.font)), "size": _try(lambda: round(v.font_size, 1))}
    return None


def _layer(l, fr: float) -> dict:
    o = {"n": _try(lambda: l.name) or "", "ty": type(l).__name__.replace("Layer", "")}
    o["in"] = _try(lambda: round(l.in_point * fr))
    o["out"] = _try(lambda: round(l.out_point * fr))
    for key, attr in (("mb", "motion_blur"), ("d3", "three_d_layer"), ("adj", "adjustment_layer"), ("null", "null_layer"), ("guide", "guide_layer")):
        if _try(lambda: getattr(l, attr)):
            o[key] = 1
    if _try(lambda: l.enabled) is False:
        o["off"] = 1
    blend = _enum(_try(lambda: l.blending_mode))
    if blend and blend != "NORMAL":
        o["blend"] = blend
    if o["ty"] == "Text":
        text = _try(lambda: _font(l))
        if text:
            o["text"] = text
    props, fx = [], []
    for q in l:
        match = _try(lambda: q.match_name, "")
        if match == "ADBE Effect Parade":
            for e in q:
                if _try(lambda: e.enabled, True):
                    fx.append({"m": _try(lambda: e.match_name), "n": _try(lambda: e.name), "p": _try(lambda: _walk(e, fr), [])[:40]})
        elif match != "ADBE Marker":
            if hasattr(q, "keyframes"):
                r = _try(lambda: _prop(q, fr))
                if r and ("kf" in r or "x" in r):
                    props.append(r)
            else:
                props += _try(lambda: _walk(q, fr), [])
    if props:
        o["p"] = props
    if fx:
        o["fx"] = fx
    return o


def read(path: str) -> dict:
    project = py_aep.parse(path).project
    comps = []
    for c in project.compositions:
        fr = c.frame_rate or 30
        comps.append({"n": c.name, "w": c.width, "h": c.height, "fr": round(fr, 3), "dur": round(c.duration * fr), "L": [_try(lambda: _layer(l, fr), {"n": "?", "ty": "?"}) for l in c.layers]})
    return {"comps": comps}
