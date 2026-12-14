# 衡见 · 保单检视

当前代码及已核验的服务器版本为 v0.6.6（2026-11-10）；这是批准后的直接服务器更新，尚未形成 GitHub/GHCR 正式发布。请先阅读 [当前实施状态与未完成验收](IMPLEMENTATION_STATUS.md)，不要将旧版部署或备份说明当作当前线上策略。

这是一个移动端优先的保单 PDF 解析、人工校验和报告系统。基础流程完全不依赖 AI：营销员可以在手机、iPad 或电脑上传加密 PDF，核对保单字段，然后导出 PDF、长图或离线 HTML。

AI 深度解读默认关闭，是以后可按授权启用的可选能力。Hermes 客户资料归档也默认关闭，不影响独立服务器版使用。

## 当前能力

- 支持带密码 PDF、扫描型 PDF OCR、多 PDF 合并和重复保单识别。
- 可编辑产品名、投保人、被保险人、生效日、到期日、缴费期、保障内容和金额。
- 人工修改后重新计算概览和金额勾稽，确认前提示待核对字段。
- 展示险种结构、家庭成员保障矩阵、缴费计划、现金流和分类保单明细。
- 提供不依赖 AI 的家庭保障梳理、亮点、资产配置框架、低利率说明和优化建议。
- 导出 AES-256 密码 PDF、未加密长图、AES-GCM 加密离线 HTML；不设密码时会明确提示风险。
- 原 PDF 使用内存临时盘，超时、失败或处理完成后清理；在线结构化记录默认七天清理，备份、用户下载和已授权外部归档不受这一在线期限的统一保证。
- 管理员可生成一次性邀请链接；每位朋友使用独立账号，客户、任务、报告、导出和顾问信息严格隔离。
- 管理员可停用账号、生成一次性密码重置链接；重置还必须使用测试者注册时本人保存的恢复密钥，管理员不能单独冒充登录。测试者可修改密码或申请删除自己的全部资料。
- Hermes 按账号一对一绑定。未绑定账号完全不显示导入区，也绝不会回退到管理员的默认 Hermes。
- Docker Compose 部署 PostgreSQL、API、Worker、PWA 和 Caddy；Redis 已移除。
- GitHub Actions 自动测试、密钥与漏洞扫描、构建私有 GHCR 镜像；生产只按镜像摘要部署，不使用 `latest`。
- restic 客户端加密备份及 R2 恢复能力：本次 v0.6.6 一次性异地恢复已通过，但未启用自动备份或删除；不能承诺所有副本七天内清除。
- 版本备份保留/清理工具仍是本地候选实现，未覆盖生产的退役保护。没有另行批准前不删除旧快照或重启旧定时任务。
- 月度缴费同时保留原报告概览与逐月合计，缺失续页、差额、来源页码和人工采用口径均可追溯。
- 页面和导出报告显示版本发布日期，账号设置显示当前服务器实际上线时间。

## 部署参数示例

下面全部是占位示例。真实服务器地址、账号、域名和客户目录只填写在服务器的 `.env.production` 及 GitHub Actions Secrets 中，不提交到仓库。

- 服务器：`YOUR_SSH_USER@YOUR_SERVER_IP`
- Cloudflare 区域：`example.com`
- 系统域名：`review.example.com`
- 现有 `www.example.com` 不需要修改。
- 公网 80 已由 Hermes 的系统 Caddy 占用；本系统保留它，只使用公网 443，并把内部 HTTP 绑定到 `127.0.0.1:18080`。

首次部署的通用步骤见 [零代码经验部署手册](docs/DEPLOYMENT_ZH.md)。已有生产环境先看 [当前状态](IMPLEMENTATION_STATUS.md) 与 [备份覆盖核验](docs/BACKUP_SCOPE_AUDIT_ZH.md)，不得重复首次初始化命令覆盖配置、解密密钥或退役保护。

## 最常用的服务器命令

以下命令都在服务器的 `/opt/policy-review` 目录执行，并显式读取生产环境文件：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production ps
sudo docker compose --env-file .env.production logs --tail=100 api worker
sudo docker compose --env-file .env.production config --quiet
curl -fsS https://review.example.com/api/health/live
curl -fsS https://review.example.com/api/health/ready
```

不要执行 `docker compose down -v`；`-v` 会删除数据库卷。

## 本地开发

Windows PowerShell：

```powershell
Copy-Item .env.example .env
uv sync --extra dev
$env:PYTHONPATH="apps/api"
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

另开一个 PowerShell：

```powershell
Set-Location apps/web
npm ci
npm run dev
```

生产环境必须使用 `.env.production`，并保持 `APP_AUTH_DISABLED=false`。

## 安全边界

- 真实 PDF、密码、`.env.production`、数据库、备份和客户目录不得进入 Git。
- PDF 密码只在处理进程内存中使用，不写数据库或日志。
- 长图永远不加密，导出前需要二次确认；包含真实客户信息时请谨慎转发。
- 姓名只能用于查找 Hermes 候选客户，出现重名必须人工核对，未确认前不写入。
- 管理员只能看到测试账号状态和客户数量，不能直接打开测试者的客户报告。
- 不同账号不得共享同一个 Hermes 连接；连接令牌只保存在服务器生产配置中。
- AI 默认关闭。开启时只发送去标识化结构化快照，不发送原 PDF、PDF 密码或页面图片。
- 本系统非官方，结论仅根据上传文件生成，仅供参考和研究使用。

## 相关文档

- [零代码经验部署、升级、备份、恢复与回滚](docs/DEPLOYMENT_ZH.md)
- [Hermes 客户资料与可选 AI 集成](docs/HERMES_INTEGRATION_ZH.md)
- [v0.6.2 发布说明](docs/history/RELEASE_0.6.2_ZH.md)
- [v0.6.3 多账号测试版说明](docs/history/RELEASE_0.6.3_ZH.md)
- [v0.6.3 傻瓜式升级与朋友测试](docs/UPGRADE_0.6.3_ZH.md)
- [v0.6.4 页面与缴费核对升级](docs/UPGRADE_0.6.4_ZH.md)
- [v0.6.1 发布说明](docs/history/RELEASE_0.6.1_ZH.md)
- [v0.6.0 安全升级说明](docs/history/RELEASE_0.6.0_ZH.md)
- [私密真实报告回归测试](docs/PRIVATE_REGRESSION_ZH.md)
- [当前实施状态](IMPLEMENTATION_STATUS.md)
- [第一阶段事实可信与可复核](docs/PHASE1_TRUSTED_REVIEW.md)
- [一次性异地备份与恢复记录](docs/OFFSITE_RECOVERY_0.6.6_ZH.md)

`docs/history/` 下的历史热修与旧版本发布说明仅供追溯，详见 [CHANGELOG.md](CHANGELOG.md)；它们不是降级或重新初始化备份的操作指令。
