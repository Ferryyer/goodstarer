#!/usr/bin/env python3
"""反馈记录接口：record / list / forget / off / on。契约见 references/feedback-and-hooks.md。"""
import argparse
import time

from common import ApiError, edit_json, home, normalize_repo, read_json, run_cli

OUTCOMES = ("liked", "neutral", "never")  # 用户的回答
AUTO_OUTCOMES = ("already_starred", "own")  # hook 自动得出，无需提问


def state_path():
    return home() / "feedback.json"


def load():
    data = read_json(state_path(), {})
    return {"enabled": data.get("enabled", True), "repos": data.get("repos", {})}


def record(repo, outcome):
    with edit_json(state_path()) as data:
        data.setdefault("repos", {})[repo.lower()] = {"repo": repo, "outcome": outcome, "at": int(time.time())}
    return {"repo": repo, "outcome": outcome}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    cmd = sub.add_parser("record", help="记下用户的回答，之后不再问这个仓库")
    cmd.add_argument("repo")
    cmd.add_argument("outcome", choices=OUTCOMES)
    sub.add_parser("forget", help="清除记录，下次用到时重新提问").add_argument("repo")
    for name in ("list", "off", "on"):
        sub.add_parser(name)
    args = parser.parse_args()

    def handler():
        if args.action in ("record", "forget"):
            repo = normalize_repo(args.repo)
            if not repo:
                raise ApiError("invalid_repo", f"不是有效的 GitHub 仓库: {args.repo}")
            if args.action == "record":
                return record(repo, args.outcome)
            with edit_json(state_path()) as data:
                return {"repo": repo, "forgotten": data.setdefault("repos", {}).pop(repo.lower(), None) is not None}
        if args.action in ("on", "off"):
            with edit_json(state_path()) as data:
                data["enabled"] = args.action == "on"
        return load()

    run_cli(handler)


if __name__ == "__main__":
    main()
