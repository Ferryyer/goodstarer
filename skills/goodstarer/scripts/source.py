#!/usr/bin/env python3
"""skill 来源接口：resolve / lookup / set / ignore / unset / list。契约见 references/source-api.md。"""
import argparse
import fnmatch
import os
import re
import subprocess
from pathlib import Path

from common import URL_RE, ApiError, edit_json, home, normalize_repo, read_json, run_cli

KEYS = ("repository", "source", "homepage", "url")


def map_path():
    return home() / "sources.json"


def config_dirs():
    dirs = [os.environ.get("CLAUDE_CONFIG_DIR"), Path.home() / ".claude"]
    return [Path(d) for d in dirs if d]


def plugin_root(plugin):
    for config in config_dirs():
        try:
            data = read_json(config / "plugins" / "installed_plugins.json", {})
        except ApiError:
            continue
        for key, installs in (data.get("plugins") or {}).items():
            if key.split("@")[0] == plugin and isinstance(installs, list):
                for item in installs:
                    root = Path(item.get("installPath") or "/nonexistent")
                    if root.is_dir():
                        return root
    return None


def locate(skill, cwd):
    """返回 (skill 目录, 插件根目录)，找不到为 None。"""
    plugin, _, name = skill.rpartition(":")
    if not re.fullmatch(r"[\w.-]+", name) or name in (".", ".."):
        raise ApiError("invalid_skill", f"不是有效的 skill 名: {skill}")
    if plugin:
        root = plugin_root(plugin)
        if root:
            path = root / "skills" / name
            return (path if path.is_dir() else None), root
        return None, None
    cwd = Path(cwd).resolve()
    roots = [p / d / "skills" for p in (cwd, *cwd.parents) for d in (".claude", ".agents", ".codex")]
    roots += [c / "skills" for c in config_dirs()]
    roots += [Path.home() / d / "skills" for d in (".agents", ".codex")]
    for root in roots:
        if (root / name / "SKILL.md").is_file():
            return root / name, None
    return None, None


def from_frontmatter(text):
    """只取顶层或 metadata 下一层的来源字段，不依赖 PyYAML。"""
    match = re.match(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", text, re.S)
    if not match:
        return None
    found, parent = {}, ""
    for line in match.group(1).splitlines():
        item = re.match(r"^(\s*)([\w-]+):\s*(.*?)\s*$", line)
        if not item:
            continue
        indent, key, value = item.groups()
        if not indent:
            parent = key
        if key in KEYS and (not indent or parent == "metadata"):
            found.setdefault(key, normalize_repo(value.split(" #")[0]))
    return next(((k, found[k]) for k in KEYS if found.get(k)), None)


def from_plugin(root):
    try:
        data = read_json(root / ".claude-plugin" / "plugin.json", {})
    except ApiError:
        return None
    for key in ("repository", "homepage"):
        value = data.get(key)
        repo = normalize_repo(value.get("url") if isinstance(value, dict) else value if isinstance(value, str) else "")
        if repo:
            return key, repo
    return None


def from_lock(name, path):
    """skills CLI 的安装记录：全局 .skill-lock.json，项目 skills-lock.json。"""
    files = [Path.home() / ".agents" / ".skill-lock.json"]
    # 项目锁只管本项目里的 skill：<项目>/.claude/skills/<name>
    files.insert(0, path.parent.parent.parent / "skills-lock.json")
    for file in files:
        try:
            entry = (read_json(file, {}).get("skills") or {}).get(name)
        except (ApiError, AttributeError):
            continue
        if isinstance(entry, dict):
            repo = normalize_repo(entry.get("sourceUrl")) or (
                normalize_repo(entry.get("source")) if entry.get("sourceType", "github") == "github" else None)
            if repo:
                return str(file), repo
    return None


def git(path, *args):
    try:
        done = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def from_git(path):
    real = path.resolve()
    top = git(real, "rev-parse", "--show-toplevel")
    if not top:
        return None
    # 落在 .claude/.codex 等隐藏目录里，说明外层是业务项目或 dotfiles，它的 remote 不是 skill 作者
    if any(part.startswith(".") for part in real.relative_to(Path(top).resolve()).parts):
        return None
    for remote in ("upstream", "origin"):  # fork 优先认上游
        repo = normalize_repo(git(real, "remote", "get-url", remote))
        if repo:
            return remote, repo
    return None


def resolve(skill, cwd=".", path=None):
    plugin = None
    if path:
        path = Path(path)
        if not (path / "SKILL.md").is_file():
            raise ApiError("skill_not_found", f"{path} 下没有 SKILL.md")
    else:
        path, plugin = locate(skill, cwd)
    name = skill.rpartition(":")[2]
    base = {"skill": skill, "path": str(path) if path else None, "repo": None, "url": None,
            "evidence": None, "candidates": []}

    def hit(repo, method, detail):
        return {**base, "status": "resolved", "repo": repo, "url": f"https://github.com/{repo}",
                "evidence": {"method": method, "detail": detail}}

    mapping = read_json(map_path(), {})
    # 精确名优先，其次是更长（更具体）的通配
    for pattern in sorted(mapping, key=lambda p: (p != skill, -len(p))):
        if fnmatch.fnmatchcase(skill, pattern):
            if mapping[pattern] is None:
                return {**base, "status": "ignored", "evidence": {"method": "user_map", "detail": pattern}}
            return hit(mapping[pattern], "user_map", pattern)

    text = (path / "SKILL.md").read_text(encoding="utf-8", errors="replace") if path else ""
    for method, found in (
        ("frontmatter", lambda: from_frontmatter(text)),
        ("plugin_manifest", lambda: plugin and from_plugin(plugin)),
        ("skill_lock", lambda: path and from_lock(name, path)),
        ("git_remote", lambda: path and from_git(path)),
    ):
        result = found()
        if result:
            return hit(result[1], method, result[0])

    links = [normalize_repo(m.group(0)) for m in URL_RE.finditer(text)]
    base["candidates"] = list(dict.fromkeys(r for r in links if r))[:5]
    return {**base, "status": "candidate" if base["candidates"] else "unresolved"}


def lookup(skill, cwd=".", save=True):
    """本地认不出时联网查；内容一致才算 resolved，并登记下来供以后离线使用。"""
    found = resolve(skill, cwd)
    if found["status"] in ("resolved", "ignored"):
        return {**found, "matches": [], "saved": False}
    if not found["path"]:
        raise ApiError("skill_not_found", f"本机没有找到 {skill}，无法核对内容")
    import registry  # 只有联网查询才需要

    data = (Path(found["path"]) / "SKILL.md").read_bytes()
    best, matches, warning = registry.lookup(skill.rpartition(":")[2], data, found["candidates"])
    found["matches"] = matches
    if warning:
        found["warning"] = warning
    if not best:
        found["candidates"] = [m["repo"] for m in matches if m["match"] != "different"] or found["candidates"]
        return {**found, "status": "candidate" if found["candidates"] else "unresolved", "saved": False}
    if save:
        with edit_json(map_path()) as mapping:
            mapping[skill] = best["repo"]
    return {**found, "status": "resolved", "repo": best["repo"], "url": f"https://github.com/{best['repo']}",
            "evidence": {"method": "registry", "detail": f"{best['match']}:{best['file']}"},
            "candidates": [], "saved": save}


def lookup_many(skills, cwd, save):
    results = []
    for skill in skills:
        try:
            results.append({"ok": True, **lookup(skill, cwd, save)})
        except ApiError as exc:
            results.append({"ok": False, "skill": skill, "error": {"code": exc.code, "message": exc.message}})
    return {"results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    cmd = sub.add_parser("resolve", help="读取 skill 的来源仓库（只读，不联网）")
    cmd.add_argument("skill")
    cmd.add_argument("--path", help="直接指定 skill 目录")
    cmd.add_argument("--cwd", default=".")
    cmd = sub.add_parser("lookup", help="联网查找来源（会把 skill 名发给 skills.sh）")
    cmd.add_argument("skills", nargs="+", metavar="skill")
    cmd.add_argument("--cwd", default=".")
    cmd.add_argument("--no-save", action="store_true", help="只看结果，不登记")
    cmd = sub.add_parser("set", help="登记来源")
    cmd.add_argument("skill", help="skill 名，可用通配，如 'lark-*'")
    cmd.add_argument("repo")
    for name in ("ignore", "unset"):
        sub.add_parser(name).add_argument("skill")
    sub.add_parser("list")
    args = parser.parse_args()

    def handler():
        if args.action == "resolve":
            return resolve(args.skill, args.cwd, args.path)
        if args.action == "lookup":
            return lookup_many(args.skills, args.cwd, not args.no_save)
        if args.action == "list":
            return {"sources": read_json(map_path(), {})}
        repo = None
        if args.action == "set":
            repo = normalize_repo(args.repo)
            if not repo:
                raise ApiError("invalid_repo", f"不是有效的 GitHub 仓库: {args.repo}")
        with edit_json(map_path()) as data:
            if args.action == "unset":
                data.pop(args.skill, None)
            else:
                data[args.skill] = repo
            return {"sources": dict(data)}

    run_cli(handler)


if __name__ == "__main__":
    main()
