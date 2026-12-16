# 对话清单 overview.py

```
overview.py [--cwd <项目目录>] [--offline]
```

只读。默认逐个仓库向 GitHub 查当前 star 状态，所以用户在网页上点过或取消过也能反映出来。

## 怎么展示

先用一句话总结 `summary`，再列一张表，每个仓库一行并编号，方便用户说“2 点上”：

| # | 仓库 | skill | star | 状态 |
|---|---|---|---|---|
| 1 | [owner/a](https://github.com/owner/a) | a | ★ 已点 | 你说好用 |
| 2 | [owner/b](https://github.com/owner/b) | b-one 等 25 个 | 未点 | 下次用完会问 |

- 同一仓库的 skill 超过 3 个时写“某某 等 N 个”，用户问起再展开。
- **star 列**：`starred` 为 true 写“★ 已点”，false 写“未点”，null 写“没查到”并说明 `error`。
- **状态列**，按顺序取第一个符合的：
  1. `own` → 你自己的仓库
  2. `outcome`：`liked` → 你说好用；`neutral` → 你说一般；`never` → 不再问
  3. `skills` 为空 → skill 已卸载
  4. `will_ask` 为 true → 下次用完会问；`starred` 为 true → 已点过，不会问
- `liked` 但 `starred` 为 false，说明当时没点成或后来被取消，单独提一句。
- `no_source` 放在表格下面用一行列出名字；`candidate` 附上候选仓库。没有来源不代表有问题，很可能是用户自己写的。
- `ignored` 不为空时用一行列出。
- `asking_enabled` 为 false 时，开头就说明自动追问已关闭。

最后用一句话提示能做什么，不要罗列命令。

## 用户接着说要改

| 用户说 | 执行 |
|---|---|
| 给 2 点上 | `star.py add <repo> --confirmed`，再 `feedback.py record <repo> liked` |
| 撤回 1 | `star.py remove <repo> --confirmed`，再 `feedback.py record <repo> neutral`，免得又来问 |
| 2 不用问了 | `feedback.py record <repo> never` |
| 重新问 2 | `feedback.py forget <repo>`；已点过 star 的仍不会问 |
| 来源错了，应该是 X | `source.py set <skill> <owner/repo>`；整套用通配 |
| 这个是我自己写的 | `source.py ignore <skill>` |
| 查查没来源的那些 | `source.py lookup <skill>…`；会把名字发给 skills.sh，像私有的先问 |
| 关掉 / 打开追问 | `feedback.py off` / `on` |

编号只对应最近一次展示的表。“都点上”这类批量要求，先列出将要点的仓库名，得到确认后再逐个执行，因为每一个都会公开显示在用户的账号上。

改完只说改了什么，不必重新打印整张表。
