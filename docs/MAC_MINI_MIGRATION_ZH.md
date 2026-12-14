# Mac mini 迁移与 Cloudflare Tunnel 运维手册（v0.8+）

本文档说明如何将“衡见 · 独立保单检视”从单机云主机平滑迁移到 **Mac mini（Linux VM + Cloudflare Tunnel）**，并建立可验证的每日备份、密钥离线保管和告警闭环。

## 一、推荐底座：Mac mini + OrbStack / Colima Linux VM

- 为什么用 Linux VM 而不是直接在 macOS 跑宿主机脚本：
  - 现有备份脚本、部署脚本、`flock` 文件锁、`systemd` 定时器均基于 Linux，放入 OrbStack/Colima Ubuntu VM 可直接复用，零改写。
  - v0.8.0 起发布流水线构建 `linux/amd64` + `linux/arm64` 双架构镜像，Apple Silicon 原生运行 OCR 与 ReportLab，无模拟层损耗。
  - `docker-compose.tunnel.yml` 把 `hermes-bridge` 拆成精简独立镜像（`Dockerfile.bridge`）并运行在内部 Docker 网络，不再依赖 `network_mode: host`。

## 二、Cloudflare Tunnel 接入（零公网端口暴露）

1. 在 Cloudflare Zero Trust → Networks → Tunnels 创建 Tunnel（例如 `policy-review-macmini`），取得一次性 Tunnel Token。
2. 将 Token 写入宿主机/VM 仅 root 可读的密钥文件（`chmod 600`），不要直接写进 `.env` 明文或 Git：
   ```bash
   sudo install -d -m 700 /etc/policy-review/secrets
   sudo tee /etc/policy-review/secrets/cloudflare_tunnel_token >/dev/null
   sudo chmod 600 /etc/policy-review/secrets/cloudflare_tunnel_token
   ```
3. 在 Cloudflare Tunnel Public Hostname 中添加路由：
   - Hostname：`你的业务域名`
   - Service：`http://caddy:8088`
4. 启动叠加编排（Caddy 仅监听内部 `:8088`，公网 80/443 全部关闭）：
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.tunnel.yml --env-file .env.production up -d
   ```

## 三、全新主机 R2 恢复演练（退役旧云主机前必做）

> [!IMPORTANT]
> **必须只用 R2 仓库 + 离线保管的 restic 密钥**完成一次全新主机恢复，确认业务数据与登录可用后，才能停止腾讯云旧实例。

1. 将 restic 解密密码与 R2 访问凭据离线备份至**密码管理器 + 纸质副本**两处。
2. 在新 Linux VM 中准备 `/etc/policy-review/backup.env`（仅填写新主机的 R2 凭据和解密密钥路径）。
3. 从 R2 拉取最新快照并恢复 PostgreSQL、配置和归档目录，运行 `alembic upgrade head`（绝不回退到缺少租户隔离的 v0.6.2）。
4. 使用合成账号验证：登录、上传合成 PDF、校验确认、导出 PDF/速览图/HTML、跨账号 404。

## 四、每日自动备份与告警策略

- **频率**：每日凌晨 03:00 执行加密备份到本机 SSD + Cloudflare R2。
- **保留策略**：保留最近 7 个日快照、4 个周快照、3 个月快照（仅在两端校验均通过后按策略清理）。
- **月度校验**：每月自动在隔离容器恢复一次并核对表摘要。
- **Dead-man 监控**：备份完成后执行 `ops/backup/notify_deadman.sh` 向 healthchecks.io 报活；若超时未报活或失败，自动推送 Telegram。
- **服务健康与磁盘监控**：每 10 分钟运行 `ops/monitoring/check_health_telegram.py`，检查 `/api/health/ready`、磁盘剩余空间和证书有效期，异常直推 Telegram。

## 五、密钥轮换清单（切到新主机并验证稳定后执行）

1. 核对并轮换本机遗留终端记录文件中的所有明文密钥（数据库密码、Session Secret、TOTP、CRM Token 等）。
2. 更新 `.env.production` 并重启服务（现有会话会自动失效，所有用户需重新登录）。
3. 确认线上正常后，彻底删除本机遗留的明文文本文件，并清理开发机上的临时客户 PDF。
