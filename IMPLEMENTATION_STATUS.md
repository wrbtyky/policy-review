# 保单检视系统 v0.6.2 实施状态

更新时间：2026-07-19（Asia/Hong_Kong）

## 当前结论

v0.5.1 已作为不可修改的线上基线保留。v0.6.0 标签因发布工作流引号错误在构建前失败，未生成镜像或 Release；v0.6.1 完成首个正式镜像发布；v0.6.2 去除仓库中的个人基础设施参数并增加防复发检查。

AI 继续默认关闭、低优先级。解析、人工核对、确定性分析、报告导出和 Hermes 客户归档均不依赖 AI。

## v0.6.2 已实现或已进入代码的内容

- 原 PDF 使用 API 专属内存临时盘；API 定时清理超时任务，并在启动时扫描孤儿文件。
- 密码 PDF 改为 AES-256；离线 HTML 保持 AES-GCM。无密码导出和未加密长图均明确提示风险。
- API、Worker、迁移容器使用非 root、只读根文件系统、丢弃 capabilities，并限制 CPU、内存和进程数。
- 各容器只获得运行所需环境变量；Caddy 不再读取管理员密码或 Hermes Token。
- Redis 已移除；删除任务与 Hermes 重试改用 PostgreSQL 持久记录。
- 新增 `/api/health/live` 与 `/api/health/ready`，就绪检查覆盖数据库、临时盘、迁移版本和 Worker 心跳。
- 敏感 API 使用 `Cache-Control: no-store`；客户候选搜索增加 POST JSON 版本，旧接口仅作一版兼容。
- 审核草稿增加强类型 Schema、版本号和修订号；人工修改后重新计算总额。
- 多 PDF 合并先核对客户身份；姓名明显不同时拒绝合并，同一保单冲突进入人工复核。
- Hermes Bridge 增加写入前检查、客户级锁、临时文件原子替换、稳定客户 ID 和内容哈希幂等。
- 文件归档、Nowledge Memory 和撤回状态分开显示；超时后读取并核对快照 ID 与内容哈希。
- 客户删除使用异步任务和审计墓碑，防止恢复七天内备份后让已删除客户重新出现。
- 每份备份包含独立删除墓碑账本；恢复旧快照后可重放最新账本，避免已删除客户被旧备份复活。
- GitHub Actions 已覆盖后端测试、前端测试与构建、密钥扫描、依赖/配置漏洞扫描和 Docker 构建。
- 标签发布将 API、Web 推送到私有 GHCR，记录提交 SHA、镜像摘要、SBOM 和来源证明。
- 生产部署使用手动工作流和受限 SSH 密钥，服务器只接受固定格式的部署命令，失败自动回到上一镜像。
- restic 每日对 PostgreSQL、生产配置和本系统生成的 Hermes 文件做客户端加密备份；本机和 Cloudflare R2 最长保留 7 天，每月做隔离恢复验证。

## 本地已通过的检查

- Python 全量测试通过（私密 PDF/OCR 环境项按条件跳过）。
- Ruff、Python compileall、跟踪及未跟踪源码密钥扫描通过。
- 前端 Vitest 4 个文件、10 项测试通过，TypeScript/Vite 生产构建通过。
- 前端生产依赖审计为 0 个已知漏洞。
- `docker compose config --quiet` 通过；尚未启动本机 Docker 容器。
- AES-256 PDF 自动检查、错误密码/正确密码读取与首屏渲染测试通过。

## 上线前仍须完成的验收

- 在真实 Compose 中验证错误密码、任务超时和主动放弃后，物理 PDF 文件确实消失。
- 检查导出 PDF 的加密字典，确认是 AES-256，而不是只验证“打不开”。
- 检查每个容器的环境变量，确认 Caddy、Worker、迁移容器看不到无关密钥。
- 用合成 PDF 完成 GitHub CI；真实 58 页客户报告只在私有环境做回归，不上传 GitHub。
- 在 390px 手机、768px iPad 和桌面完成登录、声明、上传、字段编辑、导出、同步和撤回验收。
- 在服务器真实执行一次本机 + R2 备份，并在隔离目录完成恢复验证。
- 模拟一次新版本健康检查失败，确认自动回到 v0.5.1，数据库和 Hermes 文件保持完整。
- 轮换当前生产环境的管理员密码、会话密钥、CRM 令牌和其他长期令牌。
- 私有 GitHub 仓库、GHCR 发布和 PR/CI 流程已经启用；v0.6.2 起公开跟踪文件不再保存真实基础设施参数。

## 部署参数模板

本节只保留不可直接用于真实服务器的示例值。真实值只存在服务器私密配置和 GitHub Actions Secrets 中。

- SSH：`YOUR_SSH_USER@YOUR_SERVER_IP`，密码只在 SSH 提示时由操作人输入。
- Cloudflare 域名区域：`example.com`；保单系统使用 `review.example.com`。
- `www.example.com` 不需要修改。
- Hermes 系统 Caddy 已占用公网 80，禁止停用或修改；保单系统使用公网 443 和本机 `127.0.0.1:18080`。
- Hermes 客户目录：`/srv/hermes/customers`。
- 生产 Compose 命令统一使用：`sudo docker compose --env-file .env.production ...`。

## 恢复工作方式

重新打开同一个 Codex 任务后发送“继续实施”。先读取本文件和 Git 状态，再继续未完成验收；不要重新生成或覆盖 `.env.production`，也不要把真实客户文件加入 Git。
