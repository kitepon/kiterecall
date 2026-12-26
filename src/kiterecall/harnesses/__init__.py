"""ハーネスへの適合。各ハーネスに `kiterecall` の呼び方をスキルとして入れる。

各ハーネスのモジュールは ``NAME``・``NOTES``（そのハーネスでの実行上の注意）と
``detect()``・``skill_dir()`` を持つ。スキル本文の共通部分は ``skill.md`` にある。
"""

from pathlib import Path
from types import ModuleType

from ..paths import write_atomic
from . import claude, codex, cursor, grok

ALL: dict[str, ModuleType] = {module.NAME: module for module in (claude, codex, cursor, grok)}
MARKER = "<!-- kiterecall:managed -->"
# shortcut: jev-bookmarks が入れたスキルの後片づけ。二つ先の版で削除する。
LEGACY_MARKER = "<!-- jev-bookmarks:managed -->"


class HarnessError(RuntimeError):
    pass


def skill_text(harness: ModuleType) -> str:
    template = (Path(__file__).with_name("skill.md")).read_text(encoding="utf-8")
    return template.replace("{harness_notes}", harness.NOTES.strip()) + "\n"


def _skill_file(harness: ModuleType) -> Path:
    return harness.skill_dir() / "SKILL.md"


def _legacy_file(harness: ModuleType) -> Path:
    return harness.skill_dir().with_name("jev-bookmarks") / "SKILL.md"


def _read_skill(path: Path) -> str:
    # 他人のスキルが UTF-8 でなくても、目印の有無は確かめられる。
    return path.read_text(encoding="utf-8", errors="replace")


def _remove_managed(path: Path, marker: str) -> bool:
    """自分の目印があるスキルだけを消す。空になったフォルダーも消す。"""
    if not path.is_file() or marker not in _read_skill(path):
        return False
    path.unlink()
    if not any(path.parent.iterdir()):
        path.parent.rmdir()
    return True


def uninstall() -> list[str]:
    return [
        str(path)
        for harness in ALL.values()
        for path, marker in ((_skill_file(harness), MARKER), (_legacy_file(harness), LEGACY_MARKER))
        if _remove_managed(path, marker)
    ]


def install(names: list[str] | None = None) -> list[dict]:
    """指定のハーネス（省略時は検出できた全部）にスキルを入れる。何度実行しても同じ結果になる。"""
    if names:
        unknown = [name for name in names if name not in ALL]
        if unknown:
            raise HarnessError(f"Unsupported harness: {', '.join(unknown)} (choose from {', '.join(ALL)})")
        targets = [ALL[name] for name in names]
    else:
        targets = [harness for harness in ALL.values() if harness.detect()]
        if not targets:
            raise HarnessError("None of Claude Code, Codex, Cursor or Grok Build was found")
    results = []
    for harness in targets:
        path = _skill_file(harness)
        text = skill_text(harness)
        current = _read_skill(path) if path.is_file() else None
        if current is not None and MARKER not in current:
            raise HarnessError(f"{path} is another kiterecall skill and was not changed")
        if current != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(path, text.encode("utf-8"))
        _remove_managed(_legacy_file(harness), LEGACY_MARKER)
        results.append({"harness": harness.NAME, "skill": str(path), "changed": current != text})
    return results


def status() -> dict:
    report = {}
    for harness in ALL.values():
        path = _skill_file(harness)
        current = _read_skill(path) if path.is_file() else None
        report[harness.NAME] = {
            "detected": harness.detect(),
            "skill": str(path),
            "installed": current is not None and MARKER in current,
            "current": current == skill_text(harness),
        }
    return report
