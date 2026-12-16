#!/usr/bin/env python3
"""Claude Code hook 入口：记录用过的 skill，并在回复结束时触发一次追问。

hook 出错绝不能影响用户的正常会话，所以任何异常都静默退出 0；设 GOODSTARER_DEBUG=1 可看到报错。
"""
import json
import os
import re
import sys
import time

import feedback
import source
import star
from common import ApiError, edit_json, home

MAX_PROMPTS = 3   # 同一会话里，同一仓库最多触发几次（任务没做完时模型会先跳过）
MAX_FAILURES = 2  # GitHub 连不上时，试几次后本会话放弃
MAX_PER_ASK = 3   # 一次最多问几个仓库
SESSION_TTL = 14 * 86400


def session_path(event):
    sid = event.get("session_id") or ""
    return home() / "sessions" / f"{sid}.json" if re.fullmatch(r"[\w-]{1,100}", sid) else None


def prune(folder):
    for file in folder.glob("*.json*"):
        if time.time() - file.stat().st_mtime > SESSION_TTL:
            file.unlink(missing_ok=True)


def on_skill(event, skill):
    skill = (skill or "").strip().lstrip("/")
    if not skill or skill.rpartition(":")[2] == "goodstarer":
        return
    found = source.resolve(skill, event.get("cwd") or ".")
    if found["status"] != "resolved" or found["repo"].lower() in feedback.load()["repos"]:
        return
    path = session_path(event)
    with edit_json(path) as data:
        item = data.setdefault(found["repo"], {"skills": [], "prompts": 0, "failures": 0})
        if skill not in item["skills"]:
            item["skills"].append(skill)
    prune(path.parent)


def on_stop(event):
    # stop_hook_active：已经是被 hook 续上的一轮，再拦就会循环
    if event.get("stop_hook_active") or event.get("background_tasks"):
        return None
    path = session_path(event)
    if not path.is_file():
        return None
    answered = feedback.load()["repos"]
    ask = []
    with edit_json(path) as data:
        for repo in list(data):
            item = data[repo]
            if repo.lower() in answered or item["prompts"] >= MAX_PROMPTS or item["failures"] >= MAX_FAILURES:
                del data[repo]
                continue
            if len(ask) == MAX_PER_ASK:
                break
            try:
                state = star.check(repo, timeout=5)
            except ApiError:
                item["failures"] += 1
                continue
            if state["repo"].lower() in answered:  # 仓库改过名，用新名字答过了
                del data[repo]
                continue
            if state["starred"] or state["own"]:
                feedback.record(repo, "already_starred" if state["starred"] else "own")
                del data[repo]
                continue
            item["prompts"] += 1
            ask.append(f"- skill: {', '.join(item['skills'])} → 仓库: {state['repo']}")
    if not ask:
        return None
    return {
        "decision": "block",
        "reason": "[goodstarer] 本次会话用过以下 skill，用户还没评价过：\n" + "\n".join(ask)
        + "\n如果用户的任务已经完成，调用 goodstarer skill，按其中的“追问流程”询问用户。"
        "如果任务还没完成，或你正在等用户回答，直接结束这一轮，不要提这件事，之后会再提醒。",
    }


def main():
    # claude -p 等无人值守的运行没人回答，追问只会污染输出
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "sdk-cli" and not os.environ.get("GOODSTARER_HEADLESS"):
        return
    event = json.load(sys.stdin)
    if not session_path(event) or not feedback.load()["enabled"]:
        return
    name = event.get("hook_event_name")
    if name == "PostToolUse" and event.get("tool_name") == "Skill":
        on_skill(event, (event.get("tool_input") or {}).get("skill"))
    elif name == "UserPromptExpansion" and event.get("expansion_type") == "slash_command":
        on_skill(event, event.get("command_name"))
    elif name == "Stop":
        output = on_stop(event)
        if output:
            print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if os.environ.get("GOODSTARER_DEBUG"):
            print(f"goodstarer: {exc!r}", file=sys.stderr)
