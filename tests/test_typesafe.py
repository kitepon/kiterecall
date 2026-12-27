import random
import re
import sys
import time

import pytest

from kiterecall import typesafe


def test_answer_command_replaces_the_key_and_reports_its_failure(monkeypatch, tmp_path):
    ok = tmp_path / "ok.py"
    ok.write_text("import json,sys; r=json.load(sys.stdin); print(json.dumps({'answers': {'echo': r['state']}}))")
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    monkeypatch.setenv("TYPESAFE_ANSWER_COMMAND", f"{sys.executable} {ok}")
    assert typesafe._evaluate({"goal": "g"}, {}) == {"echo": {"goal": "g"}}
    fail = tmp_path / "fail.py"
    fail.write_text("import sys; sys.exit('curl: (22) 401')")
    monkeypatch.setenv("TYPESAFE_ANSWER_COMMAND", f"{sys.executable} {fail}")
    with pytest.raises(typesafe.TypeSafeError, match="401"):
        typesafe._evaluate({}, {})


def test_answer_command_name_is_looked_up_outside_the_project(monkeypatch, tmp_path):
    (tmp_path / "helper").touch(mode=0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", ".")
    monkeypatch.setenv("TYPESAFE_ANSWER_COMMAND", "helper --mode jev")
    with pytest.raises(typesafe.TypeSafeError, match="not on PATH: helper"):
        typesafe._evaluate({}, {})


def test_email_masking_matches_the_single_expression_it_replaces():
    expression = re.compile(r"(?:[A-Za-z0-9._%+-]+|[^\x00-\x7f\s@]+)@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
    pick = random.Random(4)
    for _ in range(20000):
        text = "".join(pick.choice("abZ19._%+-@@. 　\n、あ判!_:") for _ in range(pick.randrange(24)))
        assert typesafe._mask_email(text) == expression.sub("[EMAIL]", text), repr(text)


@pytest.mark.parametrize("text", ["判" * 20000, "a" * 20000, "判" * 20000 + "@", "a" * 20000 + "@a.jp",
                                  "判@" * 10000, "a@" * 10000],
                         # 長い本文を試験名にしない。Windowsは32,767文字を超える環境変数を作れない。
                         ids=["cjk", "ascii", "cjk-at", "ascii-email", "cjk-ats", "ascii-ats"])
def test_masking_a_long_unbroken_text_is_fast(text):
    started = time.monotonic()
    typesafe._mask(text)
    assert time.monotonic() - started < 0.2


def test_entry_choice_asks_for_a_reachable_start_not_only_the_target(monkeypatch):
    asked = {}

    def evaluate(state, questions):
        asked.update(questions["page"])
        return {"page": {"choice": "c0"}}

    monkeypatch.setattr(typesafe, "_evaluate", evaluate)
    intro = {"url": "https://docs.example.com/introduction", "title": "Introduction"}
    assert typesafe.choose("Noulの説明ページを開く", [intro]) == intro
    # 目的のページが候補に無くても、同じサイトの入口は選べるように問う。noneは関係するサイトが無い時だけ。
    assert "たどり着けるか" in asked["instructions"]
    assert "同じサイトやサービスの入口" in asked["instructions"]
    assert asked["criteria"]["none"] == "どの候補も、目的と関係するサイトやサービスのページではない"

    monkeypatch.setattr(typesafe, "_evaluate", lambda state, questions: {"page": {"choice": "none"}})
    assert typesafe.choose("Amazonで電池を注文する", [intro]) is None
