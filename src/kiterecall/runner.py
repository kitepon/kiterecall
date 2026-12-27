from . import history, phonebook, relay, tab, typesafe


def _phonebook_candidates(goal: str) -> list[dict]:
    records = phonebook.read()
    needle = goal.casefold()
    records.sort(
        key=lambda item: (
            item["goal"].casefold() == needle,
            needle in item["goal"].casefold() or item["goal"].casefold() in needle,
            item.get("useful_at", ""),
        ),
        reverse=True,
    )
    # 同じページは目的の数だけ記録があるので、一番上の1件だけを候補にする。
    pages: dict[str, dict] = {}
    for item in records:
        pages.setdefault(phonebook._comparable(item["url"]), item)
    return list(pages.values())[:80]


def _goal(goal: str) -> str:
    goal = goal.strip()
    if not goal:
        raise tab.PageError("Enter a goal")
    goal.encode("utf-8")  # UTF-8で表せない目的は、電話帳や判定へ渡す前に UnicodeEncodeError にする
    return goal


def _page_result(page: dict) -> dict:
    return {
        "url": page["url"],
        "title": page.get("title", ""),
        "visible_text": page.get("text", "")[:3000],
    }


def open_entry(goal: str) -> dict:
    goal = _goal(goal)
    source = "phonebook"
    selected = typesafe.choose(goal, _phonebook_candidates(goal))
    if selected is None:
        source = "history"
        selected = typesafe.choose(goal, history.search(goal))
    if selected is None:
        return {"status": "no_entry", "goal": goal}
    relay.ensure()
    target, page = tab.open_page(selected["url"])
    return {
        "status": "opened",
        "goal": goal,
        "source": source,
        "selected_url": selected["url"],
        "tab": target,
        "page": _page_result(page),
    }


def keep(goal: str, url: str) -> dict:
    goal = _goal(goal)
    relay.ensure()
    page = tab.find_page(url)
    useful, probability = typesafe.usefulness(goal, page)
    if useful:
        phonebook.remember(goal, page["url"], page["title"])
    return {
        "status": "kept",
        "goal": goal,
        "page": _page_result(page),
        "useful": useful,
        "usefulness_probability": probability,
        "saved": useful,
    }
