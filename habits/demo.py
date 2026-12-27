"""架空の編集者の .prproj と .aep を作り、入れる→数える→試験→直しまでを通す自己診断。

本物の編集データを配らずに、受け取った人の環境で動くかを確かめるための物。
"""
from __future__ import annotations

import json
import os
import struct
import tempfile
from pathlib import Path

FPS = 25


def _avi(path: Path, frames: int) -> None:
    """16×16 の黒い動画。中身は使わず、素材の長さだけが要る。"""
    w = h = 16
    size = w * h * 3

    def chunk(tag: bytes, data: bytes) -> bytes:
        return tag + struct.pack("<I", len(data)) + data + (b"\0" if len(data) % 2 else b"")

    main = struct.pack("<14I", 1000000 // FPS, size * FPS, 0, 0x10, frames, 0, 1, size, w, h, 0, 0, 0, 0)
    head = b"vids" + b"DIB " + struct.pack("<IHHIIIIIIiI4H", 0, 0, 0, 0, 1, FPS, 0, frames, size, -1, 0, 0, 0, w, h)
    form = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, size, 0, 0, 0, 0)
    stream = chunk(b"LIST", b"strl" + chunk(b"strh", head) + chunk(b"strf", form))
    one = chunk(b"00db", bytes(size))
    index = b"".join(struct.pack("<4sIII", b"00db", 0x10, 4 + i * len(one), size) for i in range(frames))
    body = chunk(b"LIST", b"hdrl" + chunk(b"avih", main) + stream) + chunk(b"LIST", b"movi" + one * frames) + chunk(b"idx1", index)
    path.write_bytes(chunk(b"RIFF", b"AVI " + body))


def make_prproj(path: Path, media: list[Path], cuts: list[tuple[int, int]], texts: list[tuple[int, int, str]], dissolves: int = 0) -> Path:
    """cuts は (素材の番号, コマ数)。texts は (頭, 尻, 文字)。"""
    import py_premiere
    from py_premiere import Time

    app = py_premiere.new()
    items = app.project.import_files(media)
    s = app.project.add_sequence(path.stem, preset="1080p25")
    tb, at, clips = s.timebase, 0, []
    for n, frames in cuts:
        clip = s.video_tracks[0].add_clip(items[n], Time(tb * at))
        clip.end = Time(tb * (at + frames))
        clip.in_point, clip.out_point = Time(tb * 50), Time(tb * (50 + frames))
        clips.append(clip)
        at += frames
    for c in clips[1 : 1 + dissolves]:
        s.video_tracks[0].add_transition(c, "AE.ADBE Cross Dissolve New", True, Time(tb * 10), "クロスディゾルブ")
    for a, b, text in texts:
        s.video_tracks[1].add_graphic(text, Time(tb * a), Time(tb * (b - a)), name=text)
    app.project.save(path)
    return path


def make_aep(path: Path) -> Path:
    import py_aep

    app = py_aep.new()
    comp = app.project.root_folder.add_comp("題", 1920, 1080, 1.0, 4.0, float(FPS))
    t = comp.add_text("架空の題").transform
    opacity, position = t.property("ADBE Opacity"), t.property("ADBE Position")
    opacity.set_value_at_time(0, 0)
    opacity.set_value_at_time(0.4, 100)
    position.set_value_at_time(0, [900, 540, 0])
    position.set_value_at_time(0.8, [960, 540, 0])
    app.project.save(path)
    return path


def make_editor(folder: Path, count: int = 4) -> dict:
    """架空の編集者。癖は「絵のつなぎは直切り」「字を足す」「粗編の長さは変えない」。"""
    media = []
    for n in range(4):
        media.append(folder / f"素材{n + 1}.avi")
        _avi(media[-1], 400)
    jobs = {}
    for j in range(count):
        cuts = [((i + j) % 4, 50 + 5 * ((i + j) % 5) + j) for i in range(12)]
        rough = make_prproj(folder / f"案件{j + 1}_粗編.prproj", media, cuts, [(20, 80, "仮の字")])
        words = [(20, 80, "仮の字")] + [(100 + k * 90, 160 + k * 90, f"話{k + 1}") for k in range(5)]
        final = make_prproj(folder / f"案件{j + 1}_完成.prproj", media, cuts, words)
        jobs[f"案件{j + 1}"] = (rough, final, [o[0] for o in words[1:]])
    return jobs


def run(folder: Path) -> list[tuple[str, bool, str]]:
    """EDIT_HABITS_HOME が一時フォルダを指している時だけ呼ぶ。"""
    from . import check, exam, fixes, jobs, measure, pr_read, rules, store

    out: list[tuple[str, bool, str]] = []

    def step(name: str, ok: bool, note: str = "") -> None:
        out.append((name, bool(ok), note))

    made = make_editor(folder)
    names = list(made)
    aep = make_aep(folder / "題.aep")
    step("架空の編集データを作る", True, f"{len(made)}案件")
    for name in names[:3]:
        rough, final, _ = made[name]
        jobs.add(name, [str(final)], str(rough), [str(aep)] if name == names[0] else [], "架空", False)
    s = pr_read.read(str(made[names[0]][1]))
    step("Premiere のデータを読む", len(s["V"][0]["clips"]) == 12 and s["fps"] == FPS, f"絵 {len(s['V'][0]['clips'])}本")
    ae = store.load(store.home() / "tables" / names[0] / "ae_1.json")
    step("After Effects のデータを読む", len(ae["comps"][0]["L"][0]["p"]) == 2, "動き2つ")
    new, _, n = rules.draft()
    book = {r["id"]: r for r in rules.all_rules()}
    step("決まりを数える", n == 3 and "ほぼ0" in book["auto-pic_transition"]["do"] and "ほぼ全部" in book["auto-keep_length"]["do"], f"{new}件")
    step("決まりの書き方の点検", not rules.lint(rules.all_rules()))
    rough, final, at = made[names[3]]
    jobs.add("試験", [str(final)], str(rough), [], "架空", True)
    briefs = exam.brief("試験", "")
    with_book, without = (p.read_text(encoding="utf-8") for p in briefs)
    step("試験の問題を2つ作る", "編集の決まり帳" in with_book and "編集の決まり帳" not in without)
    good = {"ops": [{"op": "text_add", "at": a} for a in at]}
    much = {"ops": [{"op": "transition", "at": 60 * i} for i in range(1, 9)] + [{"op": "zoom", "at": 60 * i} for i in range(1, 7)]}
    for arm, plan in (("with", good), ("without", much)):
        p = folder / f"{arm}.json"
        p.write_text(json.dumps(plan), encoding="utf-8")
        exam.submit("試験", arm, str(p))
    r = exam.score("試験")
    step("答え合わせ", r["with"]["gap"] == 0 and r["with"]["hit"] == 5 and r["without"]["over"] == 14, f"差 {r['with']['gap']} と {r['without']['gap']}")
    rules.add({"id": "fix-1", "area": "text", "when": "字を出す時", "do": "字は、話の頭より5コマ早く出す", "count": "直し1件", "evidence": ["案件1"], "misses": "まだ無し", "confidence": "低", "source": "直し"})
    fixes.add("案件1", "字をもう少し早く", "字の速さ", "100", "fix-1")
    text = jobs.publish_rules().read_text(encoding="utf-8")
    step("直しを足すと、数えた決まりより上に載る", text.index("fix-1") < text.index("auto-"))
    dirty = make_prproj(folder / "つなぎだらけ.prproj", [folder / f"素材{i + 1}.avi" for i in range(4)], [(i % 4, 60) for i in range(12)], [(20, 80, "作業中")], 8)
    bad = pr_read.read(str(dirty))
    found = {k: ok for k, ok, _ in check.habits(measure.premiere(bad)) + check.leftovers(bad)}
    step("出す前の点検が、足しすぎとメモの残りを見つける", found["pic_transition"] is False and found["memo"] is False)
    clean = {k: ok for k, ok, _ in check.habits(measure.premiere(s)) + check.leftovers(s)}
    step("いつも通りの編集には、何も言わない", all(clean.values()))
    return out


def doctor() -> int:
    before = os.environ.get("EDIT_HABITS_HOME")
    with tempfile.TemporaryDirectory(prefix="edit-habits-") as tmp:
        os.environ["EDIT_HABITS_HOME"] = str(Path(tmp) / "my")
        try:
            rows = run(Path(tmp))
        finally:
            if before is None:
                os.environ.pop("EDIT_HABITS_HOME")
            else:
                os.environ["EDIT_HABITS_HOME"] = before
    for name, ok, note in rows:
        print(("  よし  " if ok else "  だめ  ") + name + (f"（{note}）" if note else ""))
    bad = sum(not ok for _, ok, _ in rows)
    print("動きます。" if not bad else f"{bad}か所で動きません。この画面を、そのまま AI に見せてください。")
    return 1 if bad else 0
