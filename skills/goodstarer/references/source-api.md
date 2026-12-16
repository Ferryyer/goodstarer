# 来源接口 source.py

`resolve` 只读本地文件，不联网，不改任何东西。

```
source.py resolve <skill> [--path <skill 目录>] [--cwd <项目目录>]
source.py lookup <skill>... [--cwd <项目目录>] [--no-save]
source.py set <skill 或通配> <owner/repo 或 URL>
source.py ignore <skill 或通配>
source.py unset <skill 或通配>
source.py list
```

插件 skill 写成 `plugin:skill`。

## resolve 输出

```json
{"schema_version": 1, "ok": true, "skill": "agent-reach", "path": "/…/agent-reach",
 "status": "resolved", "repo": "Panniantong/Agent-Reach", "url": "https://github.com/Panniantong/Agent-Reach",
 "evidence": {"method": "frontmatter", "detail": "homepage"}, "candidates": []}
```

| status | 含义 | 自动追问 |
|---|---|---|
| `resolved` | 有明确来源 | 会 |
| `candidate` | 只在正文里见到仓库链接，列在 `candidates` | 不会 |
| `unresolved` | 没有线索；`path` 为 null 表示连目录也没找到 | 不会 |
| `ignored` | 用户登记了忽略 | 不会 |

## 识别顺序

命中即停，`evidence.method` 说明依据：

1. `user_map`：用户登记的来源。精确名优先于通配，长通配优先于短通配。
2. `frontmatter`：`SKILL.md` 顶层或 `metadata` 下的 `repository`、`source`、`homepage`、`url`。
3. `plugin_manifest`：插件 `plugin.json` 的 `repository`、`homepage`。
4. `skill_lock`：skills CLI 的安装记录（`~/.agents/.skill-lock.json`、项目 `skills-lock.json`）。
5. `git_remote`：skill 所在仓库的 `upstream`，其次 `origin`。skill 位于仓库的隐藏目录（如 `.claude/skills/`）时不采用，因为那是使用者的项目，不是 skill 作者的仓库。

## lookup：联网查找

本地能认出就直接返回，不联网。否则：

1. 候选来自正文提到的仓库，以及 skills.sh 上安装量最高的 5 个同名 skill。
2. 在本地计算 `SKILL.md` 的 git 指纹，与候选仓库的当前版本和最近 20 次提交比对。
3. 内容一致才返回 `resolved`，并自动登记，之后离线可用。`--no-save` 只看结果。

发出去的只有 skill 名（给 skills.sh）和对公开仓库的读取请求（给 GitHub），不含文件内容。自动 hook 不会调用它。

输出为 `{"results": [...]}`，每个 skill 一项，各有自己的 `ok`；一个失败不影响其他。每项在 `resolve` 的字段之外还有 `saved`、可能出现的 `warning`，以及 `matches`：

| match | 含义 |
|---|---|
| `exact` | 与仓库当前版本完全一致 |
| `history` | 与仓库某个历史版本完全一致，即本机装的是旧版 |
| `similar` | 相似度不低于 0.6，可能是改过的版本，需用户确认 |
| `different` | 只是同名 |

多个仓库内容都一致时，优先取正文提到的那个，其次取安装量领先 10 倍以上的；仍分不清就返回 `candidate`。每个 skill 大约需要 10–30 秒，一次查很多时放后台运行。

skills.sh 的这个搜索接口不需要登录，但不是它文档里的正式接口，将来可能变动，届时会报 `registry_unavailable`。

## 登记来源

复制安装的 skill 往往没有线索，用户确认出处后登记一次即可，例如一整套 skill：

```
source.py set 'lark-*' larksuite/cli
```

通配要加引号。登记保存在 `~/.config/goodstarer/sources.json`，可用 `GOODSTARER_HOME` 改目录。

错误码：`registry_unavailable`（改用 `set` 手动登记）、`github_error` / `network`（稍后重试）、`skill_not_found`、`invalid_skill`、`invalid_repo`、`bad_store`（登记文件损坏，修好或删除它）。
