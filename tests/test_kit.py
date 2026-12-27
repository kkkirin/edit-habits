"""道具の回帰試験。架空のデータだけを使う。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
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

    def test_title_fade_is_not_a_picture_transition(self):
        s = seq([clip("a.mov", 0, 50), clip("b.mov", 50, 100), clip("c.mov", 100, 150)], [text("題", 10, 40)])
        s["V"][1]["tr"] = [{"n": "ディゾルブ", "s": 10, "e": 20, "cut": 10}]
        m = measure.premiere(s)
        self.assertEqual((m["pic_transition"]["n"], m["text_fade"]["n"]), (0, 1))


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
            store.save(store.home() / "tables" / f"p{i}" / "measures.json", {"metrics": {"pic_transition": {"n": 0, "d": 50, "ex": []}}, "names": {}})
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

    def test_changed_plan_is_not_scored(self):
        self.start()
        exam.submit("E", "with", self.plan([]))
        exam.submit("E", "without", self.plan([]))
        store.save(store.home() / "exam" / "E" / "plan_with.json", {"ops": [{"op": "text_add", "at": 10}]})
        with self.assertRaises(SystemExit):
            exam.score("E")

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

    def test_source_is_untouched(self):
        rough, final, _ = demo.make_editor(self.dir, 1)["案件1"]
        before = [(p.read_bytes(), p.stat().st_mtime_ns) for p in (rough, final)]
        jobs.add("学習", [str(final)], str(rough), [], "", False)
        self.assertEqual(before, [(p.read_bytes(), p.stat().st_mtime_ns) for p in (rough, final)])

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
