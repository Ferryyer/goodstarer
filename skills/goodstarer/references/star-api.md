# 加星接口 star.py

通过 `gh` 使用用户当前登录的 github.com 账号，不接触 token。

```
star.py check  <owner/repo 或 URL>
star.py add    <owner/repo 或 URL> --confirmed
star.py remove <owner/repo 或 URL> --confirmed
```

## 输出

```json
{"schema_version": 1, "ok": true, "repo": "owner/repo", "url": "https://github.com/owner/repo",
 "viewer": "当前账号", "own": false, "starred": true, "changed": true}
```

- `repo` 是 GitHub 返回的当前名字，仓库改名后可能与输入不同。
- `own` 为 true 表示仓库属于当前账号。
- `changed` 只有 `add` / `remove` 返回；本来就是目标状态时为 false，重复执行没有副作用。
- `add` / `remove` 会回读确认，`starred` 是回读后的真实状态。

成功退出 0，失败退出 1，参数错误退出 2。

## 错误码

| code | 处理 |
|---|---|
| `not_confirmed` | 先取得用户同意，不要直接补参数重试 |
| `gh_missing` / `not_authenticated` | 请用户安装 gh 或运行 `gh auth login`，不要索要 token |
| `forbidden` | 多为 token 缺权限，classic token 需要 `public_repo`：`gh auth refresh -s public_repo` |
| `repo_not_found` | 来源可能已删除或登记错了，核对来源 |
| `network` / `github_error` | 可重试一次，仍失败就给用户仓库链接 |
| `not_verified` | 请求发出但回读不符，请用户到仓库页面核对 |
| `invalid_repo` | 只支持 github.com 上的仓库 |
