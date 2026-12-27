"""書き出した動画（か画像）そのもので、板の中の字と、写真の並びのずれを測る。

測れる物：1色の板や札（高さ300pxまで）の中の字、2枚以上並んだ四角い写真やカード。
測れない物：半透明やグラデーションの板、線だけの枠、写真の上の札、重ねて散らした写真。
数はどれも 1080p に直した px。
"""
from __future__ import annotations

from pathlib import Path

try:
    import cv2
    import numpy as np
except ImportError:
    raise SystemExit("動画の点検の部品がまだです。先に：python kit.py setup --video") from None

TOL = 4  # これを超えたら「ずれ」
STEP = 15  # 何コマおきに見るか


def _same(a, b, limit: float) -> bool:
    return max(abs(p - q) for p, q in zip(a, b)) < limit


def _plates(im, k: float):
    """1色で塗られた四角のうち、中に穴（字）がある物を (箱, 色) で返す。"""
    h, w = im.shape[:2]
    q = cv2.medianBlur(im, 3).astype(np.int32) // 6
    key = q[..., 0] * 4096 + q[..., 1] * 64 + q[..., 2]
    count, wide = np.bincount(key.ravel()), im.astype(np.int16)
    for v in np.argsort(-count)[:16]:
        if count[v] < h * w * 0.002:
            break
        color = np.median(im[key == v], axis=0).astype(np.int16)
        mask = (np.abs(wide - color).max(2) <= 10).astype(np.uint8)
        _, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
        for i in np.where(stats[1:, 4] > h * w * 0.0008)[0] + 1:
            x, y, bw, bh, area = map(int, stats[i])
            if not 26 * k <= bh <= 300 * k or bw < 50 * k or area < bw * bh * 0.3:
                continue
            part = (labels[y : y + bh, x : x + bw] == i).astype(np.uint8)
            outline, _ = cv2.findContours(part, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            full = np.zeros_like(part)
            cv2.drawContours(full, outline, -1, 1, -1)
            if full.mean() >= 0.96:
                yield (x, y, x + bw, y + bh), color


def plates(im) -> list[dict]:
    """板ごとの、字の墨から端までの余白。半分の大きさで見つけ、元の大きさで測る。"""
    h, w = im.shape[:2]
    k, found = min(h, w) / 1080, []
    half = cv2.resize(im, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    for (x0, y0, x1, y1), color in _plates(half, k / 2):
        x0, y0, x1, y1 = max(x0 * 2 - 4, 0), max(y0 * 2 - 4, 0), min(x1 * 2 + 4, w), min(y1 * 2 + 4, h)
        on = np.abs(im[y0:y1, x0:x1].astype(np.int16) - color).max(2) <= 26
        ys, xs = np.where(on.mean(1) > 0.35)[0], np.where(on.mean(0) > 0.35)[0]
        if len(ys) < 8 or len(xs) < 8:
            continue
        top, bottom, left, right = ys[0], ys[-1] + 1, xs[0], xs[-1] + 1
        hole, edge = (~on[top:bottom, left:right]).astype(np.uint8), max(2, int(4 * k))
        hole[:edge] = hole[-edge:] = 0
        hole[:, :edge] = hole[:, -edge:] = 0
        if not 0.03 < hole.mean() < 0.6:
            continue
        _, _, s, _ = cv2.connectedComponentsWithStats(hole, connectivity=8)
        s = s[1:]
        s = s[s[:, 4] >= 8 * k * k]
        hh, ww = hole.shape
        # 端にくっついた長い物は、字でなく枠の線
        touch = (s[:, 0] <= edge + 1) | (s[:, 1] <= edge + 1) | (s[:, 0] + s[:, 2] >= ww - edge - 1) | (s[:, 1] + s[:, 3] >= hh - edge - 1)
        line = (s[:, 2] > ww * 0.5) | (s[:, 3] > hh * 0.8) | (s[:, 2] < 8 * k) | (s[:, 3] < 8 * k)
        s = s[~(touch & line)]
        if len(s) < 2:
            continue
        ix0, iy0, ix1, iy1 = s[:, 0].min(), s[:, 1].min(), (s[:, 0] + s[:, 2]).max(), (s[:, 1] + s[:, 3]).max()
        if iy1 - iy0 < 0.3 * hh or max(iy0, hh - iy1) > (iy1 - iy0) * 1.3:
            continue
        box = (int(x0 + left), int(y0 + top), int(x0 + right), int(y0 + bottom))
        found.append({"box": box, "left": ix0 / k, "right": (ww - ix1) / k, "top": iy0 / k, "bottom": (hh - iy1) / k})
    out: list[dict] = []
    for b in sorted(found, key=lambda b: -(b["box"][2] - b["box"][0]) * (b["box"][3] - b["box"][1])):
        if not any(_same(b["box"], c["box"], 8) for c in out):
            out.append(b)
    return out


def _cards(im) -> tuple[list[tuple], float]:
    """写真やカードらしい四角を、輪郭と「地の色でない塊」の両方から探す。"""
    h, w = im.shape[:2]
    k, found = min(h, w) / 1080, []

    def keep(x, y, bw, bh) -> bool:
        inside = x > 2 and y > 2 and x + bw < w - 2 and y + bh < h - 2
        big = bw >= 90 * k and bh >= 90 * k and bw * bh <= w * h * 0.6
        return inside and big and not any(_same((x, y, x + bw, y + bh), (a, b, a + p, b + q), 14 * k) for a, b, p, q in found)

    edges = np.zeros((h, w), np.uint8)
    for c in cv2.split(cv2.GaussianBlur(im, (3, 3), 0)):
        edges |= cv2.Canny(c, 30, 90)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    for c in cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, bw, bh = cv2.boundingRect(c)
        if keep(x, y, bw, bh) and cv2.contourArea(cv2.convexHull(c)) >= bw * bh * 0.95 and cv2.contourArea(c) >= bw * bh * 0.85:
            found.append((x, y, bw, bh))
    q = im.astype(np.int32) // 8
    key = q[..., 0] * 1024 + q[..., 1] * 32 + q[..., 2]
    ground = np.median(im[key == int(np.bincount(key.ravel()).argmax())], axis=0)
    mask = (np.abs(im.astype(np.int16) - ground.astype(np.int16)).max(2) > 12).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    for x, y, bw, bh, area in cv2.connectedComponentsWithStats(mask, connectivity=4)[2][1:].tolist():
        if area >= bw * bh * 0.96 and keep(x, y, bw, bh):
            found.append((x, y, bw, bh))

    def within(r, s) -> bool:
        return r != s and s[0] <= r[0] + 3 and s[1] <= r[1] + 3 and s[0] + s[2] >= r[0] + r[2] - 3 and s[1] + s[3] >= r[1] + r[3] - 3

    return [r for r in found if not any(within(r, s) for s in found)], k


def rows(im) -> list[dict]:
    """同じ大きさで並んだ四角の、間かくとそろえ。"""
    cards, k = _cards(im)
    out = []
    for ax in (0, 1):
        used: set[int] = set()
        for i, a in enumerate(cards):
            if i in used:
                continue
            group = [
                j
                for j, b in enumerate(cards)
                if j not in used
                and abs(b[2] - a[2]) < a[2] * 0.06
                and abs(b[3] - a[3]) < a[3] * 0.06
                and abs((b[1 - ax] + b[3 - ax] / 2) - (a[1 - ax] + a[3 - ax] / 2)) < a[3 - ax] * 0.25
            ]
            if len(group) < 2:
                continue
            used |= set(group)
            line = sorted((cards[j] for j in group), key=lambda r: r[ax])
            gaps = [(b[ax] - a2[ax] - a2[2 + ax]) / k for a2, b in zip(line, line[1:])]
            if min(gaps) >= -2:
                out.append({"dir": "横" if ax == 0 else "縦", "cards": line, "gaps": gaps, "align": [r[1 - ax] / k for r in line]})
    return out


def _frames(path: str):
    if Path(path).suffix.lower() in (".png", ".jpg", ".jpeg"):
        im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        if im is None:
            raise SystemExit(f"画像を開けません：{path}")
        return [(0, im)], 1.0, 1
    video = cv2.VideoCapture(path)
    if not video.isOpened():
        raise SystemExit(f"動画を開けません：{path}")

    def walk():
        n = 0
        while video.grab():
            if n % STEP == 0:
                ok, f = video.retrieve()
                if ok:
                    yield n, f
            n += 1

    return walk(), video.get(cv2.CAP_PROP_FPS) or 30.0, 2


def run(path: str) -> int:
    """ずれの件数を返す。動いている途中は数えない（同じ形が続けて見えた物だけ）。"""
    frames, fps, need = _frames(path)
    seen: dict[tuple, list] = {}
    total = 0
    for n, im in frames:
        total += 1
        for b in plates(im):
            key = ("板", *(round(v / 6) for v in b["box"]), *(round(b[x] / 3) for x in ("left", "right", "top", "bottom")))
            ng = abs(b["bottom"] - b["top"]) > TOL or abs(b["right"] - b["left"]) > TOL
            note = f"板の中の字 {b['box']}：上{b['top']:.0f} 下{b['bottom']:.0f} 左{b['left']:.0f} 右{b['right']:.0f}"
            seen.setdefault(key, [n, 0, ng, note])[1] += 1
        for r in rows(im):
            key = (r["dir"], *(round(v / 8) for c in r["cards"] for v in c))
            ng = max(r["gaps"]) - min(r["gaps"]) > TOL or max(r["align"]) - min(r["align"]) > TOL
            note = f"{r['dir']}に{len(r['cards'])}枚：間かく{[round(v) for v in r['gaps']]} そろえ{[round(v) for v in r['align']]}"
            seen.setdefault(key, [n, 0, ng, note])[1] += 1
    kept = [v for v in sorted(seen.values(), key=lambda v: v[0]) if v[1] >= need]
    for n, _, ng, note in kept:
        print(("  見直す  " if ng else "  よし    ") + f"{n}コマ（{n / fps:.1f}秒） {note}")
    if not kept:
        print(f"  見たコマ {total}：測れる板も並びも、見つかりません（半透明の板などは測れません。目で見てください）")
    return sum(v[2] for v in kept)
