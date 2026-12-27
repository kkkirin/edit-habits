#!/usr/bin/env python3
"""edit-habits の入口。使い方は `python kit.py -h`、AI 向けの手順は AGENTS.md。"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENV = HERE / ".venv"
PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def setup(video: bool) -> int:
    """専用の Python 環境を、このフォルダの中だけに作る。"""
    if sys.version_info < (3, 10):
        print("Python 3.10 以上が要ります。今：" + sys.version.split()[0])
        return 1
    if not PY.exists():
        print("専用の環境を作っています…")
        subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
    files = ["requirements.txt"] + (["requirements-video.txt"] if video else [])
    cmd = [str(PY), "-m", "pip", "install", "-q", "--disable-pip-version-check"]
    for f in files:
        cmd += ["-r", str(HERE / f)]
    if subprocess.run(cmd).returncode:
        print("部品を入れられませんでした。上の英語の行を読んで直してください。")
        return 1
    print("入りました。次：python kit.py doctor")
    return 0


def reenter() -> None:
    """専用の環境の外から呼ばれたら、中の Python で呼び直す。"""
    if os.environ.get("EDIT_HABITS_NO_VENV") or Path(sys.prefix).resolve() == VENV.resolve():
        return
    if not PY.exists():
        raise SystemExit("まだ準備ができていません。先に：python kit.py setup")
    env = {**os.environ, "PYTHONUTF8": "1"}
    raise SystemExit(subprocess.run([str(PY), str(HERE / "kit.py"), *sys.argv[1:]], env=env).returncode)


def cmd_doctor(a) -> int:
    from habits import demo

    return demo.doctor()


def cmd_scan(a) -> int:
    from habits import jobs, store

    rows = jobs.find(a.folder)
    store.save(store.home() / "scan.json", rows)
    use = [r for r in rows if not r["auto"] and not r["missing"]]
    print(f"見つかった編集データ {len(rows)}本：使える {len(use)}・自動保存 {sum(r['auto'] for r in rows)}・手元に中身が無い {sum(bool(r['missing']) and not r['auto'] for r in rows)}")
    groups: dict[str, list[dict]] = {}
    for r in use:
        groups.setdefault(str(Path(r["path"]).parent), []).append(r)
    for folder, part in sorted(groups.items(), key=lambda g: -max(r["time"] for r in g[1]))[: a.limit]:
        print(f"\n{folder}")
        for r in sorted(part, key=lambda r: -r["time"])[:8]:
            print(f"  {r['size'] // 1000:>7}KB  {Path(r['path']).name}")
        if len(part) > 8:
            print(f"  ほか {len(part) - 8}本")
    if len(groups) > a.limit:
        print(f"\nほか {len(groups) - a.limit} フォルダ（全部は my/scan.json）")
    return 0


def cmd_seqs(a) -> int:
    from habits import jobs, pr_read

    path, _ = jobs.split(a.prproj)
    for s in sorted(pr_read.list_sequences(path), key=lambda s: -s["clips"]):
        print(f"絵の段のクリップ {s['clips']:>5}本  {s['sec']:>8}秒  {s['name']}")
    return 0


def cmd_versions(a) -> int:
    from habits import jobs, pr_read

    path, _, seq = a.prproj.partition("::")
    found, rows = jobs.versions(path), []
    if not found:
        print("この .prproj の自動保存は見つかりません。粗編のファイルか、複製しておいたシーケンスを探してください。")
        return 0
    for p in found:
        if jobs.missing_reason(p):
            print(f"（手元に中身が無い）{p.name}")
            continue
        top = max((s for s in pr_read.list_sequences(str(p)) if not seq or s["name"] == seq), key=lambda s: s["clips"], default=None)
        if top:
            rows.append((top["clips"], top["sec"], top["name"], p))
            print(f"{top['clips']:>5}本 {top['sec']:>8}秒 {top['name']}  ←  {p}")
    pick = jobs.first_whole(rows)
    if pick:
        print(f"\n粗編の候補（長さが最後の版の±10％に入った、最初の版）：{pick[3]}::{pick[2]}")
        if pick[0] >= rows[-1][0] * 0.98:
            print("この候補は、絵の本数がもう完成とほぼ同じです。粗編として渡された時点に近い、もっと前の版が無いかも見てください。")
    elif seq:
        print(f"「{seq}」の粗編の候補は、自動保存の中に見つかりません（完成に近い長さの版が、最後の版と同じ物だけ）。途中でシーケンスの名前が変わったかもしれないので、::以下を省いて試してください。それでも無ければ、粗編のファイルを探してください。")
    return 0


def _size(s: dict) -> str:
    from habits import roles

    return f"{s['name']} {s['sec']}秒・絵 {len(roles.pictures(s))}本・文字 {len(roles.words(s))}枚"


def cmd_add(a) -> int:
    from habits import jobs

    r = jobs.add(a.name, a.final or [], a.rough, a.ae or [], a.genre, a.exam, a.finish_only)
    if a.exam:
        print(f"試験の案件「{r['name']}」を足しました。完成版の中身は、答え合わせまで表示しません。")
        return 0
    for s in r["seqs"]:
        print("完成版：" + _size(s))
    if r["rough"]:
        print("粗編：" + _size(r["rough"]))
    for d in r["ae"]:
        print(f"AE：コンポ {len(d['comps'])}・層 {sum(len(c['L']) for c in d['comps'])}")
    print("別の案件も足したら：python kit.py learn")
    return 0


def cmd_remove(a) -> int:
    import shutil

    from habits import store

    jobs = store.projects()
    name = store.find(a.name, jobs)
    if name is None:
        raise SystemExit(f"案件「{a.name}」がありません。ある物：{'、'.join(jobs) or 'なし'}")
    if a.name.strip() not in (name, jobs[name].get("label", name)):
        raise SystemExit(f"「{a.name}」はありません。「{jobs[name].get('label', name)}」の事なら、その名前で指定してください。")
    job = jobs.pop(name)
    target = store.home() / ("exam" if job.get("exam") else "tables") / name
    for folder in (target, store.home() / "exam_briefs" / name):
        if folder.is_dir():
            shutil.rmtree(folder)
    store.save_projects(jobs)
    print(f"「{name}」の表を消しました（元の編集データは触っていません）。決まりを数え直すには：python kit.py learn")
    return 0


def cmd_learn(a) -> int:
    from habits import jobs

    new, kept, n = jobs.learn()
    if not n:
        raise SystemExit("学習に使う案件がありません。先に `kit.py add` で足してください。")
    p = jobs.publish_rules()
    print(f"{n}案件から、数えた決まりの下書き {new}件（書き直し済みで残した物 {kept}件）。")
    if n < 3:
        print("案件が3つ未満なので、数えた決まりの確かさは全部「低」です。直しを足して育ててください。")
    print(f"読む：{p}")
    return 0


def cmd_rule(a) -> int:
    from habits import jobs, rules

    data = json.loads(Path(a.file).read_text(encoding="utf-8-sig"))
    for r in data if isinstance(data, list) else [data]:
        print(rules.add(r), r["id"])
    jobs.publish_rules()
    return 0


def cmd_rules(a) -> int:
    from habits import rules

    book = rules.all_rules()
    bad = rules.lint(book)
    for r in rules.ordered(book):
        if not a.word or a.word in json.dumps(r, ensure_ascii=False):
            print(f"[{r['source']}・{r['confidence']}] {r['id']}：{r['do']}")
    print("\n点検：" + ("合格" if not bad else f"{len(bad)}件の直す所\n" + "\n".join(bad)))
    return 1 if bad else 0


def cmd_show(a) -> int:
    from habits import jobs, pr_read, show

    s = pr_read.read(*jobs.split(a.prproj))
    print(show.head(s) + "　※行の頭は 分:秒:コマ、次の数はコマ番号")
    print("\n".join(show.lines(s, a.start, a.end, clock=True)))
    return 0


def cmd_diff(a) -> int:
    from collections import Counter

    from habits import diff, jobs, pr_read, roles

    x, y = pr_read.read(*jobs.split(a.before)), pr_read.read(*jobs.split(a.after))
    d = diff.compare(x, y)
    print(f"{x['name']} → {y['name']}：粗編の絵 {d['pictures']}本のうち、長さがそのまま {d['same_length']}・使う所がそのまま {d['same_part']}")
    for op, n in Counter(o["op"] for o in d["ops"]).most_common():
        print(f"  {n:>4}か所  {diff.OPS[op]}")
    for o in d["ops"][: a.limit]:
        print(f"  {roles.tc(o['at'], x['fps'])}（{o['at']}コマ） {diff.OPS[o['op']]}：{o['what']}")
    return 0


def cmd_exam(a) -> int:
    from habits import exam, store

    if a.step == "brief":
        for p in exam.brief(a.name, a.request):
            print(p)
        print("この2つを、それぞれ何も知らない新しい AI に1つずつ渡し、返ってきた JSON をファイルにしてください。")
    elif a.step == "submit":
        if not a.arm or not a.plan:
            raise SystemExit("--arm（with か without）と --plan（答案のファイル）が要ります。")
        print("受け取りました。封：" + exam.submit(a.name, a.arm, a.plan))
    else:
        text = exam.report(exam.score(a.name))
        store.write(store.home() / "exam" / (store.find(a.name, store.projects()) or "") / "結果.md", text)
        print(text)
    return 0


def cmd_fix(a) -> int:
    from habits import fixes

    if a.link:
        fixes.link(a.link, a.rule)
        print(f"{a.link}番の直しを「{a.rule}」につなぎました。")
    elif a.text:
        r = fixes.add(a.project, a.text, a.kind, a.at, a.rule)
        print(f"{r['no']}番の直しを足しました。" + ("" if r["rule"] else "まだ決まりにしていません。"))
    else:
        print(fixes.summary())
    return 0


def _print_checks(rows: list) -> int:
    for _, ok, text in rows:
        print(("  よし    " if ok else "  見直す  ") + text)
    return sum(not ok for _, ok, _ in rows)


def cmd_check(a) -> int:
    from habits import ae_read, check, jobs, measure, pr_read

    bad = compared = 0
    for ref in a.file:
        path, seq = jobs.split(ref)
        print(f"\n{Path(path).name}")
        if path.lower().endswith((".mp4", ".mov", ".png", ".jpg", ".jpeg")):
            from habits import video_check

            bad += video_check.run(path)
            continue
        if path.lower().endswith(".aep"):
            found, rows = measure.after_effects(ae_read.read(path)), []
        else:
            s = pr_read.read(path, seq)
            found, rows = measure.premiere(s), check.leftovers(s)
            if a.rough:
                found.update(measure.finishing(pr_read.read(*jobs.split(a.rough)), s))
        past = check.habits(found)
        compared += len(past)
        bad += _print_checks(rows + past)
        if not past:
            print("  （過去の案件が3つ未満なので、手癖とは比べていません）")
    print(f"\n見直す所 {bad}件。直すか、残す理由を書いてください。" if bad else "\n見直す所はありません。")
    return 1 if bad else 0


def cmd_install(a) -> int:
    from habits import skill

    for p in skill.install(a.to):
        print(f"置きました：{p}")
    print("新しい会話から効きます。")
    return 0


def cmd_status(a) -> int:
    from habits import fixes, rules, skill, store

    jobs = store.projects()
    learn = [n for n, j in jobs.items() if not j.get("exam")]
    exams = [n for n, j in jobs.items() if j.get("exam")]
    done = [n for n in exams if (store.home() / "exam" / n / "score.json").exists()]
    book, wait = rules.all_rules(), fixes.waiting()
    placed = [k for k, v in skill.PLACES.items() if (Path.home() / v / "edit-habits" / "SKILL.md").exists()]
    print(f"学習の案件 {len(learn)}（{'、'.join(learn) or 'なし'}）\n試験の案件 {len(exams)}（答え合わせ済み {len(done)}）\n決まり {len(book)}件\n直し {len(fixes.all_fixes())}件（決まりにしていない物 {len(wait)}件）\nふだん使いの入口 {'・'.join(placed) or 'まだ'}")
    counted = any(r["source"] == "数えた" for r in book)
    if wait:
        nxt = "決まりにしていない直しを、決まりにする（AGENTS.md の6）"
    elif not learn and not book:
        nxt = "過去の案件を足す（AGENTS.md の2）。過去の案件が無ければ、直しから育てる（6）"
    elif learn and not counted:
        nxt = "決まりを数える：python kit.py learn"
    elif exams and len(done) < len(exams):
        nxt = "試験を最後までやる（AGENTS.md の4）"
    elif not exams and len(learn) >= 3:
        nxt = "学習に使っていない案件で試験する（AGENTS.md の4）"
    elif not placed:
        nxt = "ふだんの頼み事でも効くように入口を置く（AGENTS.md の5）"
    else:
        nxt = "いつも通り頼む。直しを言われたら決まり帳に足す"
    print("次：" + nxt)
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="過去の編集から、その人の決まり帳を作って育てる道具")
    s = p.add_subparsers(dest="cmd", required=True)

    def new(name: str, fn, text: str):
        q = s.add_parser(name, help=text, description=text)
        q.set_defaults(fn=fn)
        return q

    new("setup", None, "専用の環境を作り、部品を入れる").add_argument("--video", action="store_true", help="書き出した動画の点検（字と写真のずれ）の部品も入れる")
    new("doctor", cmd_doctor, "動くかどうかを、架空の編集データで試す")
    new("status", cmd_status, "今どこまで進んだかと、次にする事")
    q = new("scan", cmd_scan, "フォルダの中の編集データを探す（読むだけ）")
    q.add_argument("folder", nargs="+")
    q.add_argument("--limit", type=int, default=30)
    new("seqs", cmd_seqs, ".prproj の中のシーケンスの一覧").add_argument("prproj")
    new("versions", cmd_versions, "自動保存を古い順に並べる（粗編の時点を探す）").add_argument("prproj")
    q = new("add", cmd_add, "案件を足す。ファイルは「道::シーケンス名」と書ける")
    q.add_argument("name")
    q.add_argument("--final", action="append", help="完成版の .prproj（何回でも）")
    q.add_argument("--rough", default="", help="粗編の .prproj")
    q.add_argument("--ae", action="append", help=".aep（何回でも）")
    q.add_argument("--genre", default="", help="企業・番組・MVなど")
    q.add_argument("--finish-only", action="store_true", help="人からもらった粗編を仕上げた案件。カットの癖は数えず、仕上げの癖だけを使う")
    q.add_argument("--exam", action="store_true", help="学習に使わず、試験だけに使う")
    new("remove", cmd_remove, "足した案件の表を消す（元の編集データは触らない）").add_argument("name")
    new("learn", cmd_learn, "足した案件を数えて、決まりの下書きを作る")
    new("rule", cmd_rule, "決まりを足すか直す（JSON のファイル）").add_argument("file")
    new("rules", cmd_rules, "決まりの一覧と、書き方の点検").add_argument("word", nargs="?", default="")
    q = new("show", cmd_show, "シーケンスを、1クリップ1行で見る")
    q.add_argument("prproj")
    q.add_argument("--start", type=int, default=0)
    q.add_argument("--end", type=int, default=10**9)
    q = new("diff", cmd_diff, "粗編と完成版の差を見る")
    q.add_argument("before")
    q.add_argument("after")
    q.add_argument("--limit", type=int, default=60)
    q = new("exam", cmd_exam, "決まり帳あり・なしの試験")
    q.add_argument("step", choices=["brief", "submit", "score"])
    q.add_argument("name")
    q.add_argument("--request", default="", help="その案件で頼まれた事")
    q.add_argument("--arm", choices=["with", "without"])
    q.add_argument("--plan")
    q = new("fix", cmd_fix, "本人の直しを記録する。何も付けなければ一覧")
    q.add_argument("--text", default="")
    q.add_argument("--kind", default="", help="直しの種類（例：足しすぎ・速さ・文字の位置）")
    q.add_argument("--project", default="")
    q.add_argument("--at", default="")
    q.add_argument("--rule", default="", help="つなぐ決まりの id。1回だけの直しは「この回だけ」（--link の時）")
    q.add_argument("--link", type=int, default=0, help="つなぐ直しの番号")
    q = new("check", cmd_check, "出す前の点検（.prproj・.aep・書き出した動画）")
    q.add_argument("file", nargs="+")
    q.add_argument("--rough", default="", help="粗編の .prproj")
    new("install", cmd_install, "ふだんの頼み事でも効くように、AI に入口を置く").add_argument("--to", nargs="+", choices=["claude", "codex"], required=True)
    return p


def main() -> int:
    for f in (sys.stdout, sys.stderr):
        if hasattr(f, "reconfigure"):
            f.reconfigure(encoding="utf-8", errors="replace")
    a = parser().parse_args()
    if a.cmd == "setup":
        return setup(a.video)
    reenter()
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
