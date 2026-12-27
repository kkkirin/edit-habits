"""ふだんの頼み事でも決まり帳が読まれるよう、AI の道具置き場に入口（SKILL.md）を置く。"""
from __future__ import annotations

import sys
from pathlib import Path

from . import store

MARK = "<!-- edit-habits kit -->"
PLACES = {"claude": ".claude/skills", "codex": ".agents/skills"}


def text() -> str:
    kit, my = store.KIT, store.home()
    return f"""---
name: edit-habits
description: この人の過去の編集から作った決まり帳。Premiere Pro や After Effects で、編集・粗編の仕上げ・テロップ・動き・直しを本人の代わりにする時に、作る前と出す前に使う。「仕上げて」「テロップ入れて」「いつもの感じで」「ここ直して」で使う。
---
{MARK}

1. 作る前に `{my / 'rules.md'}` を全部読む。上にある決まりほど強い。
2. 手順は `{kit / 'guide' / 'edit.md'}` に従う。道具は `"{sys.executable}" "{kit / 'kit.py'}"` で動かす（PowerShell では、頭に `& ` を付ける）。
3. 本人に直しを言われたら、直した後に、その言葉を決まり帳に足す（同じ手順書の「直しを言われたら」）。
"""


def install(which: list[str], base: Path | None = None) -> list[Path]:
    out = []
    for name in which:
        p = (base or Path.home()) / PLACES[name] / "edit-habits" / "SKILL.md"
        if p.exists() and MARK not in p.read_text(encoding="utf-8"):
            raise SystemExit(f"同じ名前の別の物があるので、上書きしません：{p}")
        store.write(p, text())
        out.append(p)
    return out
