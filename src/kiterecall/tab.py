"""KiteTab中継経由の、短いCDP接続。スコープのタブを開く・探す・読むだけで、操作はしない。"""

import json
import os
import re
import time
from contextlib import contextmanager
from urllib.parse import quote, urlsplit, urlunsplit

import websockets

from . import relay
from .install import BrowserSetupError

LOAD_SECONDS = 15
_SCOPE = re.compile(r"(?!-)[A-Za-z0-9_-]{1,48}")
# document.title などは name 属性を持つ form や img に隠されるので、Document.prototype から読む。
_READ = (
    "(() => { const own = (name) => Reflect.get(Document.prototype, name, document);"
    " return [location.href, own('title'), (own('body')?.innerText ?? '').slice(0, 20000), own('readyState')]; })()"
)


class PageError(RuntimeError):
    pass


def scope() -> str:
    name = os.environ.get("KITETAB_SCOPE") or "kiterecall"
    if not _SCOPE.fullmatch(name):
        raise BrowserSetupError(f"Invalid KITETAB_SCOPE: {name} (1-48 letters, digits, _ or -)")
    return name


def canonical(url: str) -> str:
    """Chromeが表示するURLと比べられる形。http(s) 以外はPageError。"""
    try:
        parts = urlsplit(url.strip())
        scheme, host, port = parts.scheme.lower(), parts.hostname, parts.port
        if scheme not in {"http", "https"} or not host:
            raise ValueError
        host = f"[{host}]" if ":" in host else host.encode("idna").decode("ascii")
    except (ValueError, UnicodeError) as exc:
        raise PageError(f"Not an http(s) URL: {url}") from exc
    if port and port != {"http": 80, "https": 443}[scheme]:
        host = f"{host}:{port}"
    if "@" in parts.netloc:
        host = f"{parts.netloc.rsplit('@', 1)[0]}@{host}"
    safe = "!#$%&'()*+,/:;=?@[]-._~"
    return urlunsplit((scheme, host, quote(parts.path or "/", safe=safe), quote(parts.query, safe=safe),
                       quote(parts.fragment, safe=safe)))


class _Cdp:
    def __init__(self, connection):
        self.connection = connection
        self.last = 0

    def __call__(self, method: str, params: dict | None = None, session: str | None = None) -> dict:
        self.last += 1
        message = {"id": self.last, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        self.connection.send(json.dumps(message))
        while True:
            reply = json.loads(self.connection.recv(timeout=30))
            if reply.get("id") != self.last:
                continue
            if error := reply.get("error"):
                raise PageError(f"{method}: {error.get('message')}")
            return reply.get("result", {})


@contextmanager
def _browser():
    state = relay.read_state()
    if state is None:
        raise PageError("No KiteTab relay endpoint")
    try:
        # "ab-" は kitetab の ab と mcp --scope が使う区画で、切断してもタブが残る。
        with relay.open_socket(state, f"ab-{scope()}") as connection:
            yield _Cdp(connection)
    except (OSError, TimeoutError, ValueError, websockets.WebSocketException) as exc:
        raise PageError(f"Cannot connect to the dedicated Chrome: {exc}") from exc


def _attach(cdp: _Cdp, target: str) -> str:
    return cdp("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]


def _read(cdp: _Cdp, session: str) -> tuple[dict, str]:
    reply = cdp("Runtime.evaluate", {"expression": _READ, "returnByValue": True}, session)
    value = reply.get("result", {}).get("value")
    if "exceptionDetails" in reply or not (isinstance(value, list) and len(value) == 4 and isinstance(value[0], str)):
        raise PageError("Cannot read the page")
    url, title, text, ready = value
    # 値はページ側のスクリプトしだい。電話帳に書ける文字列にそろえる（切れた絵文字は ? になる）。
    title, text = (v.encode("utf-8", "replace").decode() if isinstance(v, str) else "" for v in (title, text))
    return {"url": url, "title": title, "text": text}, ready if isinstance(ready, str) else ""


def open_page(url: str) -> tuple[str, dict]:
    """背面のタブでURLを開き、(targetId, 読めたページ) を返す。"""
    url = canonical(url)
    with _browser() as cdp:
        target = cdp("Target.createTarget", {"url": "about:blank"})["targetId"]
        try:
            session = _attach(cdp, target)
            # 先に有効にしないと、遷移でレンダラーが替わった後の命令に返事が来ないことがある（macOSで再現）。
            cdp("Page.enable", session=session)
            failure = cdp("Page.navigate", {"url": url}, session).get("errorText")
            deadline = time.monotonic() + LOAD_SECONDS
            page = None
            while True:
                try:
                    page, ready = _read(cdp, session)
                except PageError:
                    ready = None  # 遷移の途中は実行先が入れ替わる
                loaded = page is not None and page["url"] != "about:blank" and ready == "complete"
                blank = page is None or page["url"] == "about:blank" or page["url"].startswith("chrome-error:")
                if failure and blank:
                    raise PageError(f"Cannot open the page: {url}: {failure}")
                if loaded or time.monotonic() > deadline:
                    break
                time.sleep(0.1)
            if blank:
                raise PageError(f"Cannot open the page: {url}")
            cdp("Target.detachFromTarget", {"sessionId": session})
        except BaseException:
            cdp("Target.closeTarget", {"targetId": target})
            raise
    return target, page


def find_page(url: str) -> dict:
    """このスコープで、いまそのURLを表示しているタブの中身。"""
    wanted = canonical(url)
    with _browser() as cdp:
        for target in cdp("Target.getTargets")["targetInfos"]:
            if target["type"] != "page":
                continue
            try:
                if canonical(target["url"]) != wanted:
                    continue
            except PageError:
                continue
            session = _attach(cdp, target["targetId"])
            try:
                page, _ = _read(cdp, session)
            finally:
                cdp("Target.detachFromTarget", {"sessionId": session})
            if canonical(page["url"]) == wanted:
                return page
    raise PageError(f"No tab shows this URL (scope {scope()}): {wanted}")
