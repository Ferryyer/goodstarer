#!/usr/bin/env python3
"""GitHub star 接口：check / add / remove。契约见 references/star-api.md。"""
import argparse
import json
import subprocess

from common import ApiError, normalize_repo, run_cli


def gh(path, method="GET", timeout=15):
    """返回 (HTTP 状态码, 响应体)。"""
    cmd = ["gh", "api", "--hostname", "github.com", "--include", "--method", method, path]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise ApiError("gh_missing", "没有找到 gh 命令")
    except subprocess.TimeoutExpired:
        raise ApiError("network", "访问 GitHub 超时")
    if not done.stdout.startswith("HTTP/"):
        text = done.stderr.strip()
        if "gh auth login" in text or "GH_TOKEN" in text:
            raise ApiError("not_authenticated", "gh 未登录，请先运行 gh auth login")
        raise ApiError("network", text[:300] or "gh 没有返回响应")
    head, _, body = done.stdout.replace("\r\n", "\n").partition("\n\n")
    return int(head.split()[1]), body


def fail(status, action):
    if status == 401:
        raise ApiError("not_authenticated", "GitHub 登录已失效，请重新运行 gh auth login")
    if status in (403, 404):
        raise ApiError("forbidden", f"{action}被拒绝（HTTP {status}），可能是 token 缺少 public_repo 权限或触发限流")
    raise ApiError("github_error", f"{action}失败（HTTP {status}）")


def check(repo, timeout=15):
    status, body = gh(f"repos/{repo}", timeout=timeout)
    if status == 404:
        raise ApiError("repo_not_found", f"仓库 {repo} 不存在或无权访问")
    if status != 200:
        fail(status, "读取仓库")
    repo = json.loads(body)["full_name"]  # 仓库改名后以当前名字为准
    status, body = gh("user", timeout=timeout)
    if status != 200:
        fail(status, "读取当前账号")
    viewer = json.loads(body)["login"]
    status, _ = gh(f"user/starred/{repo}", timeout=timeout)
    if status not in (204, 404):
        fail(status, "查询 star 状态")
    return {
        "repo": repo,
        "url": f"https://github.com/{repo}",
        "viewer": viewer,
        "own": repo.split("/")[0].lower() == viewer.lower(),
        "starred": status == 204,
    }


def change(repo, want):
    before = check(repo)
    if before["starred"] == want:
        return {**before, "changed": False}
    path = f"user/starred/{before['repo']}"
    status, _ = gh(path, "PUT" if want else "DELETE")
    if status != 204:
        fail(status, "加 star " if want else "取消 star ")
    status, _ = gh(path)
    if (status == 204) != want:
        raise ApiError("not_verified", "请求已发出，但回读状态不符，请到仓库页面核对")
    return {**before, "starred": want, "changed": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("check", "add", "remove"):
        cmd = sub.add_parser(name)
        cmd.add_argument("repo", help="owner/repo 或 GitHub URL")
        if name != "check":
            cmd.add_argument("--confirmed", action="store_true", help="用户已明确同意这次操作")
    args = parser.parse_args()

    def handler():
        repo = normalize_repo(args.repo)
        if not repo:
            raise ApiError("invalid_repo", f"不是有效的 GitHub 仓库: {args.repo}")
        if args.action == "check":
            return check(repo)
        if not args.confirmed:
            raise ApiError("not_confirmed", "会改动用户的 GitHub 账号，需先取得用户同意，再加 --confirmed")
        return change(repo, args.action == "add")

    run_cli(handler)


if __name__ == "__main__":
    main()
