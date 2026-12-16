import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/goodstarer/scripts"
# 假 gh：star 状态存在文件里，不碰真实账号
FAKE_GH = r'''#!/usr/bin/env python3
import os, sys, pathlib
db = pathlib.Path(os.environ["FAKE_DB"]); method = sys.argv[sys.argv.index("--method") + 1]; path = sys.argv[-1]
stars = set(db.read_text().split()) if db.exists() else set()
def out(code, body=""):
    print(f"HTTP/2.0 {code} X\r\nA: b\r\n\r\n{body}", end=""); sys.exit(code >= 400)
if os.environ.get("FAKE_DOWN"): sys.stderr.write("dial tcp: timeout"); sys.exit(1)
if path == "user": out(200, '{"login":"me"}')
if path.startswith("repos/"):
    repo = path[6:]
    if repo == "a/gone": out(404)
    out(200, '{"full_name":"%s"}' % {"a/old": "a/new"}.get(repo, repo))
repo = path[len("user/starred/"):]
if method == "GET": out(204 if repo in stars else 404)
if os.environ.get("FAKE_DENY"): out(403)
(stars.add if method == "PUT" else stars.discard)(repo)
db.write_text(" ".join(stars)); out(204)
'''


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "bin").mkdir()
        gh = self.root / "bin/gh"
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        self.env = {"PATH": f"{self.root}/bin:{os.environ['PATH']}", "HOME": str(self.root / "home"),
                    "GOODSTARER_HOME": str(self.root / "gs"), "FAKE_DB": str(self.root / "stars"),
                    "GOODSTARER_DEBUG": "1"}

    def run_script(self, script, *args, stdin="", **env):
        return subprocess.run([sys.executable, str(SCRIPTS / script), *args], input=stdin, text=True,
                              capture_output=True, env={**self.env, **env}, cwd=self.root)

    def api(self, script, *args, **env):
        done = self.run_script(script, *args, **env)
        data = json.loads(done.stdout)
        self.assertEqual(done.returncode, 0 if data["ok"] else 1)
        return data

    def skill(self, name, text="", base="home/.claude/skills"):
        path = self.root / base / name
        path.mkdir(parents=True)
        (path / "SKILL.md").write_text(text or f"---\nname: {name}\n---\n")
        return path

    def git(self, path, **remotes):
        subprocess.run(["git", "init", "-q", str(path)], check=True)
        for name, url in remotes.items():
            subprocess.run(["git", "-C", str(path), "remote", "add", name, url], check=True)


class StarTest(Base):
    def test_add_is_verified_and_idempotent(self):
        first = self.api("star.py", "add", "https://github.com/a/b.git", "--confirmed")
        self.assertTrue(first["starred"] and first["changed"])
        self.assertFalse(self.api("star.py", "add", "a/b", "--confirmed")["changed"])
        self.assertFalse(self.api("star.py", "remove", "a/b", "--confirmed")["starred"])

    def test_needs_confirmation(self):
        self.assertEqual(self.api("star.py", "add", "a/b")["error"]["code"], "not_confirmed")
        self.assertFalse((self.root / "stars").exists())

    def test_errors_and_rename(self):
        code = lambda *a, **e: self.api("star.py", *a, **e)["error"]["code"]
        self.assertEqual(code("check", "a/gone"), "repo_not_found")
        self.assertEqual(code("check", "https://gitlab.com/a/b"), "invalid_repo")
        self.assertEqual(code("check", "a/b", FAKE_DOWN="1"), "network")
        self.assertEqual(code("add", "a/b", "--confirmed", FAKE_DENY="1"), "forbidden")
        self.assertEqual(self.api("star.py", "check", "a/old")["repo"], "a/new")


class SourceTest(Base):
    def resolve(self, name, *args):
        data = self.api("source.py", "resolve", name, *args)
        return data["status"], data["repo"], (data["evidence"] or {}).get("method")

    def test_frontmatter(self):
        self.skill("x", "---\nname: x\nmetadata:\n  homepage: https://github.com/a/b  # c\n---\n")
        self.assertEqual(self.resolve("x"), ("resolved", "a/b", "frontmatter"))

    def test_unrelated_nested_key_is_not_a_source(self):
        self.skill("x", "---\nname: x\nhooks:\n  url: https://github.com/a/b\n---\n")
        self.assertNotEqual(self.resolve("x")[0], "resolved")

    def test_body_link_is_only_candidate(self):
        self.skill("x", "---\nname: x\n---\n见 <https://github.com/a/b>.")
        data = self.api("source.py", "resolve", "x")
        self.assertEqual((data["status"], data["repo"], data["candidates"]), ("candidate", None, ["a/b"]))

    def test_git_prefers_upstream(self):
        path = self.skill("x")
        self.git(path, origin="git@github.com:me/fork.git", upstream="https://github.com/a/b")
        self.assertEqual(self.resolve("x"), ("resolved", "a/b", "git_remote"))

    def test_project_remote_is_not_skill_source(self):
        self.skill("x", base="proj/.claude/skills")
        self.git(self.root / "proj", origin="https://github.com/me/proj")
        self.assertEqual(self.resolve("x", "--cwd", str(self.root / "proj"))[0], "unresolved")

    def test_lock(self):
        self.skill("x")
        lock = self.root / "home/.agents/.skill-lock.json"
        lock.parent.mkdir()
        lock.write_text(json.dumps({"skills": {"x": {"source": "a/b", "sourceType": "github"}}}))
        self.assertEqual(self.resolve("x"), ("resolved", "a/b", "skill_lock"))

    def test_plugin(self):
        root = self.root / "plug"
        self.skill("x", base="plug/skills")
        (root / ".claude-plugin").mkdir()
        (root / ".claude-plugin/plugin.json").write_text('{"repository": "https://github.com/a/b"}')
        record = self.root / "home/.claude/plugins/installed_plugins.json"
        record.parent.mkdir(parents=True)
        record.write_text(json.dumps({"plugins": {"p@m": [{"installPath": str(root)}]}}))
        self.assertEqual(self.resolve("p:x"), ("resolved", "a/b", "plugin_manifest"))

    def test_user_map(self):
        self.api("source.py", "set", "lark-*", "a/b")
        self.api("source.py", "ignore", "lark-doc")
        self.assertEqual(self.resolve("lark-im"), ("resolved", "a/b", "user_map"))
        self.assertEqual(self.resolve("lark-doc")[0], "ignored")
        self.assertEqual(self.api("source.py", "resolve", "../x")["error"]["code"], "invalid_skill")


class LookupTest(unittest.TestCase):
    """每个仓库用一串版本表示，最后一个是当前版本。"""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        self.addCleanup(sys.path.remove, str(SCRIPTS))
        import registry
        self.registry = registry

    def lookup(self, repos, listed, mentioned=(), forks=None, local=b"a\nb\nc\nd\n"):
        sha = self.registry.blob_sha

        def get(path):
            owner, name, *rest = path.split("?")[0].removeprefix("repos/").split("/")
            repo = f"{owner}/{name}"
            versions = repos.get(repo)
            if versions is None:
                return None
            if not rest:
                info = {"full_name": repo, "default_branch": "main"}
                return {**info, "fork": True, "parent": {"full_name": forks[repo]}} if repo in (forks or {}) else info
            if rest[0] == "git" and rest[1] == "trees":
                return {"tree": [{"path": "skills/x/SKILL.md", "sha": sha(versions[-1]), "type": "blob"}]}
            if rest[0] == "git":
                return {"content": base64.b64encode(versions[-1]).decode()}
            if rest[0] == "commits":
                return [{"sha": str(i)} for i in reversed(range(len(versions)))]
            return {"sha": sha(versions[int(path.split("ref=")[1])])}

        with mock.patch.object(self.registry, "get", get), \
                mock.patch.object(self.registry, "search", lambda name: listed):
            best, matches, _ = self.registry.lookup("x", local, list(mentioned))
        return best and best["repo"], {m["repo"]: m["match"] for m in matches}

    OK, OLD, NO = b"a\nb\nc\nd\n", b"a\nb\nc\nd\ne\n", b"z\n"

    def test_content_beats_popularity(self):
        self.assertEqual(self.lookup({"big/r": [self.NO], "real/r": [self.OK]}, {"big/r": 9999}, ["real/r"]),
                         ("real/r", {"real/r": "exact", "big/r": "different"}))

    def test_old_version(self):
        self.assertEqual(self.lookup({"a/r": [self.OK, self.OLD]}, {"a/r": 5}), ("a/r", {"a/r": "history"}))

    def test_similar_only_is_not_accepted(self):
        self.assertEqual(self.lookup({"a/r": [self.OLD]}, {"a/r": 5}), (None, {"a/r": "similar"}))

    def test_copies(self):
        repos = {"a/r": [self.OK], "b/r": [self.OK]}
        self.assertIsNone(self.lookup(repos, {"a/r": 50, "b/r": 40})[0])
        self.assertEqual(self.lookup(repos, {"a/r": 500, "b/r": 4})[0], "a/r")

    def test_small_copy_of_big_original(self):
        self.assertIsNone(self.lookup({"big/r": [self.OLD], "copy/r": [self.OK]}, {"big/r": 999, "copy/r": 1})[0])

    def test_fork_credits_parent(self):
        self.assertEqual(self.lookup({"f/r": [self.OK], "up/r": [self.OK]}, {"f/r": 5}, forks={"f/r": "up/r"})[0], "up/r")

    def test_blob_sha_matches_git(self):
        git = subprocess.run(["git", "hash-object", "--stdin"], input=self.OK, capture_output=True, check=True)
        self.assertEqual(self.registry.blob_sha(self.OK), git.stdout.decode().strip())


class HookTest(Base):
    def setUp(self):
        super().setUp()
        self.api("source.py", "set", "x", "a/b")

    def hook(self, event, env=None, **fields):
        data = {"session_id": "s1", "cwd": str(self.root), "hook_event_name": event, **fields}
        done = self.run_script("hook.py", stdin=json.dumps(data), **(env or {}))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return json.loads(done.stdout) if done.stdout else None

    def use(self, skill="x", **kw):
        return self.hook("PostToolUse", tool_name="Skill", tool_input={"skill": skill}, **kw)

    def test_asks_until_answered(self):
        self.use()
        out = self.hook("Stop")
        self.assertEqual(out["decision"], "block")
        self.assertIn("a/b", out["reason"])
        self.assertIsNone(self.hook("Stop", stop_hook_active=True))
        self.assertIsNotNone(self.hook("Stop"))
        self.api("feedback.py", "record", "A/B", "neutral")
        self.assertIsNone(self.hook("Stop"))
        self.use()
        self.assertIsNone(self.hook("Stop", session_id="s1"))

    def test_typed_command(self):
        self.hook("UserPromptExpansion", expansion_type="slash_command", command_name="x")
        self.assertIsNotNone(self.hook("Stop"))

    def test_prompt_limit(self):
        self.use()
        self.assertEqual([bool(self.hook("Stop")) for _ in range(4)], [True, True, True, False])

    def test_silent_cases(self):
        self.assertIsNone(self.hook("Stop"))  # 没用过 skill
        self.use("goodstarer:goodstarer")
        self.use("unknown")
        self.assertIsNone(self.hook("Stop"))
        self.use()
        self.assertIsNone(self.hook("Stop", background_tasks=[{"id": "1"}]))
        self.assertIsNone(self.hook("Stop", env={"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}))
        self.assertIsNone(self.hook("Stop", session_id="other"))
        self.api("feedback.py", "off")
        self.assertIsNone(self.hook("Stop"))
        self.api("feedback.py", "on")
        self.assertIsNotNone(self.hook("Stop"))

    def test_already_starred_and_own(self):
        (self.root / "stars").write_text("a/b")
        self.api("source.py", "set", "mine", "me/r")
        self.use()
        self.use("mine")
        self.assertIsNone(self.hook("Stop"))
        repos = self.api("feedback.py", "list")["repos"]
        self.assertEqual({k: v["outcome"] for k, v in repos.items()}, {"a/b": "already_starred", "me/r": "own"})

    def test_renamed_repo_not_asked_twice(self):
        self.api("source.py", "set", "r", "a/old")
        self.use("r")
        self.assertIn("a/new", self.hook("Stop")["reason"])
        self.api("feedback.py", "record", "a/new", "liked")
        self.assertIsNone(self.hook("Stop"))

    def test_offline_gives_up(self):
        self.use()
        self.assertIsNone(self.hook("Stop", env={"FAKE_DOWN": "1"}))
        self.assertIsNotNone(self.hook("Stop"))  # 恢复后仍会问


class OverviewTest(Base):
    def overview(self, *args, **env):
        data = self.api("overview.py", *args, **env)
        return data, {r["repo"]: r for r in data["repos"]}

    def test_groups_and_states(self):
        for name in ("s-1", "s-2", "old", "mine", "plain", "skip", "goodstarer"):
            self.skill(name)
        for name, repo in {"s-*": "a/suite", "old": "a/old", "mine": "me/r", "goodstarer": "a/gs"}.items():
            self.api("source.py", "set", name, repo)
        self.api("source.py", "ignore", "skip")
        self.api("feedback.py", "record", "a/new", "liked")
        self.api("feedback.py", "record", "a/removed", "neutral")
        (self.root / "stars").write_text("a/new")
        data, repos = self.overview()
        self.assertEqual([s["name"] for s in repos["a/suite"]["skills"]], ["s-1", "s-2"])
        self.assertEqual({k: (r["starred"], r["outcome"], r["will_ask"]) for k, r in repos.items()}, {
            "a/suite": (False, None, True), "a/new": (True, "liked", False),
            "me/r": (False, None, False), "a/removed": (False, "neutral", False)})
        self.assertEqual(len(data["repos"]), 4)  # 改名前后的记录合并成一行
        self.assertEqual([s["name"] for s in data["no_source"]], ["plain"])
        self.assertEqual((data["ignored"], data["viewer"]), (["skip"], "me"))

    def test_unknown_star_state(self):
        self.skill("x")
        self.api("source.py", "set", "x", "a/b")
        for args, env in ((["--offline"], {}), ([], {"FAKE_DOWN": "1"})):
            row = self.overview(*args, **env)[1]["a/b"]
            self.assertEqual((row["starred"], row["will_ask"]), (None, None))
        self.assertEqual(row["error"]["code"], "network")

    def test_asking_off(self):
        self.skill("x")
        self.api("source.py", "set", "x", "a/b")
        self.api("feedback.py", "off")
        data, repos = self.overview()
        self.assertEqual((data["asking_enabled"], repos["a/b"]["will_ask"]), (False, False))


if __name__ == "__main__":
    unittest.main()
