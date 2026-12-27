"""本人の直し（赤入れ）。今の好みとして、過去の手癖より強く扱う。"""
from __future__ import annotations

import datetime
from collections import Counter

from . import rules, store


def path():
    return store.home() / "fixes.json"


def all_fixes() -> list[dict]:
    return store.load(path(), [])


def add(project: str, text: str, kind: str, at: str, rule: str) -> dict:
    if not text.strip() or not kind.strip():
        raise SystemExit("直しの文（--text）と、種類（--kind）が要ります。")
    if rule and rule not in {r["id"] for r in rules.all_rules()}:
        raise SystemExit(f"決まり「{rule}」がありません。先に `kit.py rule` で足してください。")
    rows = all_fixes()
    row = {"no": len(rows) + 1, "date": datetime.date.today().isoformat(), "project": project, "at": at, "text": text.strip(), "kind": kind.strip(), "rule": rule}
    store.save(path(), rows + [row])
    return row


def link(no: int, rule: str) -> None:
    if rule != "この回だけ" and rule not in {r["id"] for r in rules.all_rules()}:
        raise SystemExit(f"決まり「{rule}」がありません。")
    rows = all_fixes()
    hit = [r for r in rows if r["no"] == no]
    if not hit:
        raise SystemExit(f"{no}番の直しがありません。")
    hit[0]["rule"] = rule
    store.save(path(), rows)


def waiting() -> list[dict]:
    """まだ決まりにしていない直し。"""
    return [r for r in all_fixes() if not r["rule"]]


def summary() -> str:
    rows = all_fixes()
    if not rows:
        return "直しは、まだ1件もありません。"
    out = [f"直し {len(rows)}件（決まりにしていない物 {len(waiting())}件）"]
    for kind, n in Counter(r["kind"] for r in rows).most_common():
        jobs = len({r["project"] for r in rows if r["kind"] == kind})
        out.append(f"  {n}件・{jobs}案件  {kind}")
    out += [f"  未：{r['no']}番 {r['project']} {r['at']}「{r['text'][:60]}」" for r in waiting()[:20]]
    return "\n".join(out)
