"""联网查找 skill 来源：skills.sh 给候选，GitHub 上的文件内容定结论。由 source.py lookup 调用。

名字不唯一，安装量最高的也可能是别人转载的，所以名字只用来找候选。只把 skill 名发给 skills.sh，
本地文件内容不外传（在本地算 git blob 指纹，与 GitHub 的文件清单比对）。
"""
import base64
import difflib
import functools
import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request

from common import ApiError, normalize_repo
from star import gh

SEARCH_URL = "https://skills.sh/api/search"
MAX_LISTED = 5     # 取安装量最高的几个同名候选
MAX_MENTIONED = 3  # 取正文里提到的前几个仓库
MAX_HISTORY = 20   # 每个候选最多回看几次提交
SIMILAR = 0.6      # 达到这个相似度才算“可能是同一个”
DOMINANT = 10      # 安装量相差这么多倍，才据此区分原作与转载


def search(name):
    """返回 {owner/repo: 安装量}，只留同名且托管在 GitHub 的。"""
    url = f"{SEARCH_URL}?{urllib.parse.urlencode({'q': name, 'limit': 50})}"
    request = urllib.request.Request(url, headers={"User-Agent": "goodstarer", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            items = json.load(response)["skills"]
        found = {}
        for item in items:
            repo = normalize_repo(item.get("source"))
            if repo and item.get("skillId") == name:
                found[repo] = max(found.get(repo, 0), int(item.get("installs") or 0))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ApiError("registry_unavailable", f"skills.sh 查询失败: {exc}")
    return dict(sorted(found.items(), key=lambda kv: -kv[1])[:MAX_LISTED])


@functools.lru_cache(maxsize=None)
def get(path):
    status, body = gh(path, timeout=30)
    if status in (404, 409, 451):  # 不存在、空仓库、已下架
        return None
    if status != 200:
        raise ApiError("github_error", f"读取 GitHub 失败（HTTP {status}），可能触发限流")
    return json.loads(body)


def blob_sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def inspect(repo, name, data):
    """比对一个候选仓库。match: exact 当前版本一致 / history 历史版本一致 / similar / different。"""
    info = get(f"repos/{repo}")
    if not info:
        return None
    if info.get("fork") and info.get("parent"):
        info = get(f"repos/{info['parent']['full_name']}") or info  # star 给上游
    repo = info["full_name"]
    tree = get(f"repos/{repo}/git/trees/{urllib.parse.quote(info['default_branch'], safe='')}?recursive=1") or {}
    files = {i["path"]: i["sha"] for i in tree.get("tree", [])
             if i["type"] == "blob" and (i["path"] == "SKILL.md" or i["path"].endswith(f"/{name}/SKILL.md")
                                         or i["path"] == f"{name}/SKILL.md")}
    result = {"repo": repo, "match": "different", "similarity": 0.0, "file": None}
    local_sha, local = blob_sha(data), data.decode("utf-8", "replace").splitlines()
    for path, sha in files.items():
        if sha == local_sha:
            return {**result, "match": "exact", "similarity": 1.0, "file": path}
        blob = get(f"repos/{repo}/git/blobs/{sha}")
        remote = base64.b64decode(blob["content"]).decode("utf-8", "replace").splitlines() if blob else []
        ratio = round(difflib.SequenceMatcher(None, remote, local, autojunk=False).ratio(), 2)
        if ratio > result["similarity"]:
            result.update(similarity=ratio, file=path, match="similar" if ratio >= SIMILAR else "different")
    if result["match"] == "similar":
        path = urllib.parse.quote(result["file"])
        for commit in get(f"repos/{repo}/commits?path={path}&per_page={MAX_HISTORY}") or []:
            old = get(f"repos/{repo}/contents/{path}?ref={commit['sha']}")
            if old and old.get("sha") == local_sha:
                return {**result, "match": "history", "similarity": 1.0}
    return result


def choose(matches):
    """从内容一致的候选里挑原作；分不清就返回 None，交给用户。"""
    same = [m for m in matches if m["match"] in ("exact", "history")]
    mentioned = [m for m in same if m["mentioned"]]
    if len(mentioned) == 1:
        return mentioned[0]
    if not same:
        return None
    best = max(same, key=lambda m: m["installs"])
    for other in matches:
        if other is best or other["match"] == "different":
            continue
        if other in same and best["installs"] < DOMINANT * max(other["installs"], 1):
            return None  # 多处内容相同且安装量接近
        if other["installs"] >= DOMINANT * max(best["installs"], 1):
            return None  # 有个大得多的相似仓库，best 可能只是转载了旧版
    return best


def lookup(name, data, mentioned):
    warning = None
    try:
        listed = search(name)
    except ApiError as exc:
        if not mentioned:
            raise
        listed, warning = {}, exc.message
    matches = {}
    for repo in dict.fromkeys([*mentioned[:MAX_MENTIONED], *listed]):
        found = inspect(repo, name, data)
        if not found:
            continue
        key = found["repo"].lower()
        item = matches.setdefault(key, {**found, "installs": 0, "mentioned": False})
        item["installs"] = max(item["installs"], listed.get(repo, 0))
        item["mentioned"] |= repo in mentioned
    ranked = sorted(matches.values(), key=lambda m: (-m["similarity"], -m["installs"]))
    return choose(ranked), ranked, warning
