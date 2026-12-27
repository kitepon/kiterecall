import json
import os
import re
import string
import subprocess
from urllib.parse import urlsplit

import httpx

from . import platforms


class TypeSafeError(RuntimeError):
    pass


def _redact(text: str) -> str:
    # 通信の失敗は、ヘッダーの値（キー）を含むことがある。
    key = os.environ.get("TYPESAFE_API_KEY", "").strip()
    return text.replace(key, "[TYPESAFE_API_KEY]") if key else text


def _answer_command(command: str) -> list[str] | str:
    system = platforms.current()
    program, *rest = system.split_command(command)
    if not os.path.dirname(program) and not os.path.splitdrive(program)[0]:
        # 名前だけの指定は、作業中のプロジェクトから選ばない。
        found = platforms.find_program(program)
        if found is None:
            raise TypeSafeError(f"The TYPESAFE_ANSWER_COMMAND program is not on PATH: {program}")
        program = found
    return system.command_line([program, *rest])


def _evaluate(state: dict, questions: dict) -> dict:
    payload = {"model": "jev-latest", "state": state, "questions": questions}
    command = os.environ.get("TYPESAFE_ANSWER_COMMAND")
    if command:
        # キーを端末に置かない構成。コマンドが要求JSONを標準入力で受け、応答JSONを標準出力へ返す。
        try:
            output = platforms.current().run_bounded(_answer_command(command), json.dumps(payload), timeout=45)
            return json.loads(output)["answers"]
        except subprocess.CalledProcessError as exc:
            # str(exc) はコマンドの全文を含むので使わない。伏せてから切り、キーの切れ端を残さない。
            detail = _redact((exc.stderr or "").strip())[-300:]
            detail = detail or f"TYPESAFE_ANSWER_COMMAND exited with status {exc.returncode}"
            raise TypeSafeError(f"The TypeSafe judgment failed: {detail}") from exc
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
            raise TypeSafeError(f"The TypeSafe judgment failed: {_redact(str(exc))}") from exc
    key = os.environ.get("TYPESAFE_API_KEY")
    if not key:
        raise TypeSafeError("Neither TYPESAFE_API_KEY nor TYPESAFE_ANSWER_COMMAND is set in the typesafe_env file")
    try:
        response = httpx.post(
            "https://api.typesafe.ai/v1/systemone",
            headers={"Authorization": f"Bearer {key}"},
            json=payload,
            timeout=30,
        )
        response.raise_for_status()
        return response.json()["answers"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise TypeSafeError(f"The TypeSafe judgment failed: {_redact(str(exc))}") from None


def _display_url(url: str) -> str:
    """ホスト名・既定でないポート・パスだけ。利用者情報（``user:pass@``）とクエリは含めない。"""
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parsed.port
    except ValueError:
        port = None
    if port and port != {"http": 80, "https": 443}.get(parsed.scheme):
        host = f"{host}:{port}"
    return f"{host}{parsed.path or '/'}"[:180]


# \w はかなや漢字も含むので、ドメインの終わりと名前の始まりは文字の種類で決める。
_ASCII_LOCAL = frozenset(string.ascii_letters + string.digits + "._%+-")
_SEPARATORS = frozenset("._%+-")
# 点のあるドメインか localhost。最後の部分は英字、または英字でない文字（ひらがなを除く）の並び。
_DOMAIN = re.compile(
    r"[@＠](?:(?:(?:[^\W_]|-)++\.)+(?:[A-Za-z]{2,}|[^\x00-\x7f\W\d_\u3040-\u309f]{2,})|localhost(?![A-Za-z0-9-]))"
)
# 桁の並びは長さを問わず伏せる。区切り（半角・全角）でつながる桁は一つの値とみなす。
_NUMBER = re.compile(r"\d(?:[\d,.\-/: \t，．－／：　−‐‑–—ー]*\d)?")


def _local_kind(character: str) -> str | None:
    if character in _ASCII_LOCAL:
        return "ascii"
    return "other" if character > "\x7f" and character.isalnum() else None


def _mask_email(text: str) -> str:
    """``@`` の後ろを先に探し、前へたどる。全部の位置から ``@`` を探すと、長さの2乗の時間がかかる。"""
    parts, done = [], 0
    for domain in _DOMAIN.finditer(text):
        start = at = domain.start()
        kind = _local_kind(text[at - 1]) if at > done else None
        while kind and start > done:
            found = _local_kind(text[start - 1])
            # 半角と全角などをまたぐのは、区切り記号でつながる時だけ（「アリス.suzuki」は一つ、「連絡先user」は別）。
            if found is None or (found != kind and not _SEPARATORS & {text[start - 1], text[start]}):
                break
            start, kind = start - 1, found
        if start < at:
            parts += [text[done:start], "[EMAIL]"]
            done = domain.end()
    return "".join([*parts, text[done:]])


def _mask(text: str) -> str:
    return _NUMBER.sub("[NUM]", _mask_email(text))


ENTRY_INSTRUCTIONS = (
    "ブラウザ操作エージェントがこのページから操作を始めて、目的を果たせるページまで数回のクリックでたどり着けるかで選ぶ。"
    "目的のページそのものが候補にあればそれを選ぶ。"
    "無くても、同じサイトやサービスの入口（トップ、ドキュメントの目次や導入ページ、ダッシュボード）があればそれを選ぶ。"
    "目的と関係するサイトやサービスの候補が一つも無い時だけnoneを選ぶ。"
)


def choose(goal: str, candidates: list[dict]) -> dict | None:
    if not candidates:
        return None
    if len(candidates) > 80:
        raise ValueError("Jev accepts at most 80 candidates")
    criteria = {
        f"c{index}": f"{(candidate.get('title') or '無題')[:500]} | {_display_url(candidate['url'])}"
        for index, candidate in enumerate(candidates)
    }
    criteria["none"] = "どの候補も、目的と関係するサイトやサービスのページではない"
    # 入口は目的のページそのものでなくてよい。そこから上流の操作でたどれれば足りる。
    answers = _evaluate(
        {"goal": goal},
        {
            "page": {
                "type": "choice",
                "instructions": ENTRY_INSTRUCTIONS,
                "criteria": criteria,
            }
        },
    )
    try:
        selected = answers["page"]["choice"]
        if selected == "none":
            return None
        index = int(selected.removeprefix("c"))
        if selected != f"c{index}" or not 0 <= index < len(candidates):
            raise ValueError("Invalid candidate ID")
        return candidates[index]
    except (KeyError, TypeError, ValueError) as exc:
        raise TypeSafeError("TypeSafe chose a URL outside the candidates") from exc


def usefulness(goal: str, page: dict) -> tuple[bool, float]:
    visible = _mask(page.get("text", ""))[:1800]
    answers = _evaluate(
        {
            "goal": goal,
            "page": {
                "url": _display_url(page["url"]),
                "title": page.get("title", ""),
                "visible_text": visible,
            },
        },
        {
            "useful": {
                "type": "noul",
                "instructions": "現在のページは、ユーザーの目的を進めるために役立つページですか。",
                "criteria": {
                    "true": "表示された内容や操作先が目的に直接役立つ",
                    "false": "目的と無関係、エラー、ログイン待ち、または使える内容が見えない",
                },
            }
        },
    )
    try:
        probability = float(answers["useful"]["noul"])
        if not 0 <= probability <= 1:
            raise ValueError("Probability out of range")
    except (KeyError, TypeError, ValueError) as exc:
        raise TypeSafeError("TypeSafe returned an invalid usefulness judgment") from exc
    return probability >= 0.75, probability
