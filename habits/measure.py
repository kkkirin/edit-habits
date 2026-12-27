"""完成版・粗編との差・AE から、手癖の数を取る。

rate＝n／d の割合、dist＝値の並び（真ん中と4分の1・4分の3で見る）。
"""
from __future__ import annotations

from collections import Counter

from . import diff as _diff
from . import roles

# id: (分野, 形, 名前, 単位, 決まりの文の作り方)
METRICS: dict[str, tuple[str, str, str, str]] = {
    "shot_sec": ("cut", "dist", "1カットの長さ", "秒"),
    "pic_transition": ("cut", "rate", "絵と絵のつなぎに、ディゾルブなどを使う割合", ""),
    "pic_fade": ("cut", "rate", "上に重ねた絵を、溶かして出すか消す割合（片側だけのつなぎ）", ""),
    "video_move": ("motion", "rate", "動画の素材に、位置・大きさの動きを付ける割合", ""),
    "nest_move": ("motion", "rate", "入れ子（マルチカメラを含む）に、位置・大きさの動きを付ける割合", ""),
    "still_move": ("motion", "rate", "写真などの止まった絵に、動きを付ける割合", ""),
    "still_zoom_speed": ("motion", "dist", "止まった絵の寄り引きの速さ（毎秒）", "％"),
    "speed_change": ("cut", "rate", "絵の速度を変える割合", ""),
    "voice_speed": ("sound", "rate", "音も出ている素材の速度を変える割合", ""),
    "text_per_min": ("text", "dist", "1分あたりの文字の枚数", "枚"),
    "text_sec": ("text", "dist", "文字1枚の出ている長さ", "秒"),
    "text_fade": ("text", "rate", "文字を、溶かして出すか消す割合", ""),
    "text_small_gap": ("text", "rate", "文字と文字の間が1〜6コマだけ空く割合", ""),
    "fonts": ("text", "dist", "1本で使う書体の数", "種類"),
    "keep_length": ("finish", "rate", "粗編のカットを消さず、長さもそのまま残す割合", ""),
    "keep_part": ("finish", "rate", "粗編のカットを消さず、素材の使う所もそのまま残す割合", ""),
    "add_zoom": ("finish", "rate", "粗編の絵に、動きを足す割合", ""),
    "add_effect": ("finish", "rate", "粗編の絵に、エフェクト（色・ノイズなど）を足す割合", ""),
    "add_transition": ("finish", "rate", "粗編の切れ目に、つなぎを足す割合", ""),
    "add_picture": ("finish", "dist", "粗編に無い絵を足す数（1分あたり）", "本"),
    "change_frame": ("finish", "rate", "粗編の位置・大きさを、動かさずに変える割合", ""),
    "add_text": ("finish", "dist", "粗編に無い文字を足す数（1分あたり）", "枚"),
    "ae_opacity_linear": ("ae", "rate", "AEの不透明度を、緩急なし（リニア）で動かす割合", ""),
    "ae_ease_in": ("ae", "dist", "AEの動きの止まり側の影響", "％"),
    "ae_ease_out": ("ae", "dist", "AEの動きの出だし側の影響", "％"),
    "ae_move_frames": ("ae", "dist", "AEの1つの動きの長さ", "コマ"),
    "ae_fade_frames": ("ae", "dist", "AEの不透明度の変わる長さ", "コマ"),
    "ae_overshoot": ("ae", "rate", "AEの動きが、行き過ぎてから戻る割合", ""),
    "ae_motion_blur": ("ae", "rate", "AEの層にモーションブラーを付ける割合", ""),
    "ae_multi": ("ae", "rate", "AEの1つの層で、2種類以上を同時に動かす割合", ""),
    "ae_expression": ("ae", "rate", "AEの層にエクスプレッションを使う割合", ""),
}
VERSION = 3  # 数え方を変えたら上げる。古い数は、learn が元の表から数え直す
MOVES = {"ADBE Position", "ADBE Position_0", "ADBE Position_1", "ADBE Scale", "ADBE Rotate Z"}


def rate(hits: list, total: int) -> dict:
    return {"n": len(hits), "d": total, "ex": hits[:5]}


def dist(values: list) -> dict:
    return {"values": [round(v, 2) for v in values][:3000]}


def _fades(c: dict, tr: list[dict]) -> bool:
    """不透明度の動きか、同じ段でこの文字の頭か尻に付いたつなぎがあるか。"""
    return bool(roles.moving_keys(roles.opacity(c))) or any(c["s"] in (x["s"], x["cut"]) or c["e"] in (x["e"], x["cut"]) for x in tr)


def premiere(seq: dict) -> dict:
    fps, out = seq["fps"], {}
    pics, text = [c for _, c in roles.pictures(seq)], roles.words(seq)

    def at(c: dict) -> str:
        return f"{seq['name']} {roles.tc(c['s'], fps)}"

    shots = roles.shots(seq)
    if len(shots) > 2:
        out["shot_sec"] = dist([(b - a) / fps for a, b, _ in shots])
        pt = roles.picture_transitions(seq)
        out["pic_transition"] = rate([f"{seq['name']} {roles.tc(x['cut'], fps)}" for x in pt], max(len(pt), len(shots) - 1))
    video = [c for c in pics if c["kind"] == "media" and not roles.is_still(c)]
    still = [c for c in pics if roles.is_still(c)]
    if video:
        out["video_move"] = rate([at(c) for c in video if roles.moves(c)], len(video))
    nest = [c for c in pics if c["kind"] == "nest"]
    if video or nest:
        out["speed_change"] = rate([at(c) for c in video + nest if c.get("speed", 1) != 1], len(video + nest))
    low = min((i for i, _ in roles.pictures(seq)), default=0)
    over = [(i, c) for i, c in roles.pictures(seq) if i > low]
    if over:
        out["pic_fade"] = rate([at(c) for i, c in over if roles.fades_alone(seq, i, c)], len(over))
    if nest:
        out["nest_move"] = rate([at(c) for c in nest if roles.moves(c)], len(nest))
    if still:
        out["still_move"] = rate([at(c) for c in still if roles.moves(c)], len(still))
        zoom = []
        for c in still:
            k = roles.moving_keys(roles.motion(c).get("scale"))
            if k and k[-1][0] > k[0][0] and all(isinstance(x[1], (int, float)) for x in (k[0], k[-1])):
                zoom.append(abs(k[-1][1] - k[0][1]) / ((k[-1][0] - k[0][0]) / fps))
        if zoom:
            out["still_zoom_speed"] = dist(zoom)
    names = {c["name"] for c in video}
    voice = [c for _, c in roles.live(seq, "A") if c["name"] in names]
    if voice:
        out["voice_speed"] = rate([at(c) for c in voice if abs(c.get("speed", 1) - 1) > 0.02], len(voice))
    if text and seq["sec"] >= 5:
        out["text_per_min"] = dist([len(text) / (seq["sec"] / 60)])
        out["text_sec"] = dist([(c["e"] - c["s"]) / fps for c in text])
        real = [c for c in text if c["kind"] != "caption"]
        if real:
            tr = {t["i"]: t.get("tr", []) for t in seq["V"]}
            faded = [c for i, c in roles.live(seq) if roles.is_text(c) and _fades(c, tr[i])]
            out["text_fade"] = rate([at(c) for c in faded], len(real))
        pairs = [(x, y) for x, y in zip(text, text[1:]) if y["s"] >= x["e"]]
        if pairs:
            out["text_small_gap"] = rate([at(x) for x, y in pairs if 1 <= y["s"] - x["e"] <= 6], len(pairs))
        fonts = {f for c in real for f in roles.fonts_of(c)}
        if fonts:
            out["fonts"] = dist([len(fonts)])
    return out


def finishing(rough: dict, final: dict) -> dict:
    d, fps, out = _diff.compare(rough, final), rough["fps"], {}

    def ex(op: str) -> list[dict]:
        return [o for o in d["ops"] if o["op"] == op]

    def at(rows: list[dict]) -> list[str]:
        return [f"{final['name']} 粗編{roles.tc(o['at'], fps)} {o['what'][:30]}" for o in rows]

    def touched(op: str) -> list[str]:
        """手を入れた粗編の絵。新しく足した絵は入れず、1つの絵を割った物は1つに数える。"""
        return at(list({o["of"]: o for o in ex(op) if o["of"] is not None}.values()))

    if d["pictures"]:
        out["keep_length"] = {"n": d["same_length"], "d": d["pictures"], "ex": []}
        out["keep_part"] = {"n": d["same_part"], "d": d["pictures"], "ex": []}
        out["add_zoom"] = rate(touched("zoom"), d["pictures"])
        out["change_frame"] = rate(touched("transform"), d["pictures"])
        out["add_effect"] = rate(touched("effect"), d["pictures"])
        joints = [x[1] for x, y in zip(roles.shots(rough), roles.shots(rough)[1:]) if x[1] == y[0]]
        if joints:
            hit = {}
            for o in ex("transition"):
                near = min(joints, key=lambda f: abs(f - o["at"]))
                if abs(near - o["at"]) <= 12:
                    hit[near] = o
            out["add_transition"] = rate(at(list(hit.values())), len(joints))
    if final["sec"] >= 5:
        out["add_picture"] = dist([len(ex("insert")) / (final["sec"] / 60)])
        out["add_text"] = dist([len(ex("text_add")) / (final["sec"] / 60)])
    return out


def own_part(found: dict, rough: dict) -> dict:
    """人からもらった粗編を仕上げた案件で、本人の癖として数えてよい物だけを残す。
    カット・動き・音は粗編の人の物かもしれないので外す。文字は、粗編に1枚も無かった時だけ残す。"""
    return {k: v for k, v in found.items() if METRICS[k][0] == "text" and not roles.words(rough)}


def after_effects(doc: dict) -> dict:
    fade, move, over, linear, multi, blur, expr = [], [], [], [], [], [], []
    ease_in, ease_out = [], []
    n_fade = n_over = n_multi = n_layer = 0
    for comp in doc["comps"]:
        for layer in comp["L"]:
            if layer.get("null") or layer["ty"] in ("Camera", "Light"):
                continue
            where = f"{comp['n']} / {layer['n']}"
            n_layer += 1
            if layer.get("mb"):
                blur.append(where)
            if any("x" in q for q in layer.get("p", [])):
                expr.append(where)
            kinds = set()
            for q in layer.get("p", []):
                keys = q.get("kf", [])
                pairs = [(a, b) for a, b in zip(keys, keys[1:]) if a[1] != b[1] and b[0] - a[0] > 1]
                if not pairs:
                    continue
                if q["m"] == "ADBE Opacity":
                    kinds.add("opacity")
                    n_fade += 1
                    if all(a[3] == "LINEAR" and b[2] == "LINEAR" for a, b in pairs):
                        linear.append(where)
                    fade += [b[0] - a[0] for a, b in pairs]
                elif q["m"] in MOVES:
                    kinds.add(q["m"][:12])
                    move += [b[0] - a[0] for a, b in pairs]
                    for a, b in pairs:
                        if a[3] == "BEZIER" and a[5] is not None:
                            ease_out.append(a[5])
                        if b[2] == "BEZIER" and b[4] is not None:
                            ease_in.append(b[4])
                    v = [k[1][0] if isinstance(k[1], list) else k[1] for k in keys]
                    if len(v) >= 3 and all(isinstance(x, (int, float)) for x in v[:3]):
                        n_over += 1
                        first, back = v[1] - v[0], v[2] - v[1]
                        if first * back < 0 and abs(back) < abs(first) * 0.5:
                            over.append(where)
            if kinds:
                n_multi += 1
                if len(kinds) > 1:
                    multi.append(where)
    out = {}
    if n_layer:
        out["ae_motion_blur"] = rate(blur, n_layer)
        out["ae_expression"] = rate(expr, n_layer)
    for key, hits, total in (("ae_opacity_linear", linear, n_fade), ("ae_overshoot", over, n_over), ("ae_multi", multi, n_multi)):
        if total:
            out[key] = rate(hits, total)
    for key, values in (("ae_ease_in", ease_in), ("ae_ease_out", ease_out), ("ae_move_frames", move), ("ae_fade_frames", fade)):
        if values:
            out[key] = dist(values)
    return out


def _names(seqs: list[dict], docs: list[dict]) -> tuple[Counter, Counter, Counter]:
    fonts, fx, blend = Counter(), Counter(), Counter()
    for s in seqs:
        for _, c in roles.live(s):
            fonts.update(roles.fonts_of(c))
            fx.update(f["n"] or f["m"] for f in c.get("fx", []) if f["m"] not in ("AE.ADBE Motion", "AE.ADBE Opacity", "AE.ADBE Text", "AE.ADBE Graphic Group"))
            if c.get("blend"):
                blend[c["blend"]] += 1
    for d in docs:
        for comp in d["comps"]:
            for layer in comp["L"]:
                if layer.get("text", {}).get("font"):
                    fonts[layer["text"]["font"]] += 1
                fx.update("AE:" + (e["n"] or e["m"] or "?") for e in layer.get("fx", []))
                if layer.get("blend"):
                    blend["AE:" + layer["blend"]] += 1
    return fonts, fx, blend


def names_used(seqs: list[dict], docs: list[dict], given: dict | None = None) -> dict:
    """よく使う書体・エフェクト・重ね方。数ではなく、名前の一覧。given は、人からもらった粗編（元からある物を外す）。"""
    fonts, fx, blend = _names(seqs, docs)
    if given:
        for count, theirs in zip((fonts, fx, blend), _names([given], [])):
            for n in theirs:
                count.pop(n, None)
    return {"fonts": fonts.most_common(12), "effects": fx.most_common(20), "blend": blend.most_common(8)}


def quart(values: list) -> tuple[float, float, float]:
    v = sorted(values)
    n = len(v)
    return v[n // 4], v[n // 2], v[min(n - 1, n * 3 // 4)]


def value(m: dict) -> float | None:
    """案件1つ分の代表の数。割合は 0〜1、並びは真ん中。"""
    if "values" in m:
        return quart(m["values"])[1] if m["values"] else None
    return m["n"] / m["d"] if m["d"] else None


def merge(parts: list[dict]) -> dict:
    """同じ案件の数を1つにまとめる。"""
    out: dict = {}
    for part in parts:
        for k, m in part.items():
            if k not in out:
                out[k] = {x: (list(y) if isinstance(y, list) else y) for x, y in m.items()}
            elif "values" in m:
                out[k]["values"] += m["values"]
            else:
                out[k]["n"] += m["n"]
                out[k]["d"] += m["d"]
                out[k]["ex"] = (out[k]["ex"] + m["ex"])[:5]
    return out
