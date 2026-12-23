"""Watchtower 命令行入口：python -m monitor <check|validate>。"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__
from .config import ConfigError, load_targets
from .engine import run
from .notify import configured, send_update
from .state import load_state, save_state

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TARGETS = ROOT / "targets.json"
DEFAULT_STATE = ROOT / "state" / "state.json"


def _path_from_env(env_name: str, default: Path) -> Path:
    value = os.environ.get(env_name)
    return Path(value) if value else default


def cmd_validate(args) -> int:
    path = _path_from_env("WATCHTOWER_TARGETS", DEFAULT_TARGETS)
    try:
        targets = load_targets(path)
    except ConfigError as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        return 1
    enabled = [t for t in targets if t.get("enabled", True)]
    print(f"配置有效: {path}")
    print(f"目标总数 {len(targets)}，启用 {len(enabled)}")
    for target in targets:
        flag = "" if target.get("enabled", True) else "（已停用）"
        print(f"  - {target['id']} {target['name']}{flag}")
        print(f"    {target['url']}")
        if target.get("selector"):
            print(f"    选择器: {target['selector']}")
    return 0


def cmd_check(args) -> int:
    env = dict(os.environ)
    targets_path = _path_from_env("WATCHTOWER_TARGETS", DEFAULT_TARGETS)
    state_path = _path_from_env("WATCHTOWER_STATE", DEFAULT_STATE)
    try:
        targets = load_targets(targets_path)
    except ConfigError as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        return 1
    try:
        state = load_state(state_path)
    except ValueError as exc:
        print(f"状态文件错误: {exc}", file=sys.stderr)
        return 1

    enabled = [t for t in targets if t.get("enabled", True)]
    print(f"Watchtower {__version__} · 目标 {len(enabled)} 个")
    result = run(targets, state, log=print)

    if args.dry_run:
        for update in result.updates:
            print(f"[干跑] 有更新（未发送通知、未写状态）: {update['title']}")
        if not result.updates:
            print("[干跑] 没有更新")
        if result.errors:
            print(f"有 {len(result.errors)} 个目标检查失败。", file=sys.stderr)
            return 1
        return 0

    if result.updates:
        if not configured(env):
            print(
                "[错误] 未配置 DINGTALK_WEBHOOK，无法发送通知；状态未回写，下一轮会重试。",
                file=sys.stderr,
            )
            return 1
        failed = 0
        for update in result.updates:
            try:
                send_update(update, env)
                print(f"[通知] 钉钉发送成功: {update['title']}")
            except Exception as exc:
                failed += 1
                print(f"[通知失败] {update['title']}: {exc}", file=sys.stderr)
        if failed:
            print("有通知发送失败，状态不回写（下一轮重试）。", file=sys.stderr)
            return 1

    if result.dirty:
        save_state(state_path, state)
        print(f"状态已写入: {state_path}")
    else:
        print("状态无变化。")

    if result.errors:
        print(f"有 {len(result.errors)} 个目标检查失败：", file=sys.stderr)
        for message in result.errors:
            print(f"  - {message}", file=sys.stderr)
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="monitor",
        description="Watchtower：监控网页内容变化，通过钉钉机器人通知。",
    )
    parser.add_argument("--version", action="version", version=f"Watchtower {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    validate_parser = sub.add_parser("validate", help="校验 targets.json 配置")
    validate_parser.set_defaults(func=cmd_validate)
    check_parser = sub.add_parser("check", help="检查目标，有变化时发送钉钉通知")
    check_parser.add_argument(
        "--dry-run", action="store_true", help="只检查并打印结果，不通知、不写状态"
    )
    check_parser.set_defaults(func=cmd_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
