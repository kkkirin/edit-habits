"""案件を探す・足す・数える。"""
from __future__ import annotations

import os
import re
import stat
import sys
from collections import Counter
from pathlib import Path

from . import ae_read, measure, pr_read, roles, rules, store

AUTOSAVE = re.compile(r"auto-?save|自動保存", re.I)
SKIP = {"node_modules", ".git", ".venv", "__pycache__", "Adobe Premiere Pro Video Previews", "Adobe Premiere Pro Audio Previews"}


def missing_reason(p: Path) -> str:
    """中身が手元に無い（クラウドにだけある）ファイルを見分ける。開くと勝手に落ちてくるため。"""
    s = p.stat()
    if s.st_size == 0:
        return "0バイト（空か、クラウドにだけある）"
    if sys.platform == "win32":
        flags = getattr(s, "st_file_attributes", 0)
        if flags & (0x1000 | 0x40000 | 0x400000):
            return "クラウドにだけある"
    elif getattr(s, "st_blocks", 1) == 0 and stat.S_ISREG(s.st_mode):
        return "クラウドにだけある"
    return ""


def find(folders: list[str]) -> list[dict]:
    out = []
    for folder in folders:
        root = Path(folder).expanduser()
        if not root.is_dir():
            raise SystemExit(f"フォルダがありません：{folder}\n外付けやクラウドのドライブなら、つながっているかを本人に聞いてください。")
        for d, subs, files in os.walk(root):
            subs[:] = sorted(x for x in subs if x not in SKIP)
            for f in sorted(files):
                if f.startswith("._") or not f.lower().endswith((".prproj", ".aep")):
                    continue
                p = Path(d) / f
                try:
                    s, why = p.stat(), missing_reason(p)
                except OSError:
                    continue
                out.append({"path": str(p), "kind": p.suffix[1:].lower(), "size": s.st_size, "time": int(s.st_mtime), "auto": bool(AUTOSAVE.search(str(p.relative_to(root)))), "missing": why})
    return out


def versions(prproj: str) -> list[Path]:
    """その .prproj の自動保存を、古い順に返す。粗編の時点を探すために使う。"""
    p = Path(prproj).expanduser()
    out = []
    for d in p.parent.iterdir():
        if d.is_dir() and AUTOSAVE.search(d.name):
            out += [f for f in d.glob("*.prproj") if re.match(re.escape(p.stem) + r"(-{1,2}[0-9a-f]|\.prproj)", f.name, re.I)]
    return sorted(out, key=lambda f: f.stat().st_mtime)


def first_whole(rows: list[tuple]) -> tuple | None:
    """本編が最後までつながった最初の版。（本数, 秒, …）を古い順に受け取り、中身は見ずに長さだけで選ぶ。"""
    if not rows or not rows[-1][1]:
        return None
    pick = next(r for r in rows if abs(r[1] - rows[-1][1]) <= rows[-1][1] * 0.1 + 0.05)
    return pick if pick[:2] != rows[-1][:2] else None


def split(ref: str) -> tuple[str, str]:
    """「ファイル::シーケンス名」を分ける。"""
    path, _, seq = ref.partition("::")
    p = Path(path).expanduser()
    if not p.is_file():
        raise SystemExit(f"ファイルがありません：{path}")
    why = missing_reason(p)
    if why:
        raise SystemExit(f"中身が手元にありません（{why}）。先に手元へ落としてください：{path}")
    return str(p), seq


def _prints(seq: dict) -> Counter:
    """編集の指紋。絵の並びの中身（絵が無ければ文字）を、重なった回数ごと持つ。"""
    pics = Counter(f"{c['name']}|{c['in']}|{c['e'] - c['s']}" for _, c in roles.pictures(seq))
    return pics or Counter(f"{roles.text_of(c) or c['name']}|{c['s']}|{c['e'] - c['s']}" for c in roles.words(seq))


def _job_prints(where: Path) -> list[Counter]:
    return [_prints(store.load(f)) for f in sorted(where.glob("*.json")) if f.name == "rough.json" or f.name.startswith(("final_", "answer"))]


def refuse_overlap(name: str, exam: bool, seqs: list[dict]) -> None:
    """学習と試験に同じ編集が入っていたら止める。別名の保存や自動保存でも、カットの半分以上が同じなら同じ物とみなす。"""

    def same(theirs: list[Counter]) -> bool:
        return any(p and t and (p & t).total() * 2 >= min(p.total(), t.total()) for p in mine for t in theirs)

    mine = [_prints(s) for s in seqs]
    for other, job in store.projects().items():
        if other != name and bool(job.get("exam")) != exam and same(_job_prints(store.home() / ("tables" if exam else "exam") / other)):
            raise SystemExit(f"「{name}」と「{other}」は、カットの半分以上が同じです。学習と試験に同じ編集を使うと、答えを見た試験になります。")
    if exam:
        for other, prints in store.load(store.home() / "learned.json", {}).items():
            if same([Counter(p) for p in prints]):
                raise SystemExit(f"今の決まり帳には、同じ編集（「{other}」）から数えた決まりが入っています。別の案件を試験にしてください。")


def _count(where: Path, finish_only: bool) -> None:
    """案件の表から、癖の数を取り直す。"""
    seqs, docs = ([store.load(f) for f in sorted(where.glob(p))] for p in ("final_*.json", "ae_*.json"))
    base = store.load(where / "rough.json")
    if not seqs and not docs:
        return
    parts = [measure.own_part(measure.premiere(s), base) if finish_only else measure.premiere(s) for s in seqs]
    parts += [measure.after_effects(d) for d in docs]
    if base and seqs:
        parts.append(measure.finishing(base, seqs[0]))
    names = measure.names_used(seqs, docs, base if finish_only else None)
    store.save(where / "measures.json", {"v": measure.VERSION, "metrics": measure.merge(parts), "names": names})


def learn() -> tuple[int, int, int]:
    """学習の案件を全部数え直して、決まりの下書きを作る。どの編集から数えたかも残す（後で試験に使わせないため）。"""
    used = {}
    for name, job in store.projects().items():
        if not job.get("exam"):
            where = store.home() / "tables" / name
            _count(where, bool(job.get("finish_only")))
            used[name] = [dict(p) for p in _job_prints(where)]
    done = rules.draft()
    if any(r["source"] in ("数えた", "AIの観察") and r.get("edited") for r in rules.all_rules()):
        # 書き直した決まりは、消した案件から来ているかもしれない
        for name, prints in store.load(store.home() / "learned.json", {}).items():
            used[name] = used.get(name, []) + [p for p in prints if p not in used.get(name, [])]
    store.save(store.home() / "learned.json", used)
    return done


def add(name: str, final: list[str], rough: str, ae: list[str], genre: str, exam: bool, finish_only: bool = False) -> dict:
    """案件を1つ足す。元のファイルは読むだけで、触らない。"""
    label, jobs = name.strip(), store.projects()
    name = store.find(label, jobs) or store.safe_name(label)
    if name in jobs and jobs[name].get("label", name) != label:
        raise SystemExit(f"「{label}」は、もうある案件「{jobs[name].get('label', name)}」と同じ置き場になります。別の名前にしてください。")
    if not final and not ae:
        raise SystemExit("--final（完成版の .prproj）か --ae（.aep）を、1つは指定してください。")
    if finish_only and not (rough and final):
        raise SystemExit("--finish-only（人からもらった粗編を仕上げた案件）には、--final と --rough の両方が要ります。")
    if exam and not (rough and len(final) == 1):
        raise SystemExit("試験には、粗編（--rough）と完成版（--final）が1つずつ要ります。")
    if name in jobs and bool(jobs[name].get("exam")) != exam:
        raise SystemExit(f"「{name}」は、もう{'試験' if jobs[name].get('exam') else '学習'}に使っています。学習と試験の両方には使えません。")
    seqs = [pr_read.read(*split(r)) for r in final]
    base = pr_read.read(*split(rough)) if rough else None
    docs = [ae_read.read(split(a)[0]) for a in ae]
    same = [n for n, j in jobs.items() if n != name and bool(j.get("exam")) != exam and set(j["files"]) & {split(r)[0] for r in final}]
    if same:
        raise SystemExit(f"同じファイルを「{same[0]}」でも使っています。学習と試験に同じ物を使うと、答えを見た試験になります。")
    refuse_overlap(name, exam, seqs + ([base] if base else []))
    where = store.home() / ("exam" if exam else "tables") / name
    for f in where.glob("*.json"):
        if f.name.startswith(("final_", "ae_", "rough")):
            f.unlink()  # 同じ案件を足し直した時に、前の表を残さない
    if exam:
        store.save(where / "rough.json", base)
        store.save(where / "answer.json", seqs[0])
    else:
        for i, s in enumerate(seqs):
            store.save(where / f"final_{i + 1}.json", s)
        if base:
            store.save(where / "rough.json", base)
        for i, d in enumerate(docs):
            store.save(where / f"ae_{i + 1}.json", d)
        _count(where, finish_only)
    files = [split(r)[0] for r in final] + ([split(rough)[0]] if rough else []) + [split(a)[0] for a in ae]
    jobs[name] = {"label": label, "finish_only": finish_only, "files": files, "genre": genre, "exam": exam, "rough": bool(rough), "final": len(final), "ae": len(ae)}
    store.save_projects(jobs)
    return {"name": name, "seqs": seqs, "rough": base, "ae": docs}


def names_all() -> dict:
    """学習に使った案件ぜんぶの、よく使う名前。"""
    out: dict[str, dict] = {"fonts": {}, "effects": {}, "blend": {}}
    for m in rules.collect()[0].values():
        for key in out:
            for n, c in m["names"].get(key, []):
                out[key][n] = out[key].get(n, 0) + c
    return {k: sorted(v.items(), key=lambda t: -t[1])[:12] for k, v in out.items()}


def publish_rules() -> Path:
    """決まり帳の読む用の1枚（my/rules.md）を作り直す。"""
    p = store.home() / "rules.md"
    store.write(p, rules.render(rules.all_rules(), names_all()))
    return p
