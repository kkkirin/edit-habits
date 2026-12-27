"""道具の回帰試験。架空のデータだけを使う。"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from habits import check, demo, diff, exam, fixes, jobs, measure, roles, rules, skill, store  # noqa: E402


def clip(name: str, s: int, e: int, in_: int = 0, **more) -> dict:
    return {"name": name, "s": s, "e": e, "in": in_, "kind": "media", **more}


def zoom(a: float, b: float, frames: int) -> dict:
    return {"fx": [{"m": "AE.ADBE Motion", "n": "モーション", "p": {"scale": {"kf": [[0, a, "LINEAR"], [frames, b, "LINEAR"]]}}}]}


def text(words: str, s: int, e: int) -> dict:
    return clip(words, s, e, kind="text") | {"kind": "text", "fx": [{"m": "AE.ADBE Text", "n": "Text", "p": {"Source Text": {"text": words, "font": "X"}}}]}


def seq(*tracks: list, trans: list | None = None, audio: list | None = None) -> dict:
    v = [{"i": i, "clips": t, "tr": []} for i, t in enumerate(tracks)]
    v[0]["tr"] = trans or []
    end = max(c["e"] for t in tracks for c in t)
    return {"name": "本編", "fps": 25.0, "size": [1920, 1080], "end": end, "sec": end / 25, "V": v, "A": [{"i": 0, "clips": audio or [], "tr": []}], "cap": []}


class Home(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        os.environ["EDIT_HABITS_HOME"] = str(self.dir / "my")

    def tearDown(self):
        os.environ.pop("EDIT_HABITS_HOME", None)
        self.tmp.cleanup()


class Reading(unittest.TestCase):
    def test_visible_shots_follow_top_track(self):
        s = seq([clip("a.mov", 0, 100)], [clip("b.mov", 40, 60)])
        self.assertEqual([(a, b, c["name"]) for a, b, c in roles.shots(s)], [(0, 40, "a.mov"), (40, 60, "b.mov"), (60, 100, "a.mov")])

    def test_hidden_clip_and_muted_track_are_ignored(self):
        s = seq([clip("a.mov", 0, 100), clip("x.mov", 100, 200, off=True)], [clip("b.mov", 0, 50)])
        s["V"][1]["mute"] = True
        self.assertEqual([c["name"] for _, c in roles.pictures(s)], ["a.mov"])

    def test_flat_keys_are_not_a_move(self):
        self.assertFalse(roles.moves(clip("a.jpg", 0, 50, **zoom(100, 100, 50))))
        self.assertTrue(roles.moves(clip("a.jpg", 0, 50, **zoom(100, 110, 50))))


class Comparing(unittest.TestCase):
    def ops(self, a: dict, b: dict) -> list:
        return [(o["op"], o["at"]) for o in diff.compare(a, b)["ops"]]

    def test_no_change(self):
        s = seq([clip("a.mov", 0, 50), clip("b.mov", 50, 90)])
        self.assertEqual(self.ops(s, s), [])

    def test_pushed_back_clip_is_not_a_change(self):
        a = seq([clip("a.mov", 0, 50), clip("b.mov", 50, 90)])
        b = seq([clip("t.mov", 0, 30), clip("a.mov", 30, 80), clip("b.mov", 80, 120)])
        self.assertEqual(self.ops(a, b), [("insert", 0)])

    def test_added_place_is_given_in_rough_frames(self):
        a = seq([clip("a.mov", 0, 50), clip("b.mov", 50, 90)], [text("元", 60, 80)])
        b = seq([clip("t.mov", 0, 30), clip("a.mov", 30, 80), clip("b.mov", 80, 120)], [text("元", 90, 110), text("足し", 95, 118)])
        self.assertIn(("text_add", 65), self.ops(a, b))

    def test_each_kind(self):
        a = seq([clip("a.mov", 0, 50), clip("b.mov", 50, 90), clip("c.jpg", 90, 140), clip("d.mov", 140, 200)])
        b = seq(
            [clip("a.mov", 0, 50, speed=2), clip("b.mov", 50, 80), clip("c.jpg", 80, 130, **zoom(100, 110, 50)), clip("d.mov", 130, 150), clip("d.mov", 150, 170, 40)],
            trans=[{"n": "ディゾルブ", "s": 45, "e": 55, "cut": 50}],
        )
        kinds = {o for o, _ in self.ops(a, b)}
        self.assertEqual(kinds, {"speed", "trim", "zoom", "cut", "transition"})


    def test_captions_are_compared(self):
        a, b = seq([clip("a.mov", 0, 200)]), seq([clip("a.mov", 0, 200)])
        a["cap"] = [{"s": 0, "e": 40, "t": "甲"}, {"s": 50, "e": 90, "t": "消す"}]
        b["cap"] = [{"s": 0, "e": 40, "t": "乙"}, {"s": 120, "e": 160, "t": "丙"}]
        self.assertEqual(self.ops(a, b), [("text_edit", 0), ("text_delete", 50), ("text_add", 120)])

    def test_repeated_clip_is_not_mixed_up_when_pushed_back(self):
        a = seq([clip("a.mov", 0, 50), clip("a.mov", 50, 100, **zoom(100, 110, 50))])
        b = seq([clip("t.mov", 0, 50), clip("a.mov", 50, 100), clip("a.mov", 100, 150, **zoom(100, 110, 50))])
        self.assertEqual(self.ops(a, b), [("insert", 0)])

    def test_speed_only_change_is_not_a_trim(self):
        # 2倍速にすると、同じ所でも「入り」と長さが半分のコマになる（Premiere の実データで確かめた）
        a, b = seq([clip("a.mov", 0, 100, 200)]), seq([clip("a.mov", 0, 50, 100, speed=2)])
        self.assertEqual(self.ops(a, b), [("speed", 0)])

    def test_fast_clip_trimmed_inside_its_part(self):
        a, b = seq([clip("a.mov", 0, 50, 0, speed=2)]), seq([clip("a.mov", 0, 20, 25, speed=2)])
        self.assertEqual(self.ops(a, b), [("trim", 0)])

    def test_split_piece_keeps_the_old_move(self):
        a = seq([clip("a.mov", 0, 100, **zoom(100, 110, 50))])
        b = seq([clip("a.mov", 0, 60, **zoom(100, 110, 50)), clip("a.mov", 60, 100, 60, **zoom(100, 110, 50))])
        self.assertEqual({o for o, _ in self.ops(a, b)}, {"trim", "cut"})


    def test_swapped_clips_are_not_changed(self):
        x, y = clip("a.mov", 0, 100), clip("a.mov", 100, 200, 30, **zoom(100, 110, 50))
        self.assertEqual(self.ops(seq([x, y]), seq([{**y, "s": 0, "e": 100}, {**x, "s": 100, "e": 200}])), [])

    def test_same_part_used_again_is_a_new_picture(self):
        a = seq([clip("a.mov", 0, 200)])
        b = seq([clip("a.mov", 0, 200), clip("a.mov", 200, 400, **zoom(100, 110, 50))])
        self.assertEqual({o for o, _ in self.ops(a, b)}, {"insert", "zoom"})
        self.assertEqual(measure.finishing(a, b)["add_zoom"]["n"], 0)

    def test_rewritten_captions_are_edits(self):
        a, b = seq([clip("a.mov", 0, 200)]), seq([clip("a.mov", 0, 200)])
        a["cap"] = [{"s": 0, "e": 40, "t": "A"}, {"s": 50, "e": 90, "t": "B"}]
        b["cap"] = [{"s": 0, "e": 40, "t": "B"}, {"s": 50, "e": 90, "t": "C"}]
        self.assertEqual(self.ops(a, b), [("text_edit", 0), ("text_edit", 50)])

    def test_long_edit_is_compared_quickly(self):
        a = seq([clip("カメラ", i * 50, i * 50 + 50, i * 60) for i in range(900)])
        b = seq([clip("カメラ", i * 45, i * 45 + 45, i * 60 + 2) for i in range(900)])
        a["cap"] = [{"s": i * 50, "e": i * 50 + 40, "t": f"字{i}"} for i in range(900)]
        b["cap"] = [{"s": i * 45, "e": i * 45 + 40, "t": f"字{i}"} for i in range(900)]
        start = time.perf_counter()
        d = diff.compare(a, b)
        self.assertEqual({o["op"] for o in d["ops"]}, {"trim"})
        self.assertLess(time.perf_counter() - start, 8)


class Measuring(unittest.TestCase):
    def test_rates(self):
        s = seq(
            [clip("a.mov", 0, 50), clip("b.mov", 50, 100, speed=0.5), clip("c.jpg", 100, 150, **zoom(100, 110, 50))],
            trans=[{"n": "ディゾルブ", "s": 45, "e": 55, "cut": 50}],
            audio=[clip("a.mov", 0, 50), clip("bgm.wav", 0, 150)],
        )
        m = measure.premiere(s)
        self.assertEqual((m["pic_transition"]["n"], m["pic_transition"]["d"]), (1, 2))
        self.assertEqual((m["speed_change"]["n"], m["speed_change"]["d"]), (1, 2))
        self.assertEqual((m["voice_speed"]["n"], m["voice_speed"]["d"]), (0, 1))
        self.assertEqual(m["still_zoom_speed"]["values"], [5.0])

    def test_nested_clip_moves_are_counted_apart(self):
        s = seq([clip("カメラ", 0, 50, **zoom(100, 110, 50)) | {"kind": "nest"}, clip("カメラ", 50, 100) | {"kind": "nest"}, clip("a.mov", 100, 150)])
        m = measure.premiere(s)
        self.assertEqual((m["nest_move"]["n"], m["nest_move"]["d"], m["video_move"]["d"]), (1, 2, 1))

    def test_added_things_are_counted_per_minute(self):
        rough = seq([clip("a.mov", 0, 200)], [text("題", 0, 20)])
        final = seq([clip("a.mov", 0, 200)], [text("題", 0, 20)] + [text(f"字{i}", 20 * i, 20 * i + 15) for i in range(1, 9)])
        self.assertEqual(measure.finishing(rough, final)["add_text"]["values"], [60.0])
        per = {f"p{i}": {"values": [60.0]} for i in range(3)}
        self.assertNotIn("ほぼ全部", rules.draft_one("add_text", per)["do"])
        self.assertIn("足さない", rules.draft_one("add_text", {k: {"values": [0]} for k in per})["do"])

    def test_title_fade_is_not_a_picture_transition(self):
        s = seq([clip("a.mov", 0, 50), clip("b.mov", 50, 100), clip("c.mov", 100, 150)], [text("題", 10, 40)])
        s["V"][1]["tr"] = [{"n": "ディゾルブ", "s": 10, "e": 20, "cut": 10}]
        m = measure.premiere(s)
        self.assertEqual((m["pic_transition"]["n"], m["text_fade"]["n"]), (0, 1))


    def test_deleted_cuts_are_not_kept(self):
        a = seq([clip("a.mov", 0, 50), clip("b.mov", 50, 100), clip("c.mov", 100, 150)])
        m = measure.finishing(a, seq([clip("a.mov", 0, 50)]))
        self.assertEqual((m["keep_length"]["n"], m["keep_length"]["d"]), (1, 3))
        m = measure.finishing(a, seq([clip("a.mov", 0, 50, 5), clip("b.mov", 50, 100), clip("c.mov", 100, 150)]))
        self.assertEqual((m["keep_length"]["n"], m["keep_part"]["n"]), (3, 2))

    def test_move_on_a_new_picture_is_not_added_to_the_rough(self):
        a = seq([clip("a.mov", 0, 50), clip("b.mov", 50, 100), clip("c.mov", 100, 150)])
        b = seq(a["V"][0]["clips"], [clip("t.jpg", 10, 40, **zoom(100, 110, 30))])
        m = measure.finishing(a, b)["add_zoom"]
        self.assertEqual((m["n"], m["d"]), (0, 3))

    def test_hidden_dissolve_is_not_counted(self):
        s = seq([clip("a.mov", 0, 50), clip("b.mov", 50, 100), clip("d.mov", 100, 200)], [clip("c.mp4", 25, 75)], [text("題", 45, 70)], trans=[{"n": "ディゾルブ", "s": 45, "e": 55, "cut": 50}])
        m = measure.premiere(s)
        self.assertEqual((m["pic_transition"]["n"], m["text_fade"]["n"]), (0, 0))

    def test_dissolve_under_two_joined_clips_and_a_small_window(self):
        tr = [{"n": "ディゾルブ", "s": 45, "e": 55, "cut": 50}]
        low = [clip("a.mov", 0, 50), clip("b.mov", 50, 100)]
        self.assertEqual(roles.picture_transitions(seq(low, [clip("c.mp4", 0, 50), clip("d.mp4", 50, 100)], trans=tr)), [])
        self.assertEqual(len(roles.picture_transitions(seq(low, [clip("透過.mov", 0, 100)], trans=tr))), 1)
        small = {"fx": [{"m": "AE.ADBE Motion", "n": "モーション", "p": {"scale": 25.0}}]}
        self.assertEqual(len(roles.picture_transitions(seq(low, [clip("c.mp4", 0, 100, **small)], trans=tr))), 1)

    def test_joint_made_by_a_new_picture_is_not_a_joint_of_the_rough(self):
        tr = [{"n": "ディゾルブ", "s": 95, "e": 105, "cut": 100}]
        m = measure.finishing(seq([clip("a.mov", 0, 100)]), seq([clip("a.mov", 0, 100), clip("n.mov", 100, 200)], trans=tr))
        self.assertNotIn("add_transition", m)

    def test_one_sided_fade_and_fast_nest_are_counted(self):
        s = seq([clip("a.mov", 0, 200)], [clip("b.mov", 20, 80), clip("c.mov", 100, 150)], [clip("入れ子", 0, 40, speed=3) | {"kind": "nest"}])
        s["V"][1]["tr"] = [{"n": "ディゾルブ", "s": 72, "e": 80, "cut": 80}]
        m = measure.premiere(s)
        self.assertEqual((m["pic_fade"]["n"], m["pic_fade"]["d"]), (1, 3))
        self.assertNotIn("pic_transition", m)  # 隣り合う絵が無いので、数えない
        self.assertEqual((m["speed_change"]["n"], m["speed_change"]["d"]), (1, 4))

    def test_added_effect_is_counted(self):
        a = seq([clip("a.mov", 0, 50), clip("b.mov", 50, 100)])
        b = seq([clip("a.mov", 0, 50, fx=[{"m": "Noise", "n": "ノイズ"}]), clip("b.mov", 50, 100)])
        self.assertEqual((measure.finishing(a, b)["add_effect"]["n"], measure.finishing(a, b)["add_effect"]["d"]), (1, 2))

    def test_joint_of_the_rough_is_told_by_the_clips_on_both_sides(self):
        a = seq([clip("a.mov", 0, 50), clip("b.mov", 50, 100)])
        tr = [{"n": "ディゾルブ", "s": 45, "e": 55, "cut": 50}]
        new = measure.finishing(a, seq([clip("a.mov", 0, 50), clip("x.mov", 50, 80), clip("b.mov", 80, 130)], trans=tr))
        old = measure.finishing(a, seq([clip("a.mov", 0, 50), clip("b.mov", 50, 100)], trans=tr))
        self.assertEqual((new["add_transition"]["n"], old["add_transition"]["n"], old["add_transition"]["d"]), (0, 1, 1))

    def test_one_sided_fade_counts_in_the_exam_but_not_when_hidden(self):
        a = seq([clip("a.mov", 0, 200)], [clip("b.mov", 20, 80)])
        b = seq([clip("a.mov", 0, 200)], [clip("b.mov", 20, 80)])
        b["V"][1]["tr"] = [{"n": "ディゾルブ", "s": 72, "e": 80, "cut": 80}]
        self.assertEqual([o["op"] for o in diff.compare(a, b)["ops"]], ["transition"])
        b["V"].append({"i": 2, "clips": [clip("c.mp4", 0, 200)], "tr": []})
        self.assertEqual(measure.premiere(b)["pic_fade"]["n"], 0)

    def test_effect_on_a_copy_is_not_on_the_original(self):
        a, noise = seq([clip("a.mov", 0, 50)]), {"fx": [{"m": "Noise", "n": "ノイズ"}]}
        for first, second in ((noise, {}), ({}, noise)):
            b = seq([clip("a.mov", 0, 50, **first), clip("a.mov", 50, 100, **second)])
            self.assertEqual(measure.finishing(a, b)["add_effect"]["n"], 0)

    def test_names_from_the_given_rough_are_all_removed(self):
        fx = {"fx": [{"m": f"FX{i}", "n": f"効果{i}"} for i in range(21)]}
        s = seq([clip("a.mov", 0, 50, **fx)])
        self.assertEqual(measure.names_used([s], [], s)["effects"], [])

    def test_cuts_of_someone_else_are_not_learned(self):
        a = seq([clip("a.mov", 0, 50), clip("b.mov", 50, 100), clip("c.mov", 100, 150)])
        b = seq(a["V"][0]["clips"], [text("題", 10, 40)])
        mine = measure.own_part(measure.premiere(b), a)
        self.assertTrue(mine)
        self.assertEqual({measure.METRICS[k][0] for k in mine}, {"text"})


class Rules(Home):
    good = {"id": "r1", "area": "text", "when": "題", "do": "切って出す", "count": "3/3", "evidence": ["A"], "misses": "探したが無い", "confidence": "低", "source": "直し"}

    def test_needs_misses(self):
        with self.assertRaises(SystemExit):
            rules.add({**self.good, "misses": ""})
        self.assertEqual(rules.all_rules(), [])

    def test_exam_job_cannot_enter_rules(self):
        store.save_projects({"秘密の案件": {"exam": True, "files": []}})
        with self.assertRaises(SystemExit):
            rules.add({**self.good, "evidence": ["秘密の案件 00:01:00"]})

    def test_learn_keeps_hand_edited_rule(self):
        store.save_projects({f"p{i}": {"files": []} for i in range(3)})
        for i in range(3):
            store.save(store.home() / "tables" / f"p{i}" / "measures.json", {"v": measure.VERSION, "metrics": {"pic_transition": {"n": 0, "d": 50, "ex": []}}, "names": {}})
        rules.draft()
        rule = rules.all_rules()[0]
        self.assertIn("ほぼ0", rule["do"])
        rules.add({**rule, "do": "本人が直した文"})
        rules.draft()
        self.assertEqual([r["do"] for r in rules.all_rules()], ["本人が直した文"])

    def test_varied_habit_is_not_stated_as_one_number(self):
        per = {f"p{i}": {"n": n, "d": 100, "ex": []} for i, n in enumerate((5, 50, 90, 20))}
        r = rules.draft_one("still_move", per)
        self.assertIn("案件で変わる", r["do"])
        self.assertEqual(r["confidence"], "低")

    def test_same_share_in_every_job_is_stated_as_a_range(self):
        r = rules.draft_one("keep_length", {f"p{i}": {"n": n, "d": 100, "ex": []} for i, n in enumerate((78, 87, 82))})
        self.assertIn("78%〜87%（どの版を", r["do"])
        self.assertEqual(r["confidence"], "中")

    def test_a_handful_is_not_stated_as_a_rule(self):
        r = rules.draft_one("still_move", {f"p{i}": {"n": 1, "d": 2, "ex": []} for i in range(3)})
        self.assertIn("決まりとしては使わない", r["do"])
        self.assertEqual(r["confidence"], "低")

    def test_old_counts_are_counted_again(self):
        made = demo.make_editor(self.dir, 1)
        jobs.add("学習", [str(made["案件1"][1])], str(made["案件1"][0]), [], "", False)
        p = store.home() / "tables" / "学習" / "measures.json"
        store.save(p, {"metrics": {"add_text": {"n": 5, "d": 1, "ex": []}}, "names": {}})
        with self.assertRaises(SystemExit):
            rules.collect()
        self.assertEqual(jobs.learn()[2], 1)
        self.assertIn("values", store.load(p)["metrics"]["add_text"])

    def test_two_jobs_are_always_low(self):
        r = rules.draft_one("pic_transition", {"a": {"n": 0, "d": 99, "ex": []}, "b": {"n": 0, "d": 99, "ex": []}})
        self.assertEqual(r["confidence"], "低")


class Exam(Home):
    def start(self):
        rough = seq([clip("a.mov", 0, 50), clip("b.mov", 50, 100)])
        answer = seq([clip("a.mov", 0, 50), clip("b.mov", 50, 100)], [text("題", 10, 40)])
        store.save(store.home() / "exam" / "E" / "rough.json", rough)
        store.save(store.home() / "exam" / "E" / "answer.json", answer)
        store.save_projects({"E": {"exam": True, "files": []}})

    def plan(self, ops: list) -> str:
        p = self.dir / "plan.json"
        p.write_text("はい、答えです。\n```json\n" + json.dumps({"ops": ops}) + "\n```", encoding="utf-8")
        return str(p)

    def test_answer_does_not_leak_into_briefs(self):
        self.start()
        for p in exam.brief("E", ""):
            self.assertNotIn("題 ", p.read_text(encoding="utf-8").split("## 粗編")[1])
            self.assertNotIn("「題」", p.read_text(encoding="utf-8"))

    def test_better_plan_wins_and_late_plan_is_refused(self):
        self.start()
        exam.submit("E", "with", self.plan([{"op": "text_add", "at": 12}]))
        exam.submit("E", "without", self.plan([{"op": "transition", "at": 50}]))
        s = exam.score("E")
        self.assertEqual((s["with"]["gap"], s["without"]["gap"], s["with"]["f1"]), (0, 2, 1.0))
        self.assertIn("ありの方が", s["result"])
        with self.assertRaises(SystemExit):
            exam.submit("E", "without", self.plan([]))

    def test_name_with_spaces_reaches_the_same_job(self):
        self.start()
        name = store.safe_name("企業 紹介")
        (store.home() / "exam" / "E").rename(store.home() / "exam" / name)
        store.save_projects({name: {"label": "企業 紹介", "exam": True, "files": []}})
        self.assertEqual(len(exam.brief("企業 紹介", "")), 2)
        env = {**os.environ, "EDIT_HABITS_HOME": str(store.home()), "PYTHONUTF8": "1"}
        r = subprocess.run([sys.executable, str(ROOT / "kit.py"), "remove", "企業 紹介"], capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual((r.returncode, store.projects()), (0, {}), r.stdout + r.stderr)

    def test_result_says_so_when_it_only_stopped_adding(self):
        self.start()
        exam.submit("E", "with", self.plan([]))
        exam.submit("E", "without", self.plan([{"op": "zoom", "at": 0}, {"op": "zoom", "at": 50}]))
        self.assertIn("足しすぎを止めた事", exam.score("E")["result"])

    def test_result_does_not_claim_less_adding_when_it_did_not(self):
        rough = seq([clip(f"{i}.mov", i * 50, i * 50 + 50) for i in range(12)])
        self.start()
        store.save(store.home() / "exam" / "E" / "rough.json", rough)
        store.save(store.home() / "exam" / "E" / "answer.json", seq(rough["V"][0]["clips"], [text(f"字{i}", i * 50, i * 50 + 40) for i in range(12)]))
        exam.submit("E", "with", self.plan([{"op": "text_add", "at": 0}, {"op": "zoom", "at": 0}]))
        exam.submit("E", "without", self.plan([{"op": "zoom", "at": 0}]))
        r = exam.score("E")["result"]
        self.assertIn("大きくは変わらない", r)
        self.assertNotIn("足しすぎを止めた", r)

    def test_result_says_when_doing_nothing_was_closer(self):
        self.start()
        store.save(store.home() / "exam" / "E" / "answer.json", store.load(store.home() / "exam" / "E" / "rough.json"))
        exam.submit("E", "with", self.plan([{"op": "zoom", "at": 0}]))
        exam.submit("E", "without", self.plan([{"op": "zoom", "at": 0}, {"op": "zoom", "at": 50}]))
        self.assertIn("何もしない場合より遠い", exam.score("E")["result"])

    def test_changed_plan_is_not_scored(self):
        self.start()
        exam.submit("E", "with", self.plan([]))
        exam.submit("E", "without", self.plan([]))
        store.save(store.home() / "exam" / "E" / "plan_with.json", {"ops": [{"op": "text_add", "at": 10}]})
        with self.assertRaises(SystemExit):
            exam.score("E")

    def test_most_matches_are_counted(self):
        rows = lambda *at: [{"op": "zoom", "at": x} for x in at]
        self.assertEqual(exam.grade(rows(0, 30), rows(20, 50), 25)["f1"], 1.0)

    def test_place_outside_the_rough_is_refused(self):
        self.start()
        for at in (-20, 101, 10.5):
            with self.assertRaises(SystemExit):
                exam.submit("E", "with", self.plan([{"op": "text_add", "at": at}]))

    def test_wrong_op_is_refused(self):
        self.start()
        with self.assertRaises(SystemExit):
            exam.submit("E", "with", self.plan([{"op": "魔法", "at": 1}]))


class Files(Home):
    def test_empty_cloud_file_is_reported_not_opened(self):
        (self.dir / "a.prproj").write_bytes(b"")
        self.assertTrue(jobs.find([str(self.dir)])[0]["missing"])
        with self.assertRaises(SystemExit):
            jobs.split(str(self.dir / "a.prproj"))

    def test_same_file_cannot_be_learned_and_examined(self):
        rough, final, _ = demo.make_editor(self.dir, 1)["案件1"]
        jobs.add("学習", [str(final)], str(rough), [], "", False)
        with self.assertRaises(SystemExit):
            jobs.add("試験", [str(final)], str(rough), [], "", True)

    def test_renamed_copy_cannot_be_learned_and_examined(self):
        rough, final, _ = demo.make_editor(self.dir, 1)["案件1"]
        jobs.add("学習", [str(final)], str(rough), [], "", False)
        copies = [shutil.copy(p, self.dir / f"別名_{p.name}") for p in (rough, final)]
        with self.assertRaises(SystemExit):
            jobs.add("試験", [str(copies[1])], str(copies[0]), [], "", True)

    def test_learned_job_cannot_be_examined_after_removal(self):
        rough, final, _ = demo.make_editor(self.dir, 1)["案件1"]
        jobs.add("学習", [str(final)], str(rough), [], "", False)
        jobs.learn()
        store.save_projects({})
        with self.assertRaises(SystemExit):
            jobs.add("試験", [str(final)], str(rough), [], "", True)
        jobs.learn()  # 数え直して、決まり帳から消えれば使える
        jobs.add("試験", [str(final)], str(rough), [], "", True)

    def test_replaced_job_is_still_remembered_by_edited_rules(self):
        made = demo.make_editor(self.dir, 2)
        jobs.add("A", [str(made["案件1"][1])], str(made["案件1"][0]), [], "", False)
        jobs.learn()
        rules.add({**rules.all_rules()[0], "do": "直した文"})
        jobs.add("A", [str(made["案件2"][1])], str(made["案件2"][0]), [], "", False)
        jobs.learn()
        with self.assertRaises(SystemExit):
            jobs.add("E", [str(made["案件1"][1])], str(made["案件1"][0]), [], "", True)

    def test_remove_needs_the_same_name(self):
        made = demo.make_editor(self.dir, 1)
        jobs.add("A B", [str(made["案件1"][1])], str(made["案件1"][0]), [], "", True)
        exam.brief("A B", "")
        env = {**os.environ, "EDIT_HABITS_HOME": str(store.home()), "PYTHONUTF8": "1"}
        for name, left in (("A/B", 1), ("a b", 1), ("A B", 0)):
            subprocess.run([sys.executable, str(ROOT / "kit.py"), "remove", name], capture_output=True, env=env)
            self.assertEqual(len(store.projects()), left, name)
        self.assertEqual([p.name for p in (store.home() / "exam_briefs").iterdir()], [])

    def test_overlap_counts_repeats(self):
        def job(letters: str) -> dict:
            return seq([clip(f"{x}.mov", i * 50, i * 50 + 50) for i, x in enumerate(letters)])

        store.save(store.home() / "tables" / "P" / "final_1.json", job("AAAAABC"))
        store.save_projects({"P": {"files": []}})
        jobs.refuse_overlap("E", True, [job("DDDDDBC")])
        with self.assertRaises(SystemExit):
            jobs.refuse_overlap("E", True, [job("AAAAADE")])

    def test_names_that_share_a_folder_are_refused(self):
        made = demo.make_editor(self.dir, 2)
        jobs.add("CM 1", [str(made["案件1"][1])], "", [], "", False)
        for name in ("cm 1", "CM_1"):
            with self.assertRaises(SystemExit):
                jobs.add(name, [str(made["案件2"][1])], "", [], "", False)
        jobs.add("CM 1", [str(made["案件1"][1])], "", [], "", False)
        self.assertEqual(list(store.projects()), ["CM_1"])

    def test_source_is_untouched(self):
        rough, final, _ = demo.make_editor(self.dir, 1)["案件1"]
        before = [(p.read_bytes(), p.stat().st_mtime_ns) for p in (rough, final)]
        jobs.add("学習", [str(final)], str(rough), [], "", False)
        self.assertEqual(before, [(p.read_bytes(), p.stat().st_mtime_ns) for p in (rough, final)])

    def test_rough_is_the_first_whole_version(self):
        rows = [(0, 500.0), (90, 700.0), (95, 540.0), (100, 505.0), (120, 500.0)]
        self.assertEqual(jobs.first_whole([(5, 110.0), (9, 100.0)]), (5, 110.0))
        self.assertEqual(jobs.first_whole(rows[1:]), (95, 540.0))
        self.assertIsNone(jobs.first_whole([(120, 500.0), (120, 500.0)]))

    def test_versions_are_oldest_first_and_only_that_project(self):
        d = self.dir / "Adobe Premiere Pro Auto-Save"
        d.mkdir()
        (self.dir / "本編.prproj").write_bytes(b"x")
        for i, n in enumerate(("本編--aaa-2026-01-02.prproj", "本編--aaa-2026-01-01.prproj", "本編2--bbb-2026-01-01.prproj")):
            (d / n).write_bytes(b"x")
            os.utime(d / n, (1000 - i, 1000 - i))
        self.assertEqual([p.name for p in jobs.versions(str(self.dir / "本編.prproj"))], ["本編--aaa-2026-01-01.prproj", "本編--aaa-2026-01-02.prproj"])


class Growing(Home):
    def test_fix_waits_until_linked(self):
        fixes.add("A", "ズームいらない", "足しすぎ", "10", "")
        self.assertEqual(len(fixes.waiting()), 1)
        fixes.link(1, "この回だけ")
        self.assertEqual(fixes.waiting(), [])

    def test_waiting_fix_comes_first(self):
        env = {**os.environ, "EDIT_HABITS_HOME": str(store.home()), "PYTHONUTF8": "1"}
        run = lambda: subprocess.run([sys.executable, str(ROOT / "kit.py"), "status"], capture_output=True, text=True, encoding="utf-8", env=env).stdout
        self.assertIn("過去の案件を足す", run())
        fixes.add("A", "ズームいらない", "足しすぎ", "10", "")
        self.assertIn("決まりにしていない直し", run().splitlines()[-1])

    def test_skill_does_not_overwrite_someone_elses(self):
        p = self.dir / ".claude/skills/edit-habits/SKILL.md"
        store.write(p, "別の人の物")
        with self.assertRaises(SystemExit):
            skill.install(["claude"], self.dir)
        self.assertEqual(p.read_text(encoding="utf-8"), "別の人の物")

    def test_few_past_jobs_are_not_compared(self):
        self.assertEqual(check.habits({"pic_transition": {"n": 9, "d": 9, "ex": []}}), [])

    def test_hole(self):
        s = seq([clip("a.mov", 0, 100), clip("b.mov", 105, 300)])
        self.assertEqual({k: ok for k, ok, _ in check.leftovers(s)}["holes"], False)


class Whole(unittest.TestCase):
    def test_nothing_private_is_tracked(self):
        r = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        if r.returncode:
            self.skipTest("git の中ではない")
        bad = [f for f in r.stdout.splitlines() if f.startswith("my/") or f.endswith((".prproj", ".aep", ".mp4", ".mov"))]
        self.assertEqual(bad, [])

    def test_commands_in_the_guides_can_be_typed_as_they_are(self):
        import kit

        found = 0
        for f in ("AGENTS.md", "guide/edit.md", "guide/rules.md", "README.md"):
            for line in (ROOT / f).read_text(encoding="utf-8").splitlines():
                if line.startswith("python kit.py "):
                    found += 1
                    try:
                        kit.parser().parse_args(shlex.split(line, comments=True)[2:])
                    except SystemExit:
                        self.fail(f"{f}：{line}")
        self.assertGreater(found, 8)

    def test_video_check(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("動画の点検の部品が無い")
        from habits import video_check

        def plate(dy: int):
            im = np.full((1080, 1920, 3), 40, np.uint8)
            cv2.rectangle(im, (600, 500), (1200, 620), (230, 230, 230), -1)
            (w, h), _ = cv2.getTextSize("HELLO", cv2.FONT_HERSHEY_DUPLEX, 2.4, 6)
            cv2.putText(im, "HELLO", (900 - w // 2, 560 + h // 2 + dy), cv2.FONT_HERSHEY_DUPLEX, 2.4, (20, 20, 20), 6)
            return im

        with tempfile.TemporaryDirectory() as t:
            got = []
            for dy in (0, 16):
                p = Path(t) / f"{dy}.png"
                p.write_bytes(cv2.imencode(".png", plate(dy))[1].tobytes())
                got.append(video_check.run(str(p)))
        self.assertEqual(got, [0, 1])


if __name__ == "__main__":
    unittest.main()
