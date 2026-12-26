import argparse
import base64
import json
import os
import subprocess
import sys
from pathlib import Path

from . import (
    __version__,
    browser,
    harnesses,
    history_bridge,
    migrate,
    phonebook,
    platforms,
    relay,
    runner,
    settings,
    tab,
    typesafe,
)
from .install import (
    BrowserSetupError,
    extension_directory,
    extension_id,
    install_native_host,
    remove_legacy_native_host,
    uninstall_native_host,
)

ERRORS = (
    history_bridge.HistoryError,
    typesafe.TypeSafeError,
    phonebook.PhonebookError,
    phonebook.ProjectHomeError,
    tab.PageError,
    BrowserSetupError,
    harnesses.HarnessError,
    FileNotFoundError,
)


def _print(payload: dict | list) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _operate(command: str, args: list[str]) -> int:
    """``kitetab mcp|ab`` を専用Chromeのスコープで動かす。Chromeは起動しない。"""
    settings.require_installed()
    relay.ensure(browser.profile_directory())
    if command == "ab":
        # Windowsの .cmd はURLの & などを壊すので、引数はまとめて渡す。
        args = ["--b64", base64.urlsafe_b64encode(json.dumps(args).encode()).decode().rstrip("=")]
    return subprocess.run(
        platforms.current().command_line([relay.kitetab(), command, "--scope", tab.scope(), *args]),
        env={**os.environ, "KITETAB_STATE_FILE": str(relay.state_file())},
    ).returncode


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kiterecall")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    open_command = commands.add_parser("open", help="目的に合う入口ページを背面のタブで開く")
    open_command.add_argument("goal")
    keep_command = commands.add_parser("keep", help="操作後のページが役立てば電話帳に記録する")
    keep_command.add_argument("goal")
    keep_command.add_argument("url")
    commands.add_parser("mcp", help="開いたタブを操作するMCPサーバー（chrome-devtools-mcp）")
    commands.add_parser("ab", help="開いたタブを agent-browser で操作する")
    install_command = commands.add_parser("install", help="この端末の専用Chrome連携を設定する")
    install_command.add_argument("--typesafe-env", type=Path, required=True)
    commands.add_parser("uninstall", help="中継と登録を消す（専用プロファイルと電話帳は残る）")
    harness_command = commands.add_parser("harness", help="ハーネスへkiterecallの呼び方を入れる")
    harness_actions = harness_command.add_subparsers(dest="action", required=True)
    harness_install = harness_actions.add_parser("install", help="スキルを入れる（省略時は検出できた全ハーネス）")
    harness_install.add_argument("names", nargs="*", metavar="harness", help=" / ".join(harnesses.ALL))
    harness_actions.add_parser("status", help="各ハーネスのスキルの状態を見る")
    commands.add_parser("status", help="専用Chromeと中継の状態を見る")
    commands.add_parser("list", help="電話帳を見る")
    forget_command = commands.add_parser("forget", help="URLを電話帳から削除する")
    forget_command.add_argument("url")
    return parser


def _run(args: argparse.Namespace) -> None:
    if args.command == "install":
        # 指定の誤りは、データを動かす前に止める。
        settings.check_env_file(args.typesafe_env)
        moved = migrate.move_data_dir()
        saved = settings.save_env_path(args.typesafe_env)
        host = install_native_host()
        # 以前のデータがそのまま残る時は、以前の登録も残す（古いCLIがまだ使っている）。
        if not platforms.current().legacy_data_dir().exists():
            remove_legacy_native_host()
        dedicated_browser = browser.prepare()
        _print({
            "status": "installed",
            "moved_from_jev_bookmarks": moved,
            "host_manifest": str(host),
            "settings": str(saved),
            "extension_directory": str(extension_directory()),
            "extension_id": extension_id(),
            "browser": dedicated_browser,
        })
    elif args.command == "uninstall":
        relay_stopped = relay.stop()
        uninstall_native_host()
        settings.settings_path().unlink(missing_ok=True)
        _print({
            "status": "uninstalled",
            "relay_stopped": relay_stopped,
            "removed_skills": harnesses.uninstall(),
            "kept": [str(browser.profile_directory()), "各プロジェクトの kiterecall/ 電話帳"],
        })
    elif args.command == "harness" and args.action == "install":
        _print({"status": "installed", "harnesses": harnesses.install(args.names)})
    elif args.command == "harness":
        _print(harnesses.status())
    elif args.command == "status":
        _print({"browser": browser.status(), "harnesses": harnesses.status()})
    elif args.command == "list":
        _print(phonebook.read())
    elif args.command == "forget":
        _print({"removed": phonebook.forget(args.url)})
    elif args.command in ("open", "keep"):
        settings.load_environment()
        tab.scope()
        phonebook.project_home()
        browser.prepare()
        _print(runner.open_entry(args.goal) if args.command == "open" else runner.keep(args.goal, args.url))


def main() -> None:
    platforms.current().prepare_process()
    argv = sys.argv[1:]
    try:
        # mcp と ab の引数は、そのまま kitetab へ渡す。
        if argv[:1] == ["mcp"] and not set(argv[1:]) <= {"--help", "-h", "--version", "-v"}:
            _print({"status": "error", "code": "UsageError", "message": "mcp は引数を取りません"})
            sys.exit(1)
        if argv[:1] in (["mcp"], ["ab"]):
            sys.exit(_operate(argv[0], argv[1:]))
        if argv[:1] == ["run"]:
            _print({
                "status": "error",
                "code": "RemovedCommand",
                "message": "run はなくなりました。open で開き、ページを操作してから keep で記録してください",
            })
            sys.exit(1)
        _run(_parser().parse_args(argv))
    except ERRORS as exc:
        _print({"status": "error", "code": type(exc).__name__, "message": str(exc)})
        sys.exit(1)


if __name__ == "__main__":
    main()
