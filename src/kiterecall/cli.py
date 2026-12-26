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
    mcp_stdio,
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
    project_root,
    remove_legacy_native_host,
    uninstall_native_host,
)
from .paths import data_dir

ERRORS = (
    history_bridge.HistoryError,
    typesafe.TypeSafeError,
    phonebook.PhonebookError,
    phonebook.ProjectHomeError,
    tab.PageError,
    BrowserSetupError,
    harnesses.HarnessError,
    OSError,
    ValueError,  # 文字の変換やURLの解釈の失敗
)


def _print(payload: dict | list) -> None:
    # 引数のUTF-8でないバイトは単独のサロゲートになる。置き換えないと、エラーの表示自体が失敗する。
    print(json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8", "replace").decode("utf-8"))


USAGE = {
    "mcp": "usage: kiterecall mcp [--help] [--version]\n\n"
    "MCP server (chrome-devtools-mcp) on stdio for the tabs KiteRecall opened. It takes no arguments.\n"
    "The dedicated Chrome starts at the first tool call.",
    "ab": "usage: kiterecall ab <agent-browser command> [args...]\n\n"
    "Runs an agent-browser command against the KiteRecall tabs, starting the dedicated Chrome if needed.\n"
    "Example: kiterecall ab snapshot\n"
    "agent-browser's own help for a command: kitetab ab <command> --help",
}


def _local_answer(command: str, args: list[str]) -> str | None:
    """何も起動せずに答える ``--help`` と ``--version``。"""
    if "--help" in args or "-h" in args:
        return USAGE[command]
    if args[:1] and args[0] in ("--version", "-v", "-V"):
        return f"kiterecall {__version__}"
    return None


def _operate(command: str, args: list[str]) -> int:
    """``kitetab mcp|ab`` を専用Chromeのスコープで動かす。"""
    settings.require_installed()
    profile = browser.profile_directory()
    scope = tab.scope()
    if command == "ab":
        browser.prepare()
        # Windowsの .cmd はURLの & などを壊すので、引数はまとめて渡す。
        args = ["--b64", base64.urlsafe_b64encode(json.dumps(args).encode()).decode().rstrip("=")]
    else:
        # ハーネスの起動時にはChromeを開かない。道具を使う時にそろえる。
        relay.ensure(profile)
    line = platforms.current().command_line([relay.kitetab(), command, "--scope", scope, *args])
    env = {**os.environ, "KITETAB_STATE_FILE": str(relay.state_file())}
    if command == "mcp":
        return mcp_stdio.serve(line, env, browser.ready, browser.prepare)
    return subprocess.run(line, env=env).returncode


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kiterecall")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    open_command = commands.add_parser("open", help="open the entry page for a goal in a background tab")
    open_command.add_argument("goal")
    keep_command = commands.add_parser("keep", help="save the page you ended on if it is useful")
    keep_command.add_argument("goal")
    keep_command.add_argument("url")
    commands.add_parser("mcp", help="MCP server (chrome-devtools-mcp) for the opened tabs")
    commands.add_parser("ab", help="operate the opened tabs with agent-browser")
    install_command = commands.add_parser("install", help="set up the dedicated Chrome on this machine")
    install_command.add_argument(
        "--typesafe-env", type=Path, help="env file with TYPESAFE_API_KEY or TYPESAFE_ANSWER_COMMAND"
    )
    commands.add_parser("uninstall", help="remove the relay and registrations (keeps the profile and phonebooks)")
    harness_command = commands.add_parser("harness", help="add the kiterecall skill to AI harnesses")
    harness_actions = harness_command.add_subparsers(dest="action", required=True)
    harness_install = harness_actions.add_parser("install", help="install the skill (default: every detected harness)")
    harness_install.add_argument("names", nargs="*", metavar="harness", help=" / ".join(harnesses.ALL))
    harness_actions.add_parser("status", help="show the skill state of each harness")
    commands.add_parser("status", help="show the dedicated Chrome and relay state")
    commands.add_parser("list", help="show this project phonebook")
    forget_command = commands.add_parser("forget", help="remove a URL from the phonebook")
    forget_command.add_argument("url")
    return parser


def _install(typesafe_env: Path | None) -> None:
    # 足りないものは、データを動かす前にすべて確かめる。
    env_file = typesafe_env or settings.known_env_path()
    settings.check_env_file(env_file)
    extension_id()
    platforms.current().host_executable(project_root())
    system = platforms.current()
    env_file = env_file.resolve()
    moved = migrate.move_data_dir()
    if moved and env_file.is_relative_to(system.legacy_data_dir().resolve()):
        env_file = system.data_dir() / env_file.relative_to(system.legacy_data_dir().resolve())
    saved = settings.save_env_path(env_file)
    host = install_native_host()
    # 以前のデータがそのまま残る時は、以前の登録も残す（古いCLIがまだ使っている）。
    if not system.legacy_data_dir().exists():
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


def _run(args: argparse.Namespace) -> None:
    if args.command == "install":
        _install(args.typesafe_env)
    elif args.command == "uninstall":
        relay_stopped = relay.stop()
        uninstall_native_host()
        platforms.current().remove_ipc_dir(data_dir())
        settings.settings_path().unlink(missing_ok=True)
        _print({
            "status": "uninstalled",
            "relay_stopped": relay_stopped,
            "removed_skills": harnesses.uninstall(),
            "kept": [str(browser.profile_directory()), "the kiterecall/ phonebook of each project"],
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
    argv = sys.argv[1:]
    try:
        platforms.current().prepare_process()
        # mcp と ab の引数は、そのまま kitetab へ渡す。
        if argv[:1] in (["mcp"], ["ab"]):
            answer = _local_answer(argv[0], argv[1:])
            if answer is not None:
                print(answer)
                sys.exit(0)
            if argv[0] == "mcp" and argv[1:]:
                _print({"status": "error", "code": "UsageError", "message": "kiterecall mcp takes no arguments"})
                sys.exit(1)
            sys.exit(_operate(argv[0], argv[1:]))
        if argv[:1] == ["run"]:
            _print({
                "status": "error",
                "code": "RemovedCommand",
                "message": "run was removed: use open, operate the page, then keep",
            })
            sys.exit(1)
        _run(_parser().parse_args(argv))
    except ERRORS as exc:
        _print({"status": "error", "code": type(exc).__name__, "message": str(exc)})
        sys.exit(1)


if __name__ == "__main__":
    main()
