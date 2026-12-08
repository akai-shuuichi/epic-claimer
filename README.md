# weekly-freebie

个人用的每周定时任务，跑在 GitHub Actions 上。

运行状态加密后存在 `actions/cache`，不会提交到仓库。

## 配置

Settings → Secrets and variables → Actions 中按工作流里 `Check secrets` 一步列出的名字添加 Repository secrets，其中 `PERSIST_KEY` 可用 `openssl rand -base64 32` 生成。

配置后在 Actions 页面手动运行一次，之后按 `schedule` 自动执行。

## 说明

- `patches/` 为运行时补丁。
- cache 长期未使用会被清除，届时会重新初始化。
- 更换 `PERSIST_KEY` 会使旧缓存失效。
- 如果 Epic 要求人工验证，工作流会停止，不会自动解验证码。
