"""Premiere の .prproj を、Premiere を開かずに表（辞書）にする。読むだけで、保存はしない。"""
from __future__ import annotations

import xml.etree.ElementTree as ET

import py_premiere
from py_premiere.xml import document as _doc

TICKS = 254016000000

# 標準の項目は、画面の言葉（日本語・英語など）でなく並び順で名前を付ける
MOTION = ["pos", "scale", "scale_w", "uniform", "rot", "anchor"]


def _allow_read_only() -> None:
    """py-premiere は「保存し直して元と同じになるか」を確かめ、合わない物を断る。

    ここでは保存しないので、その確かめを外す。同じ ID が2つ入った物は最初の1つを使う。
    """
    if getattr(_doc.PremiereDocument, "_habits_read_only", False):
        return
    original = _doc.PremiereDocument.__init__

    def init(self, root, framing):
        seen: dict[str, set] = {"ObjectID": set(), "ObjectUID": set()}
        dropped = []
        for el in root:
            for attr, known in seen.items():
                value = el.get(attr)
                if value is None:
                    continue
                if value in known:
                    el.attrib.pop(attr)
                    dropped.append((el, attr, value))
                known.add(value)
        original(self, root, framing)
        for el, attr, value in dropped:
            el.set(attr, value)

    def from_bytes(cls, data):
        xml, framing = _doc.decompress_prproj(data)
        return cls(ET.fromstring(xml), framing)

    _doc.PremiereDocument.__init__ = init
    _doc.PremiereDocument.from_bytes = classmethod(from_bytes)
    _doc.PremiereDocument._habits_read_only = True


_allow_read_only()


def _try(fn, default=None):
    """壊れた項目が1つあっても、残りは読む。"""
    try:
        return fn()
    except Exception:  # noqa: BLE001 - 部品の側の例外は種類が決まっていない
        return default


def _frame(t, tb: int) -> int:
    return round(t.ticks / tb)


def _value(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, float):
        return round(v, 3)
    if isinstance(v, (list, tuple)):
        return [round(x, 4) if isinstance(x, (int, float)) else str(x) for x in v]
    return v[:80] if isinstance(v, str) else v


def _params(comp, tb: int, origin: int) -> dict:
    match = _try(lambda: comp.match_name) or ""
    out: dict = {}
    for i, p in enumerate(comp.properties):
        key = _try(lambda: p.display_name) or f"#{i}"
        if match == "AE.ADBE Motion" and i < len(MOTION):
            key = MOTION[i]
        elif match == "AE.ADBE Opacity" and i == 0:
            key = "opacity"
        text = _try(lambda: p.text)
        if isinstance(text, str) and text.strip() and not text.startswith("{"):
            out[key] = {"text": text.strip()[:400], "font": _try(lambda: p.font_family)}
            continue
        keys = _try(lambda: list(p.keys) if p.is_time_varying else [], [])
        if keys:
            rows = []
            for k in keys[:60]:
                kind = _try(lambda: p.get_interpolation_at_key(k).name)
                rows.append([round((k.ticks - origin) / tb), _try(lambda: _value(p.get_value_at_key(k))), kind])
            out[key] = {"kf": rows}
            continue
        v = _try(lambda: p.value)
        if v is not None and not (isinstance(v, str) and len(v) > 60):
            out[key] = _value(v)
    return out


def _kind(item) -> str:
    if item.is_sequence:
        return "nest"
    if item.is_mgt:
        return "mogrt"
    if item.is_adjustment_layer:
        return "adj"
    if getattr(item, "generator_type", None):
        return "gen"
    return "media" if item.media_path else "graphic"


def _clip(c, tb: int) -> dict:
    d = {"s": _frame(c.start, tb), "e": _frame(c.end, tb), "name": _try(lambda: c.name) or ""}
    d["in"] = _try(lambda: _frame(c.in_point, tb), 0)
    speed = _try(lambda: c.speed, 1)
    if speed is not None and abs(speed - 1) > 1e-6:
        d["speed"] = round(speed, 4)
    if _try(lambda: c.is_disabled):
        d["off"] = True
    blend = _try(lambda: c.blend_mode.name)
    if blend and blend.upper() != "NORMAL":
        d["blend"] = blend
    item = _try(lambda: c.project_item)
    if item is not None:
        d["kind"] = _try(lambda: _kind(item), "?")
    origin = _try(lambda: c.in_point.ticks, 0)
    fx = []
    for comp in _try(lambda: list(c.components), []):
        row = {"m": _try(lambda: comp.match_name) or "", "n": _try(lambda: comp.display_name) or ""}
        p = _try(lambda: _params(comp, tb, origin), {})
        if p:
            row["p"] = p
        fx.append(row)
    if fx:
        d["fx"] = fx
    if any(isinstance(v, dict) and "text" in v for f in fx for v in f.get("p", {}).values()):
        d["kind"] = "text" if d.get("kind") != "mogrt" else "mogrt"
    d.setdefault("kind", "?")
    return d


def _track(t, tb: int) -> dict:
    d = {"i": t.index, "clips": [_clip(c, tb) for c in t.clips], "tr": []}
    if _try(lambda: t.is_muted):
        d["mute"] = True
    for x in _try(lambda: list(t.transitions), []):
        row = _try(lambda: {"n": x.name, "s": _frame(x.start, tb), "e": _frame(x.end, tb), "cut": _frame(x.cut_point, tb)})
        if row:
            d["tr"].append(row)
    return d


def _sequence(s) -> dict:
    tb = s.timebase
    o = {"name": s.name, "fps": round(TICKS / tb, 3), "size": list(_try(lambda: s.frame_size) or []), "end": _frame(s.end, tb)}
    o["sec"] = round(o["end"] / o["fps"], 2)
    o["V"] = [_track(t, tb) for t in s.video_tracks]
    o["A"] = [_track(t, tb) for t in s.audio_tracks]
    o["cap"] = []
    for ct in _try(lambda: list(s.caption_tracks), []):
        o["cap"] += _try(lambda: [{"s": _frame(c.start, tb), "e": _frame(c.end, tb), "t": c.text} for c in ct.captions], [])
    return o


def _count(s) -> int:
    return sum(_try(lambda: len(list(t.clips)), 0) for t in s.video_tracks)


def list_sequences(path: str) -> list[dict]:
    """シーケンスの名前・長さ・絵の本数だけを見る（速い）。"""
    out = []
    for s in py_premiere.parse(path).project.sequences:
        sec = _try(lambda: round(s.end.seconds, 1), 0)
        out.append({"name": s.name, "sec": sec, "clips": _count(s)})
    return out


def read(path: str, seq: str = "") -> dict:
    """1つのシーケンスを読む。seq が空なら、絵の本数がいちばん多い物。"""
    found = list(py_premiere.parse(path).project.sequences)
    if not found:
        raise SystemExit(f"シーケンスがありません：{path}")
    if seq:
        hit = [s for s in found if s.name == seq] or [s for s in found if seq in s.name]
        if not hit:
            raise SystemExit("その名前のシーケンスがありません。ある物：" + " / ".join(s.name for s in found[:30]))
        if len(hit) > 1:
            raise SystemExit("名前が当てはまるシーケンスが2つ以上あります：" + " / ".join(s.name for s in hit[:30]))
        chosen = hit[0]
    else:
        chosen = max(found, key=_count)
    return _sequence(chosen)
