# goodstarer

> A Claude Code plugin that asks whether a skill was useful once your task is done, and stars its GitHub repo only if you say yes.

用完一个 skill，问你一句好不好用；你说好，就给它的 GitHub 仓库点 star。

- 只有你同意才会点，每个仓库只问一次。
- 已经点过的、你自己的、找不到来源的仓库都不问。

## 使用

需要 Python 3.9+、git 和已登录的 [GitHub CLI](https://cli.github.com/)。

在 Claude Code 里运行：

```
/plugin marketplace add Ferryyer/goodstarer
/plugin install goodstarer@goodstarer
```

然后新开一个会话。不想再被问时，直接说“别再问我 star 了”。

只想手动使用（没有自动追问），把 `skills/goodstarer` 复制或链接到 skills 目录即可。

找不到来源的 skill 不会触发追问。可以联网查一次并登记（会把 skill 名发给 skills.sh）：

```bash
python3 skills/goodstarer/scripts/source.py lookup <skill> [更多 skill…]
```

## 查看清单

对 Claude 说“看看我的 skill 和 star”，会列出每个 skill 的来源仓库、是否点过 star、之后还会不会问。接着可以直接说“给 2 点上”“撤回 1”“这个来源错了”。

## 结构

```
.claude-plugin/plugin.json   插件清单
hooks/hooks.json             自动触发
skills/goodstarer/
  SKILL.md                   主流程
  references/                接口细节，按需读取
  scripts/overview.py        汇总清单
  scripts/source.py          读取 skill 来源
  scripts/registry.py        联网查来源并核对内容
  scripts/star.py            查询、添加、取消 star
  scripts/feedback.py        记录回答
  scripts/hook.py            hook 入口
tests/                       python3 -m unittest discover tests
```

## 隐私与权限

- star 通过你本机登录的 `gh` 完成，以你的名义公开显示；脚本不读取 token。
- 自动追问只访问 GitHub。只有运行 `lookup` 时才会把 skill 名发给 skills.sh。
- 记录保存在本机 `~/.config/goodstarer/`。

目前只支持 github.com，以及 Linux / macOS 上的 Claude Code。

## License

[MIT](LICENSE)
