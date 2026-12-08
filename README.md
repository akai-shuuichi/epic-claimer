# weekly-freebie

用 GitHub Actions 定时运行 [epic-awesome-gamer](https://github.com/QIN2DIM/epic-awesome-gamer)，自动领取 Epic 每周免费游戏。

公开仓库可以免费使用 GitHub 自带的 runner。登录状态（浏览器配置、日志）会用 AES-256 加密后存进 `actions/cache`，**不会提交到 git**。别人 fork 后提 PR 触发的工作流拿不到 `PERSIST_KEY`，即使读到 cache 也无法解密。

## 配置

在 Settings → Secrets and variables → Actions 中添加：

| Secret | 说明 |
|---|---|
| `EPIC_EMAIL` | Epic 账号（需关闭两步验证） |
| `EPIC_PASSWORD` | Epic 密码 |
| `PERSIST_KEY` | 加密缓存用的随机密钥，用 `openssl rand -base64 32` 生成 |

配置完成后，在 Actions 页面手动运行一次 “Claim Epic free games”。之后每周四、周五 23:10 UTC（北京时间周五、周六 07:10）自动运行。

## 对上游的补丁

`patches/` 下的文件会在运行时复制进上游的 `app/` 目录：

- `epic_patches.py`：适配 Epic 商店新界面。免费游戏改为点击 “Get” → “Add to library” 领取；登录时如果出现 “Welcome back” 账号选择页，直接选中已记住的账号。
- `kilo_provider.py`：把 hcaptcha-challenger 的 Gemini 调用转发到免费视觉模型。
- `fetch_camoufox.py`：下载 Camoufox 时带上 GitHub token，避免 API 限流。
- 工作流会把 hcaptcha-challenger 升级到最新版（0.18.10 无法解析当前的 hCaptcha 数据）。

## hCaptcha 识别模型

默认用 [Kilo AI](https://kilo.ai) 网关的免费视觉模型 `nvidia/nemotron-3.5-super-vl:free`（与 [our-free-model](https://github.com/Ebony-Vinyl/dsh-our-free-model) 的 Kilo 免费池相同），无需 key。免费池的请求可能被上游记录，这里只发送验证码图片。

- 换模型：在 Settings → Variables → Actions 添加 `CAPTCHA_LLM_MODEL`，如 `openrouter/free`。
- 改回 Gemini：添加 Secret `GEMINI_API_KEY`（[Google AI Studio](https://aistudio.google.com/apikey) 免费申请），设置后自动使用 Gemini。

## 说明

- cache 7 天没被用到会被 GitHub 自动清除；被清除后，下次运行会重新登录。
- 更换 `PERSIST_KEY` 后，旧的缓存会被忽略，下次运行会重新登录。
- 不保存录屏；日志中出现的 Secret 会被 GitHub 自动打码。
