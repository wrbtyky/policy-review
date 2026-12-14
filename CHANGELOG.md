# 更新日志（CHANGELOG）

历史热修与早期版本记录已归档至 `docs/history/`。当前运行状态与验收门禁以 [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) 为准。

## v0.8.0 — 平台迁移、Cloudflare Tunnel 与运维底座
- 发布流水线升级为 `linux/amd64` + `linux/arm64` 双架构镜像，并新增独立精简 `Dockerfile.bridge`。
- 新增 `docker-compose.tunnel.yml`、`Caddyfile.tunnel` 和 `.env.tunnel.example`，支持 Mac mini Linux VM 零公网端口 Cloudflare Tunnel 接入。
- `Caddyfile` 细分上传接口（210MB）与常规 JSON API（2MB）请求体上限，并开启脱敏结构化访问日志。
- 新增 Telegram 健康/磁盘/证书监控脚本（`ops/monitoring/check_health_telegram.py`）、备份报活脚本（`ops/backup/notify_deadman.sh`）与 Mac mini 迁移演练手册（`docs/MAC_MINI_MIGRATION_ZH.md`）。
- Dependabot 按生态分组小版本更新，忽略大版本自动刷 PR；补齐 `.dockerignore` 并归档历史热修文档至 `docs/history/`。

## v0.7.0 — 统一设计体系、微信摘要长图与 UX 升级
- 建立 `design/tokens.json` 唯一设计变量源，统一 App 与 PDF/长图/HTML 品牌（衡见 · 独立保单检视）及 Ink `#1F3553` + Brass `#B08A3E` + Paper `#F6F4EF` 配色，全部险种表头对比度达到 WCAG AA（≥ 4.5:1）。
- 新增 **微信摘要长图（1080px · 3 屏速览）** 导出；统一三种导出核心指标（5 项 KPI）与章节结构。
- 前端新增四步流程条、底部浮动提示 Toast、可扫描要点式同意书、草稿预览折叠、移动端底部快捷操作栏与 PNG PWA 图标（180/192/512/maskable）。
- 后端抽离 `tenancy.py`、新增数据库索引与持久化登录限流表（迁移 `0005_indexes_rate_limits`），消除管理员账号列表 N+1 查询。

## v0.6.7 — 安全加固、已缴清口径与文案合规
- 删除含 URL 客户姓名的旧 GET 候选接口；堵住 PATCH 伪造 `premium_reconciliation` 漏洞；加固外部 ID 校验与同步/删除容错。
- 登出立即服务端吊销会话；`APP_AUTH_DISABLED` 默认 fail-closed（`False`）；离线 HTML 统一 8 位密码与 600k PBKDF2 迭代。
- 支持已缴清保单“确认无未来一年待缴”口径；补齐 PDF 魔数/页数/并发限制、多报告合并修正、AI 子串姓名去标识与 Mac 字体/测试兼容。
- 全面清理客户报告中的合规冲突词（“资产配置推荐”“保障优化建议”“P0”）与开发用语，保留“利率变化与长期资金安排”科普说明，并新增自动化合规词守护测试。

## v0.6.0 – v0.6.6 — 多账号隔离、第一阶段事实可信与异地恢复演练
- 历史详单见 `docs/history/` 与 `docs/PHASE1_TRUSTED_REVIEW.md`。
