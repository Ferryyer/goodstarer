# 反馈记录与自动追问

## feedback.py

```
feedback.py record <owner/repo> liked|neutral|never
feedback.py forget <owner/repo>    # 清除记录，下次用到会再问
feedback.py list
feedback.py off | on               # 关闭 / 恢复所有自动追问
```

每个仓库只问一次，有任何记录就不再问。`already_starred` 和 `own` 由 hook 自动写入。

## hook 工作方式

| 事件 | 作用 |
|---|---|
| `PostToolUse`（Skill） | 记录模型调用的 skill |
| `UserPromptExpansion` | 记录用户手动输入的 `/skill` |
| `Stop` | 联网查一次 star 状态，需要问时让模型继续一轮 |

## 没有追问？依次检查

1. `source.py resolve <skill>` 是否为 `resolved`。
2. `feedback.py list`：`enabled` 是否为 true，该仓库是否已有记录。
3. `star.py check <repo>` 是否正常。GitHub 连不上时不提问，同一会话失败 2 次后放弃。
4. 是否为 `claude -p`：无人值守时默认不问。
5. 是否还有后台任务在跑：会等后台任务结束后的下一次回复。
6. 同一会话同一仓库最多提醒 3 次，模型判断任务未完成时会跳过。

以上都正常时，用 `claude --debug` 并设 `GOODSTARER_DEBUG=1` 查看 hook 报错。

数据都在 `~/.config/goodstarer/`，删掉目录即可完全重置。
