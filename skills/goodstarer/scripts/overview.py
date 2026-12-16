#!/usr/bin/env python3
"""汇总接口：本机 skill、来源仓库、star 状态和用户回答。只读。契约见 references/overview.md。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import feedback
import source
import star
from common import ApiError, read_json, run_cli


def installed(cwd):
    """Claude Code 能用到的 skill 名：项目、用户目录和已安装插件；不含账号同步和内置的。"""
    cwd = Path(cwd).resolve()
    configs = source.config_dirs()
    names = set()
    for root in [p / ".claude" / "skills" for p in (cwd, *cwd.parents)] + [c / "skills" for c in configs]:
        if root.is_dir():
            names.update(p.name for p in root.iterdir() if (p / "SKILL.md").is_file())
    for config in configs:
        try:
            plugins = read_json(config / "plugins" / "installed_plugins.json", {}).get("plugins") or {}
        except ApiError:
            continue
        for key in plugins:
            plugin = key.split("@")[0]
            root = source.plugin_root(plugin)
            if root and (root / "skills").is_dir():
                names.update(f"{plugin}:{p.name}" for p in (root / "skills").iterdir() if (p / "SKILL.md").is_file())
    return sorted(n for n in names if n.rpartition(":")[2] != "goodstarer")


def resolve(skill, cwd):
    try:
        return source.resolve(skill, cwd)
    except (ApiError, OSError) as exc:
        return {"skill": skill, "status": "unresolved", "candidates": [], "error": str(exc)}


def star_state(repo):
    try:
        return star.check(repo)
    except ApiError as exc:
        return {"error": {"code": exc.code, "message": exc.message}}


def overview(cwd, offline):
    state = feedback.load()
    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(lambda s: resolve(s, cwd), installed(cwd)))
        repos = {}
        for item in found:
            if item["status"] == "resolved":
                entry = repos.setdefault(item["repo"].lower(), {"repo": item["repo"], "skills": []})
                entry["skills"].append({"name": item["skill"], "evidence": item["evidence"]["method"]})
        for key, saved in state["repos"].items():  # 答过但 skill 已卸载的也要能看到、能撤回
            repos.setdefault(key, {"repo": saved["repo"], "skills": []})
        keys = list(repos)
        live = dict(zip(keys, pool.map(lambda k: star_state(repos[k]["repo"]), keys))) if not offline else {}
    merged = {}  # 仓库改过名时，新旧名字合成一行
    for key, entry in repos.items():
        now = live.get(key, {})
        current = now.get("repo", entry["repo"])
        item = merged.setdefault(current.lower(), {"repo": current, "skills": [], "now": now, "answer": {}})
        item["skills"] += entry["skills"]
        item["answer"] = item["answer"] or state["repos"].get(key) or state["repos"].get(current.lower()) or {}
    viewer, rows = None, []
    for entry in merged.values():
        now, answer, current = entry["now"], entry["answer"], entry["repo"]
        viewer = viewer or now.get("viewer")
        row = {"repo": current, "url": f"https://github.com/{current}", "skills": entry["skills"],
               "starred": now.get("starred"), "own": now.get("own"), "outcome": answer.get("outcome"),
               "answered_at": answer.get("at")}
        # 会不会再问，与 hook 的判断保持一致；star 状态未知时不下结论
        if not state["enabled"] or answer or row["starred"] or row["own"] or not entry["skills"]:
            row["will_ask"] = False
        else:
            row["will_ask"] = None if row["starred"] is None else True
        if now.get("error"):
            row["error"] = now["error"]
        rows.append(row)
    rows.sort(key=lambda r: (not r["starred"], not r["will_ask"], r["repo"].lower()))
    unknown = [{"name": i["skill"], "status": i["status"], "candidates": i["candidates"]}
               for i in found if i["status"] in ("candidate", "unresolved")]
    return {
        "asking_enabled": state["enabled"],
        "viewer": viewer,
        "summary": {"skills": len(found), "repos": len(rows), "starred": sum(r["starred"] is True for r in rows),
                    "will_ask": sum(r["will_ask"] is True for r in rows), "no_source": len(unknown)},
        "repos": rows,
        "no_source": unknown,
        "ignored": [i["skill"] for i in found if i["status"] == "ignored"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cwd", default=".")
    parser.add_argument("--offline", action="store_true", help="不查 GitHub，starred 一律为 null")
    args = parser.parse_args()
    run_cli(lambda: overview(args.cwd, args.offline))


if __name__ == "__main__":
    main()
