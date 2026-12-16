"""goodstarer 各脚本共用：JSON 输出约定、仓库名解析、带锁的本地存储。"""
import contextlib
import fcntl
import json
import os
import re
import sys
import tempfile
from pathlib import Path

SCHEMA_VERSION = 1
OWNER = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})"
NAME = r"[A-Za-z0-9._-]{1,100}"
REPO_RE = re.compile(rf"^({OWNER})/({NAME})$")
URL_RE = re.compile(
    rf"(?:https?://(?:[^/@\s]+@)?(?:www\.)?github\.com/|git@github\.com:|ssh://git@github\.com/)({OWNER})/({NAME})",
    re.I,
)
# github.com/<这些>/... 是站内页面，不是仓库
NOT_OWNERS = {"orgs", "topics", "sponsors", "settings", "features", "marketplace", "apps", "users", "search", "login"}


class ApiError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def normalize_repo(value):
    """把 owner/repo 或 GitHub URL 统一成 owner/repo；认不出返回 None。"""
    value = (value or "").strip().strip("\"'").removeprefix("git+").removeprefix("github:")
    match = REPO_RE.match(value) or URL_RE.match(value)
    if not match:
        return None
    owner, name = match.groups()
    name = name.rstrip(".").removesuffix(".git")
    if owner.lower() in NOT_OWNERS or name in ("", ".", ".."):
        return None
    return f"{owner}/{name}"


def home():
    return Path(os.environ.get("GOODSTARER_HOME") or Path.home() / ".config" / "goodstarer")


def read_json(path, default):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as exc:
        raise ApiError("bad_store", f"无法读取 {path}: {exc}")
    if not isinstance(data, type(default)):
        raise ApiError("bad_store", f"{path} 的顶层格式不对")
    return data


@contextlib.contextmanager
def edit_json(path):
    """加锁读改写；先写临时文件再替换，中断时不会留下半个文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(path.name + ".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = read_json(path, {})
        yield data
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False, indent=2)
            out.write("\n")
        os.replace(tmp, path)


def run_cli(handler):
    """统一出口：stdout 只有一个 JSON 对象；成功退出 0，失败退出 1（参数错误由 argparse 退出 2）。"""
    try:
        result, code = {"ok": True, **handler()}, 0
    except ApiError as exc:
        result, code = {"ok": False, "error": {"code": exc.code, "message": exc.message}}, 1
    print(json.dumps({"schema_version": SCHEMA_VERSION, **result}, ensure_ascii=False))
    sys.exit(code)
