import pytest

from kiterecall import history, phonebook, relay, runner, tab, typesafe

PAGE = {"url": "https://example.com/", "title": "Example Domain", "text": "x" * 5000}


@pytest.fixture(autouse=True)
def _no_relay(monkeypatch):
    monkeypatch.setattr(relay, "ensure", lambda: None)


def test_phonebook_candidates_hold_each_page_once(monkeypatch):
    often = [{"goal": f"goal {n}", "url": "https://example.com" + "/" * (n % 2), "useful_at": f"2026-12-{n + 1:02}"}
             for n in range(20)]
    older = [{"goal": "old", "url": f"https://example.com/?page={n}", "useful_at": "2026-01-01"} for n in range(79)]
    monkeypatch.setattr(phonebook, "read", lambda: often + older)
    candidates = runner._phonebook_candidates("something")
    assert [item["goal"] for item in candidates] == ["goal 19", *["old"] * 79]


def test_open_picks_phonebook_then_history_and_opens_the_tab(monkeypatch):
    monkeypatch.setattr(phonebook, "read", lambda: [])
    monkeypatch.setattr(history, "search", lambda goal: [{"url": "https://example.com/", "title": "Example"}])
    monkeypatch.setattr(typesafe, "choose", lambda goal, candidates: candidates[0] if candidates else None)
    monkeypatch.setattr(tab, "open_page", lambda url: ("T1", PAGE))
    result = runner.open_entry(" 開く ")
    assert (result["status"], result["source"], result["tab"], result["goal"]) == ("opened", "history", "T1", "開く")
    assert len(result["page"]["visible_text"]) == 3000


def test_a_phonebook_hit_does_not_read_the_history(monkeypatch):
    monkeypatch.setattr(phonebook, "read", lambda: [{"goal": "開く", "url": PAGE["url"], "title": "Example"}])
    monkeypatch.setattr(history, "search", lambda goal: pytest.fail("履歴を読んだ"))
    monkeypatch.setattr(typesafe, "choose", lambda goal, candidates: candidates[0])
    monkeypatch.setattr(tab, "open_page", lambda url: ("T1", PAGE))
    assert runner.open_entry("開く")["source"] == "phonebook"


def test_open_without_entry_opens_no_tab(monkeypatch):
    monkeypatch.setattr(phonebook, "read", lambda: [])
    monkeypatch.setattr(history, "search", lambda goal: [])
    monkeypatch.setattr(typesafe, "choose", lambda goal, candidates: None)
    monkeypatch.setattr(relay, "ensure", lambda: pytest.fail("中継を起動した"))
    monkeypatch.setattr(tab, "open_page", lambda url: pytest.fail("タブを開いた"))
    assert runner.open_entry("残高") == {"status": "no_entry", "goal": "残高"}
    with pytest.raises(tab.PageError):
        runner.open_entry("  ")


@pytest.mark.parametrize("useful", [True, False])
def test_keep_saves_only_a_useful_page(monkeypatch, useful):
    saved = []
    monkeypatch.setattr(tab, "find_page", lambda url: PAGE)
    monkeypatch.setattr(typesafe, "usefulness", lambda goal, page: (useful, 0.9 if useful else 0.1))
    monkeypatch.setattr(phonebook, "remember", lambda *args: saved.append(args))
    result = runner.keep("開く", "https://example.com")
    assert result["status"] == "kept" and result["saved"] is useful
    assert saved == ([("開く", PAGE["url"], PAGE["title"])] if useful else [])


def test_url_is_compared_the_way_chrome_shows_it():
    assert tab.canonical("HTTPS://Example.com:443") == "https://example.com/"
    assert tab.canonical("http://example.com:8080/a b?q=あ#f") == "http://example.com:8080/a%20b?q=%E3%81%82#f"
    assert tab.canonical("https://例え.jp/x%20y") == "https://xn--r8jz45g.jp/x%20y"
    for bad in ("file:///etc/passwd", "example.com", "https://", "http://[x"):
        with pytest.raises(tab.PageError):
            tab.canonical(bad)


def test_scope_is_the_product_default_and_validated(monkeypatch):
    monkeypatch.delenv("KITETAB_SCOPE", raising=False)
    assert tab.scope() == "kiterecall"
    monkeypatch.setenv("KITETAB_SCOPE", "../x")
    with pytest.raises(tab.BrowserSetupError):
        tab.scope()
