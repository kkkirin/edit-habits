"""試験。決まり帳あり・なしの AI が同じ粗編を仕上げる計画を書き、本人の完成版と比べる。"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from . import diff, jobs, rules, show, store

ARMS = {"with": "決まり帳あり", "without": "決まり帳なし"}
NEAR_SEC = 1.0  # 場所が合ったとみなす幅


def _dir(name: str) -> Path:
    name = store.find(name, store.projects()) or store.safe_name(name)
    p = store.home() / "exam" / name
    if not (p / "answer.json").exists():
        raise SystemExit(f"試験の案件「{name}」がありません。`kit.py add … --exam` で足してください。")
    return p


def brief(name: str, request: str) -> list[Path]:
    """AI に渡す問題を2つ作る。違いは、決まり帳が付くかどうかだけ。"""
    where, out = _dir(name), []
    name = where.name
    jobs.refuse_overlap(name, True, [store.load(where / f"{k}.json") for k in ("rough", "answer")])
    rough = store.load(where / "rough.json")
    table = "\n".join(show.lines(rough))
    ops = "\n".join(f"- `{k}`：{v}" for k, v in diff.OPS.items())
    book = rules.render(rules.all_rules(), jobs.names_all())
    for arm in ARMS:
        head = f"""# 粗編の仕上げの計画を書いてください

この粗編を、編集者の代わりに仕上げます。実際の編集はせず、**粗編のどこに・何をするか**だけを書きます。
このファイルの外は読まないでください（ほかのファイル・過去の案件・インターネットも）。完成版は探さないでください。

## 頼まれた事
{request or '粗編を、納品できる形に仕上げてください。'}

## 使う言葉（op）
{ops}

- カットを後ろへずらすだけの事は、書きません。
- しない事は書きません。直す所が無ければ、ops は空で構いません。
- 1か所ごとに1行。同じ事を20か所にするなら、20行書きます。

## 返す形（JSON だけ）
```json
{{"ops": [{{"op": "transition", "at": 1200, "why": "場面が変わる", "rule": "決まりの id か、無ければ空"}}]}}
```
`at` は、粗編のコマ番号です。
"""
        extra = f"\n---\n\n{book}\n" if arm == "with" else ""
        p = store.home() / "exam_briefs" / name / f"{arm}.md"
        store.write(p, f"{head}{extra}\n---\n\n## 粗編\n{show.head(rough)}\n\n```\n{table}\n```\n")
        out.append(p)
    return out


def read_plan(path: Path, end: int) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")
    a, b = text.find("{"), text.rfind("}")
    try:
        ops = json.loads(text[a : b + 1])["ops"]
        assert isinstance(ops, list)
    except (ValueError, KeyError, TypeError, AssertionError):
        raise SystemExit(f"答案が、決めた形の JSON ではありません：{path}") from None
    for i, o in enumerate(ops):
        if not isinstance(o, dict) or o.get("op") not in diff.OPS or isinstance(o.get("at"), bool) or not isinstance(o.get("at"), (int, float)):
            raise SystemExit(f"{path.name} の {i + 1} 件目の op か at が正しくありません：{o}")
        if o["at"] != int(o["at"]) or not 0 <= o["at"] <= end:
            raise SystemExit(f"{path.name} の {i + 1} 件目の at は、粗編の中のコマ番号（0〜{end} の整数）ではありません：{o}")
    return ops


def submit(name: str, arm: str, plan: str) -> str:
    """答案を受け取り、答え合わせの前に中身を固める。"""
    where, src = _dir(name), Path(plan).expanduser()
    if arm not in ARMS:
        raise SystemExit("arm は with か without です。")
    if store.load(where / "score.json"):
        raise SystemExit("この試験は、もう答え合わせが済んでいます。答えを見た後の答案は受け取れません。別の案件で試験してください。")
    store.save(where / f"plan_{arm}.json", {"ops": read_plan(src, store.load(where / "rough.json")["end"])})
    seal = hashlib.sha256((where / f"plan_{arm}.json").read_bytes()).hexdigest()[:16]
    seals = store.load(where / "seals.json", {})
    seals[arm] = seal
    store.save(where / "seals.json", seals)
    return seal


def grade(truth: list[dict], plan: list[dict], near: float) -> dict:
    """回数の差と、場所まで合った数。場所は、種類が同じ物を1対1で組み、いちばん多く合う組み方で数える。"""
    want, got = Counter(o["op"] for o in truth), Counter(o["op"] for o in plan)
    hit = 0
    for op in diff.OPS:
        t, p = (sorted(o["at"] for o in rows if o["op"] == op) for rows in (truth, plan))
        i = j = 0
        while i < len(t) and j < len(p):
            if abs(t[i] - p[j]) <= near:
                hit, i, j = hit + 1, i + 1, j + 1
            elif t[i] < p[j]:
                i += 1
            else:
                j += 1
    return {
        "counts": {op: got[op] for op in diff.OPS},
        "gap": sum(abs(want[op] - got[op]) for op in diff.OPS),
        "over": sum(max(0, got[op] - want[op]) for op in diff.OPS),
        "under": sum(max(0, want[op] - got[op]) for op in diff.OPS),
        "hit": hit,
        "plan": len(plan),
        "truth": len(truth),
        "f1": round(2 * hit / (len(plan) + len(truth)), 3) if plan or truth else 1.0,
    }


def score(name: str) -> dict:
    where = _dir(name)
    seals, plans = store.load(where / "seals.json", {}), {}
    for arm in ARMS:
        p = where / f"plan_{arm}.json"
        if not p.exists():
            raise SystemExit(f"「{ARMS[arm]}」の答案がまだです。")
        if hashlib.sha256(p.read_bytes()).hexdigest()[:16] != seals.get(arm):
            raise SystemExit(f"「{ARMS[arm]}」の答案が、受け取った後に変わっています。採点しません。")
        plans[arm] = store.load(p)["ops"]
    rough = store.load(where / "rough.json")
    truth = diff.compare(rough, store.load(where / "answer.json"))["ops"]
    near = NEAR_SEC * rough["fps"]
    out = {"name": name, "truth": dict(Counter(o["op"] for o in truth)), "nothing": grade(truth, [], near)}
    for arm, ops in plans.items():
        out[arm] = grade(truth, ops, near)
    a, b = out["with"], out["without"]
    if a["gap"] < b["gap"] and a["f1"] >= b["f1"]:
        out["result"] = "決まり帳ありの方が、完成版に近い"
    elif a["gap"] > b["gap"] and a["f1"] <= b["f1"]:
        out["result"] = "決まり帳なしの方が、完成版に近い（決まりを見直す）"
    else:
        out["result"] = "はっきりした差は無い（回数と場所で、勝ち負けが分かれたか同じ）"
    if a["gap"] > out["nothing"]["gap"]:
        out["result"] += "。ただし、決まり帳ありでも、何もしない場合より遠い"
    elif "ありの方が" in out["result"] and a["gap"] >= out["nothing"]["gap"] * 0.8:
        why = "（効いたのは主に、足しすぎを止めた事）" if b["over"] - a["over"] > b["under"] - a["under"] else ""
        out["result"] += "。ただし、何もしない場合と大きくは変わらない" + why
    store.save(where / "score.json", out)
    return out


def report(s: dict) -> str:
    rows = [f"# 試験の結果：{s['name']}", "", f"**{s['result']}**", "", "| 直しの種類 | 本人 | 決まり帳あり | 決まり帳なし |", "|---|---|---|---|"]
    for op, label in diff.OPS.items():
        n = [s["truth"].get(op, 0), s["with"]["counts"][op], s["without"]["counts"][op]]
        if any(n):
            rows.append(f"| {label} | {n[0]} | {n[1]} | {n[2]} |")
    a, b, z = s["with"], s["without"], s["nothing"]
    rows += [
        f"| **回数の差の合計**（少ないほど近い） | — | **{a['gap']}** | **{b['gap']}** |",
        f"| うち、足しすぎ | — | {a['over']} | {b['over']} |",
        f"| うち、足りない | — | {a['under']} | {b['under']} |",
        f"| 場所まで合った数（1秒以内） | {a['truth']}件中 | {a['hit']} | {b['hit']} |",
        f"| 場所の合い具合（1が満点） | — | {a['f1']:.2f} | {b['f1']:.2f} |",
        "",
        f"参考：何もしない場合の回数の差は {z['gap']}。",
        "",
        "この試験で分かるのは「何を・どこに・何回するか」が本人に近いかだけです。見た目の良し悪しは、書き出した映像を人が見て決めます。1本の試験なので、たまたまの差もあります。",
    ]
    return "\n".join(rows) + "\n"
