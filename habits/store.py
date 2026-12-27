"""自分のデータ（my/）の置き場と、JSON の読み書き。"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent


def home() -> Path:
    """自分のデータの置き場。環境変数 EDIT_HABITS_HOME で変えられる。"""
    p = Path(os.environ.get("EDIT_HABITS_HOME") or KIT / "my").expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p


def load(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save(path: Path, data) -> None:
    """途中で止まっても元のファイルが壊れないよう、別名に書いてから置きかえる。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def safe_name(name: str) -> str:
    """案件の名前を、フォルダ名に使える形にする。"""
    out = re.sub(r'[\\/:*?"<>|\s]+', "_", unicodedata.normalize("NFC", name)).strip("._")
    if not out:
        raise SystemExit("案件の名前が空です。")
    return out


def find(name: str, jobs: dict) -> str | None:
    """同じ置き場になる案件の、登録した名前。大文字と小文字は、Mac と Windows では同じフォルダになる。"""
    want = safe_name(name).casefold()
    return next((n for n in jobs if n.casefold() == want), None)


def projects() -> dict:
    return load(home() / "projects.json", {})


def save_projects(data: dict) -> None:
    save(home() / "projects.json", data)
