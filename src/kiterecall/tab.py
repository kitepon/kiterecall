"""KiteTab中継経由の、短いCDP接続。スコープのタブを開く・探す・読むだけで、操作はしない。"""

import json
import os
import re
import time
from contextlib import contextmanager, suppress
from urllib.parse import quote, urlsplit, urlunsplit

import websockets

from . import relay
from .platforms import BrowserSetupError

NAVIGATE_SECONDS = 30  # サイトが答えるまで
LOAD_SECONDS = 15  # 答えたページが読めるまで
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
    cleaned = url.strip()
    try:
        # urlsplit はタブや改行を黙って捨てるので、その前に断る。
        if any(ord(c) < 0x20 or ord(c) == 0x7F for c in cleaned):
            raise ValueError
        parts = urlsplit(cleaned)
        # バックスラッシュや空白は、Chromeと Python で接続先の解釈が分かれる。
        if any(c == "\\" or c.isspace() or ord(c) < 0x20 or ord(c) == 0x7F for c in parts.netloc):
            raise ValueError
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
    try:
        path, query, fragment = (quote(v, safe=safe) for v in (parts.path or "/", parts.query, parts.fragment))
    except UnicodeError as exc:
        raise PageError(f"Not an http(s) URL: {url}") from exc
    return urlunsplit((scheme, host, path, query, fragment))


class _Cdp:
    def __init__(self, connection):
        self.connection = connection
        self.last = 0
        self.answered = False  # Chromeから一度でも返事か知らせが届いたか
        self.alert_session: str | None = None  # このセッションの alert は、その場で閉じる

    def _send(self, method: str, params: dict | None, session: str | None) -> int:
        self.last += 1
        message = {"id": self.last, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        self.connection.send(json.dumps(message))
        return self.last

    def __call__(
        self, method: str, params: dict | None = None, session: str | None = None, timeout: float = 30
    ) -> dict:
        request_id = self._send(method, params, session)
        deadline = time.monotonic() + timeout
        while True:
            reply = json.loads(self.connection.recv(timeout=max(0, deadline - time.monotonic())))
            # 中継がChromeを失った時の返事。OSError なので、open_page の読取の繰り返しに飲まれず _browser へ届く。
            if reply.get("error", {}).get("message") == "upstream closed":
                raise ConnectionError("upstream closed")
            self.answered = True
            if "id" not in reply:
                self._close_alert(reply)
            if reply.get("id") != request_id:
                continue
            if error := reply.get("error"):
                raise PageError(
                    f"The operation in Chrome failed ({method}: {error.get('message')})."
                    " Run the command again. For keep, the tab must still be open in Chrome."
                )
            return reply.get("result", {})

    def _close_alert(self, event: dict) -> None:
        # alert が開いている間はページの実行が止まり、読めない。confirm などは利用者の判断なので触らない。
        if (
            self.alert_session
            and event.get("method") == "Page.javascriptDialogOpening"
            and event.get("sessionId") == self.alert_session
            and event.get("params", {}).get("type") == "alert"
        ):
            self._send("Page.handleJavaScriptDialog", {"accept": False}, self.alert_session)


def _why_no_chrome(exc: Exception, answered: bool = False, extension: bool = False) -> str:
    """中継が閉じた理由と返事の時間切れを、利用者が次にすることの分かる文にする。"""
    if answered:
        return (
            "Lost the connection to Google Chrome, or Chrome stopped answering."
            " Check that Google Chrome is open and run the command again."
        )
    received = exc.rcvd if isinstance(exc, websockets.ConnectionClosed) else None
    reason = received.reason if received else (str(exc) if isinstance(exc, ConnectionError) else "")
    if extension:  # KiteTab 1.0の拡張機能で接続している。リモートデバッグは使わない
        return (
            f"Cannot connect to Google Chrome ({reason or exc}). Check that Google Chrome is open with the KiteTab"
            " extension and run the command again."
        )
    setting = "chrome://inspect/#remote-debugging"
    if reason.startswith("ENOENT DevToolsActivePort"):
        return f"Remote debugging is off. Open Google Chrome, turn it on at {setting}, then click Allow when asked."
    if "ECONNREFUSED" in reason:
        return f"Google Chrome is not running. Open it and confirm that remote debugging is enabled at {setting}."
    if reason.startswith(("EPERM ", "EACCES ")):
        return (
            f"Cannot read Chrome's data ({reason.split()[0]}). On macOS, allow the app that runs kiterecall"
            " in System Settings > Privacy & Security."
        )
    if isinstance(exc, TimeoutError):
        return (
            'Google Chrome did not answer. If Chrome is showing the "Allow remote debugging?" prompt, click Allow;'
            " if Chrome is not responding, restart it; then run the command again."
        )
    if reason == "upstream closed" or reason.endswith(": 403"):
        return (
            'Google Chrome did not allow the connection. Check Chrome for the "Allow remote debugging?" prompt'
            f" and click Allow, and confirm that remote debugging is enabled at {setting}."
        )
    detail = reason.removeprefix("upstream error: ") or str(exc)
    return f"Cannot connect to Google Chrome ({detail}). Check that Google Chrome is open and run the command again."


@contextmanager
def _browser():
    state = relay.read_state()
    if state is None:
        raise PageError("Cannot find the KiteTab relay. Run the command again; KiteRecall starts the relay if needed.")
    cdp = None
    try:
        # "ab-" は kitetab の ab と mcp --scope が使う区画で、切断してもタブが残る。
        with relay.open_socket(state, f"ab-{scope()}") as connection:
            cdp = _Cdp(connection)
            yield cdp
    except (OSError, TimeoutError, ValueError, websockets.WebSocketException) as exc:
        answered = bool(cdp and cdp.answered)
        raise PageError(_why_no_chrome(exc, answered, extension=state.get("mode") == "extension")) from exc


def _attach(cdp: _Cdp, target: str) -> str:
    return cdp("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]


_UNREADABLE = (
    "Cannot read the page. It may still be loading: wait for it to finish or reload the tab in Chrome, then run the"
    " command again. If this keeps happening, KiteRecall cannot save this page."
)


def _read(cdp: _Cdp, session: str, timeout: float = 30) -> tuple[dict, str]:
    try:
        reply = cdp("Runtime.evaluate", {"expression": _READ, "returnByValue": True}, session, timeout)
    except TimeoutError as exc:
        raise PageError(
            f"Cannot read the page: it did not answer within {int(timeout)} s (its script may be stuck, or a dialog may"
            " be open). Close any dialog and run the command again. If the page is stuck, close its tab, open the page"
            " again with KiteRecall, then run the command again."
        ) from exc
    except PageError as exc:
        raise PageError(_UNREADABLE) from exc
    value = reply.get("result", {}).get("value")
    if "exceptionDetails" in reply or not (isinstance(value, list) and len(value) == 4 and isinstance(value[0], str)):
        raise PageError(_UNREADABLE)
    url, title, text, ready = value
    # 値はページ側のスクリプトしだい。電話帳に書ける文字列にそろえる（切れた絵文字は ? になる）。
    title, text = (
        v[:limit].encode("utf-8", "replace").decode() if isinstance(v, str) else ""
        for v, limit in ((title, 500), (text, 20000))
    )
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
            cdp.alert_session = session
            try:
                reply = cdp("Page.navigate", {"url": url}, session, timeout=NAVIGATE_SECONDS)
            except TimeoutError as exc:
                raise PageError(
                    f"Cannot open the page: {url}: the site did not answer within {NAVIGATE_SECONDS} s"
                ) from exc
            failure = reply.get("errorText")
            deadline = time.monotonic() + LOAD_SECONDS
            page = None
            while True:
                try:
                    page, ready = _read(cdp, session, max(0.1, deadline - time.monotonic()))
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
                if ready is None:
                    reason = f"did not become readable within {LOAD_SECONDS} s (script stuck or dialog open)"
                elif page["url"].startswith("chrome-error:"):
                    reason = "the page ended on a browser error page"
                else:
                    reason = "the page stayed blank"
                raise PageError(f"Cannot open the page: {url}: {reason}")
            cdp("Target.detachFromTarget", {"sessionId": session})
        except BaseException:
            # 後始末の失敗で、元の理由を隠さない。
            with suppress(PageError, OSError, TimeoutError, websockets.WebSocketException):
                cdp("Target.closeTarget", {"targetId": target}, timeout=2)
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
                # 断られた後始末で、読めた結果や元の理由を隠さない。切断と無応答は _browser へ届ける。
                with suppress(PageError):
                    cdp("Target.detachFromTarget", {"sessionId": session})
            if canonical(page["url"]) == wanted:
                return page
    raise PageError(
        f"No tab shows this URL (scope {scope()}): {wanted}. Use the tab's current URL, or open the page again"
        " with KiteRecall."
    )
