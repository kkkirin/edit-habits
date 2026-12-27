"""決まり帳。決まりは1件ずつ、根拠と外れた例を付けて残す。"""
from __future__ import annotations

from . import measure, store

# 上ほど強い。ぶつかったら上に従う
SOURCES = ["本人の答え", "直し", "数えた", "AIの観察"]
AREAS = {"flow": "進め方", "cut": "カット", "finish": "粗編の仕上げ", "text": "文字", "motion": "動き", "sound": "音", "color": "色と光", "ae": "After Effects"}
NEED = ["id", "area", "when", "do", "count", "evidence", "misses", "confidence", "source"]


def path():
    return store.home() / "rules.json"


def all_rules() -> list[dict]:
    return store.load(path(), [])


def _num(v: float, unit: str) -> str:
    text = f"{v:.0f}" if abs(v) >= 10 or v == int(v) else f"{v:.1f}" if abs(v) >= 1 else f"{v:.2f}"
    return text + unit


def collect() -> tuple[dict, dict]:
    """学習に使う案件だけの、案件ごとの数。試験の案件は入れない。"""
    rows, jobs = {}, store.projects()
    for name, job in jobs.items():
        if job.get("exam"):
            continue
        m = store.load(store.home() / "tables" / name / "measures.json")
        if m and m.get("v") != measure.VERSION:
            raise SystemExit("道具の数え方が新しくなりました。先に、数え直してください：python kit.py learn")
        if m:
            rows[name] = m
    return rows, jobs


def draft_one(key: str, per: dict[str, dict]) -> dict | None:
    """数の1種類から、決まりの下書きを1件作る。案件が3つ未満なら、確かさは必ず低。"""
    area, form, label, unit = measure.METRICS[key]
    vals = {p: measure.value(m) for p, m in per.items()}
    vals = {p: v for p, v in vals.items() if v is not None}
    if not vals:
        return None
    lo, hi, k = min(vals.values()), max(vals.values()), len(vals)
    if form == "rate":
        n, d = sum(per[p]["n"] for p in vals), sum(per[p]["d"] for p in vals)
        share = n / d
        few = d < 10
        each = "、".join(f"{p} {per[p]['n']}/{per[p]['d']}" for p in vals)
        if few:
            do, odd = f"{label}は、まだ {n}/{d} しか数えていない。決まりとしては使わない（参考）", []
        elif share <= 0.1 and hi <= 0.25:
            do, odd = f"{label}は、ほぼ0。指示が無ければ、しない", [f"{p} {per[p]['n']}/{per[p]['d']}" for p, v in vals.items() if v > 0.05]
        elif share >= 0.9 and lo >= 0.75:
            do, odd = f"{label}は、ほぼ全部。指示が無ければ、いつもこうする", [f"{p} {per[p]['n']}/{per[p]['d']}" for p, v in vals.items() if v < 0.95]
        elif hi - lo <= 0.15 and k >= 3:
            do, odd = f"{label}は、どの案件でも {lo:.0%}〜{hi:.0%}" + ("（どの版を粗編にしたかでも変わるので、目安）" if area == "finish" else "。この幅に収める"), []
        else:
            do, odd = f"{label}は、案件で変わる（{lo:.0%}〜{hi:.0%}）。始める前に、似た案件の数に合わせる", []
        steady, count = "案件で変わる" not in do, f"全体で {n}/{d}（{share:.0%}）。案件ごと：{each}"
        evidence = [e for p in vals for e in per[p].get("ex", [])[:2]][:6] or list(vals)[:6]
        steady = steady and not few
    else:
        q = {p: measure.quart(per[p]["values"]) for p in vals}
        do = f"{label}は、{_num(lo, unit)}だった。1案件だけの数なので、目安" if k == 1 else f"{label}は、0。指示が無ければ、足さない" if hi == 0 and k >= 2 and key.startswith("add_") else f"{label}は、案件ごとの真ん中で {_num(lo, unit)}{'' if lo == hi else '〜' + _num(hi, unit)}。1つの数に決めず、似た案件の幅から選ぶ"
        count = "案件ごとの（4分の1・真ん中・4分の3）：" + "、".join(f"{p}（{_num(a, unit)}・{_num(b, unit)}・{_num(c, unit)}）" for p, (a, b, c) in q.items())
        evidence, odd = list(vals)[:6], []
        steady, few = hi <= max(lo, 1e-9) * 1.5, False
    confidence = "低" if k < 3 else "高" if steady and k >= 4 else "中" if steady else "低"
    misses = "、".join(odd) if odd else "数が少なく、まだ分からない" if few else f"まだ{k}案件だけで、外れる案件があるかは分からない" if k < 3 else "数えた範囲では無し" if steady else "案件ごとの差が大きい（1つの数にできない）"
    return {"id": f"auto-{key}", "area": area, "when": "いつも（案件の種類で分けていない）", "do": do, "count": count, "evidence": evidence, "misses": misses, "confidence": confidence, "source": "数えた", "projects": sorted(vals)}


def draft() -> tuple[int, int, int]:
    """数から下書きを作り直す。人や AI が書き直した決まり（edited）は、上書きしない。"""
    rows, _ = collect()
    old = all_rules()
    kept = [r for r in old if not r["id"].startswith("auto-") or r.get("edited")]
    have = {r["id"] for r in kept}
    new = []
    for key in measure.METRICS:
        per = {p: m["metrics"][key] for p, m in rows.items() if key in m["metrics"]}
        if per and f"auto-{key}" not in have:
            r = draft_one(key, per)
            if r:
                new.append(r)
    store.save(path(), kept + new)
    return len(new), len(kept), len(rows)


def lint(rules: list[dict]) -> list[str]:
    """決まりの書き方の点検。返す物が空なら合格。"""
    bad, seen = [], set()
    exams = [n for n, j in store.projects().items() if j.get("exam")]
    for i, r in enumerate(rules):
        name = r.get("id") or f"{i + 1}番目"
        for k in NEED:
            if not r.get(k):
                bad.append(f"{name}：「{k}」がありません")
        if name in seen:
            bad.append(f"{name}：同じ id が2つあります")
        seen.add(name)
        if r.get("source") not in SOURCES:
            bad.append(f"{name}：source は {'・'.join(SOURCES)} のどれか")
        if r.get("area") not in AREAS:
            bad.append(f"{name}：area は {'・'.join(AREAS)} のどれか")
        if r.get("confidence") not in ("高", "中", "低"):
            bad.append(f"{name}：confidence は 高・中・低 のどれか")
        if r.get("source") == "数えた" and not any(ch.isdigit() for ch in str(r.get("count", ""))):
            bad.append(f"{name}：「数えた」なのに、数がありません")
        body = " ".join(str(r.get(k, "")) for k in ("when", "do", "count", "evidence", "misses", "projects"))
        for e in exams:
            if e in body:
                bad.append(f"{name}：試験の案件「{e}」が入っています（試験にならないので外す）")
    return bad


def add(rule: dict) -> str:
    rules = all_rules()
    old = next((r for r in rules if r["id"] == rule.get("id")), None)
    rule = {**rule, "edited": True}
    trial = [r for r in rules if r is not old] + [rule]
    bad = [b for b in lint(trial) if b.startswith(f"{rule.get('id')}：")]
    if bad or not rule.get("id"):
        raise SystemExit("決まりを足せません。\n" + "\n".join(bad or ["「id」がありません"]))
    store.save(path(), trial)
    return "直しました" if old else "足しました"


def ordered(rules: list[dict]) -> list[dict]:
    rank = {"高": 0, "中": 1, "低": 2}
    return sorted(rules, key=lambda r: (SOURCES.index(r["source"]), list(AREAS).index(r["area"]), rank[r["confidence"]]))


def render(rules: list[dict], names: dict | None = None) -> str:
    """AI が作業の前に読む1枚。"""
    out = ["# 編集の決まり帳", "", "上にある物ほど強い。ぶつかったら上に従う。**足す・消す・変える前に「この人はここでそうするか」を引き、決まりに無ければ、手を動かさずに提案する。**", ""]
    for src in SOURCES:
        rows = [r for r in ordered(rules) if r["source"] == src]
        if not rows:
            continue
        out += [f"## {src}", ""]
        for area, label in AREAS.items():
            part = [r for r in rows if r["area"] == area]
            if part:
                out.append(f"### {label}")
                for r in part:
                    out.append(f"- **{r['do']}**［{r['id']}・確かさ {r['confidence']}］")
                    out.append(f"  - 場面：{r['when']}／数え：{r['count']}／外れ：{r['misses']}")
                out.append("")
    if names:
        out += ["## よく使う物（名前だけ。使えという決まりではない）", ""]
        for key, label in (("fonts", "書体"), ("effects", "エフェクト"), ("blend", "重ね方")):
            if names.get(key):
                out.append(f"- {label}：" + "、".join(f"{n}（{c}）" for n, c in names[key]))
        out.append("")
    return "\n".join(out)
