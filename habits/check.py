"""出す前の点検。自分の新しい編集を、その人の過去の幅と比べる。出るのは「見直す所」で、間違いとは限らない。"""
from __future__ import annotations

import re

from . import measure, roles, rules

TEMP = re.compile(r"_adpp|preview|ダミー|dummy|sample|透かし|watermark|仮(?:素材|音|ナレ|テロップ|_|$)", re.I)
MEMO = re.compile(r"作業中|制作中|差し替え|してください|未調整|撮影予定|確認中|TODO|TBD|FIXME", re.I)


def habits(found: dict) -> list[tuple[str, bool, str]]:
    """過去の案件の幅から外れた所。比べる案件が3つ未満の項目は、判定しない。"""
    past, out = rules.collect()[0], []
    for key, m in found.items():
        area, form, label, unit = measure.METRICS[key]
        vals = [v for v in (measure.value(p["metrics"][key]) for p in past.values() if key in p["metrics"]) if v is not None]
        now = measure.value(m)
        if len(vals) < 3 or now is None:
            continue
        lo, hi = min(vals), max(vals)
        if form == "rate":
            over = m["n"] - hi * m["d"]
            under = lo * m["d"] - m["n"]
            ok = over <= max(2, m["d"] * 0.05) and under <= max(2, m["d"] * 0.05)
            text = f"{label} 今回 {m['n']}/{m['d']}（{now:.0%}）、過去 {lo:.0%}〜{hi:.0%}"
        else:
            ok = lo * 0.7 <= now <= hi * 1.4
            text = f"{label} 今回 {rules._num(now, unit)}、過去 {rules._num(lo, unit)}〜{rules._num(hi, unit)}"
        where = "" if ok or not m.get("ex") else "　例：" + "、".join(m["ex"][:4])
        out.append((key, ok, text + where))
    return out


def _holes(seq: dict) -> list[int]:
    """12コマ以下だけ、何も映っていない所（頭と尻の2秒は見ない）。"""
    spans = sorted((c["s"], c["e"]) for _, c in roles.live(seq) if c.get("kind") != "adj")
    out, end, edge = [], None, round(seq["fps"] * 2)
    for s, e in spans:
        if end is not None and 0 < s - end <= 12 and end >= edge and s <= seq["end"] - edge:
            out.append(end)
        end = e if end is None else max(end, e)
    return out


def leftovers(seq: dict) -> list[tuple[str, bool, str]]:
    """だれの編集でも、残っていたら困る物。"""
    fps, live = seq["fps"], roles.live(seq)

    def places(frames: list[int]) -> str:
        return "　" + " ".join(roles.tc(f, fps) for f in frames[:8]) if frames else ""

    temp = [c["s"] for _, c in live if TEMP.search(c.get("name") or "")]
    memo = [c["s"] for _, c in live if MEMO.search(roles.text_of(c))]
    holes = _holes(seq)
    return [
        ("temp", not temp, f"仮の素材らしい名前 {len(temp)}本{places(temp)}"),
        ("memo", not memo, f"メモらしい文字 {len(memo)}枚{places(memo)}"),
        ("holes", not holes, f"12コマ以下の何も映らない所 {len(holes)}か所{places(holes)}"),
    ]
