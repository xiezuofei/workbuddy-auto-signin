# WorkBuddy GitHub Actions 云端部署

此模式在 GitHub 的 Linux 运行环境中调用原有 `signin.py` 的签到和成长中心逻辑，运行时不需要你的 Mac 在线。每次执行都先查签到状态，再按原项目逻辑处理奖励、Buddy 和补登；既有 Windows、macOS、本地多账号及 Qoder CN 功能不变。云端工作流当前只运行一组 WorkBuddy 账号，不包含 Qoder CN。

**前提和限制：**你必须能够取得当前账号可用的**明文 access token** 和对应的 `uid`。如果凭据文件中的 `accessToken` 是 `$wbEncrypted` 对象，它不能直接放进 Secrets 后在 Linux 上使用。原项目可以在本机借助写入凭据的 WorkBuddy 客户端运行时读取它；下文提供一次性复制工具。请勿上传完整加密文件、客户端密钥或 refresh token。工具使用已有登录态，不尝试跳过登录、验证码或二次验证；将访问令牌放到 GitHub 会把账号访问权限扩展到云端工作流。

客户端会更新其自己的登录态，但 GitHub Secrets 中的快照不会随之改变，令牌过期、被撤销或账号安全策略要求重新验证时，云端任务会失败，需要重新取得授权并更新 Secret。客户端包含私有续期流程，但本项目尚未验证云端使用时的令牌轮换与安全持久化，不会自动调用它；与客户端共用刷新令牌还可能影响现有登录态。WorkBuddy [开放平台 OAuth 刷新接口](https://open.workbuddy.cn/docs/openapi)用于开放平台 API，需要注册应用；其文档没有说明该令牌可用于本项目的签到及成长中心接口，所以这里不会把两者混用。不要提供 refresh token、密码或验证码。

## 一、合并代码并启用 Actions

1. 将包含 `cloud_signin.py` 和 `.github/workflows/workbuddy-cloud.yml` 的 PR 合并到此仓库的默认分支。定时工作流只从默认分支运行。
2. 打开仓库的 **Actions** 标签页。若这是公开仓库的 fork，按页面提示启用工作流；fork 的定时工作流可能默认停用。
3. 工作流名为 **WorkBuddy 云端签到**，按 UTC `17 */4 * * *` 计划运行；北京时间约为每天 00:17、04:17、08:17、12:17、16:17、20:17。

GitHub 可能延迟或丢弃繁忙时段的定时运行；公开仓库连续 60 天没有仓库活动时，定时工作流可能被禁用，需要在 Actions 页面重新启用。详见 GitHub 的[定时事件说明](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)和[启用工作流说明](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows)。不要依赖此方案保证永不漏签。

## 二、配置账号 Secrets

在仓库 **Settings → Secrets and variables → Actions → Secrets → New repository secret** 中逐项添加：

| Secret 名称 | 值 | 是否必需 |
|---|---|---|
| `WORKBUDDY_ACCESS_TOKEN` | 由你合法取得的、当前有效的明文 access token，仅填 token 本身 | 必需 |
| `WORKBUDDY_UID` | 与该令牌对应的账号 `uid` | 必需 |
| `WORKBUDDY_ENTERPRISE_ID` | 对应账号的 `enterpriseId`，若原会话没有则留空 | 可选 |
| `WORKBUDDY_SERVERCHAN_SENDKEY` | Server酱 SendKey；云端执行失败时发送一条不包含账号详情的提示 | 可选 |

可选的非敏感配置在同页的 **Variables** 中添加：

| Variable 名称 | 值 |
|---|---|
| `WORKBUDDY_EDITION` | `cn`（默认）或 `ai`；分别使用 `https://copilot.tencent.com` 和 `https://www.workbuddy.ai` |
| `WORKBUDDY_DOMAIN` | 仅当原会话的 `auth.domain` 存在时填写。国内版支持 `www.workbuddy.cn` 或 `copilot.tencent.com`；AI 版支持 `www.workbuddy.ai` |

如果你的本地客户端会话是明文格式，`accessToken` 在其 `auth` 中，`uid` 和可选的 `enterpriseId` 在其 `account` 中。macOS 默认文件路径是 `~/Library/Application Support/CodeBuddyExtension/Data/Public/auth/workbuddy-desktop.info`；其他位置和版本见项目主 README。可先运行 `python3 signin.py doctor` 查看 `credential_format`：`plaintext` 是明文格式，`sym-v1` 是需要本机运行时的加密格式。`doctor` 不验证服务端认证，也不显示 token。

### macOS 一次性复制到 Secrets

在已登录 WorkBuddy 的 Mac 上，可使用仓库里的辅助工具，一次只复制一个值：

```bash
cd /path/to/workbuddy-auto-signin
python3 copy_cloud_secret.py token  # 粘贴到 WORKBUDDY_ACCESS_TOKEN
python3 copy_cloud_secret.py clear  # 粘贴后清空当前剪贴板
python3 copy_cloud_secret.py uid    # 粘贴到 WORKBUDDY_UID
python3 copy_cloud_secret.py clear
```

每次运行 `token` 或 `uid` 后，先在 GitHub 创建对应 Secret 并粘贴，再运行 `clear`。工具不联网、不在终端显示凭据、不写明文文件；它复用原项目的客户端运行时在本机内存中处理加密会话。这是非官方客户端内部接口，并不是 WorkBuddy 官方支持的凭据导出功能，后续客户端版本可能不兼容。**访问令牌会暂时进入系统剪贴板**，其他有权限的应用或剪贴板历史工具可能读取或保存它；如无法接受，请不要使用此方式。清空当前剪贴板不能保证清除第三方历史记录。

在自己的可信设备上配置这些值；**不要把完整会话文件、token、验证码或 refresh token 粘贴到聊天、Issue、PR、命令行参数或仓库文件中**。访问令牌相当于账号的登录凭据；任何能修改工作流并访问该 Secret 的人都可能读取它。仅向可信人员授予仓库写权限；怀疑泄露时立即在 WorkBuddy 撤销会话或重新登录，并更新 Secrets。GitHub 的[Secrets 配置说明](https://docs.github.com/en/actions/security-guides/using-secrets-in-github-actions)介绍了访问限制。

## 三、先做只读验证，再启用领取

1. 打开 **Actions → WorkBuddy 云端签到 → Run workflow**，选择默认分支和 `status`，点击运行。此模式只调用签到状态查询，不领取奖励。
2. 查看日志中的 JSON：`STATUS_OK` 且退出成功表示该次只读认证检查通过；`AUTH_REJECTED` / HTTP 401 表示服务端拒绝认证，需检查或更新凭据；HTTP 403 可能是权限或活动条件，不应简单认定为过期。
3. 验证通过后可手动选择 `auto`；它会实际签到、领取符合条件的成长奖励，并可能按原项目规则消耗补登卡或兑换奖励。后续定时任务自动使用 `auto`。
4. 任务运行日志在 Actions 的对应运行记录中。失败会以非零退出码标记；可在 GitHub [通知设置](https://docs.github.com/en/subscriptions-and-notifications/how-tos/managing-github-actions-notifications)中启用 Actions 邮件及“只通知失败”。定时任务通知发给最后修改该 cron 的用户。配置可选 Server酱 Secret 后，脚本执行失败时还会发送提醒；如果任务根本没有启动，Server酱不会收到提醒。

云端脚本不把凭据写入仓库、缓存或制品，只在进程环境和内存中使用；日志对已知敏感值进行脱敏，不输出状态接口原始响应。它限制请求至所选版本的官方 HTTPS 主机并禁止重定向，防止凭据被转发到其他主机。服务端变更或风控仍可能使调用失败；不要尝试绕过平台限制。

## 四、费用与维护

按 GitHub 当前规则，本公开仓库使用标准 GitHub 托管 Linux runner 的计算免费；私有仓库使用账户包含的计算额度，超额可能停止运行或产生费用，具体以账户和 [GitHub 计费说明](https://docs.github.com/en/actions/concepts/billing-and-usage)为准。本工作流不上传制品、不安装第三方依赖。GitHub 定时任务限制、平台活动规则和令牌有效性都可能变化，因此无法承诺无限期、零维护运行。
