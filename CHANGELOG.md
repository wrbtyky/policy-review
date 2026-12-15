# 更新日志（CHANGELOG）

历史热修与早期版本记录已归档至 `docs/history/`。当前运行状态与验收门禁以 [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) 为准。

## v1.0.1 — 依赖安全修复与多架构前端构建加速
- **供应链安全修复**：升级 Python 依赖（`certifi` 2026.11.20、`cryptography` 51.0.1、`Pillow` 13.0.0、`pypdf` 6.21.4）与前端依赖（`vite` 8.4.3、`vitest` 4.1.12、`@vitejs/plugin-react` 6.3.1 及传递依赖），清零 Trivy 高危/严重漏洞。
- **多架构 Release 加速**：`apps/web/Dockerfile` 构建阶段切换为 `--platform=$BUILDPLATFORM` 原生编译静态资源，避免 `linux/arm64` QEMU 模拟编译卡死。

## v1.0.0 — 长期服务闭环与条款核对工作台
- **关键时点追踪闭环**（`deadlines.py` + `policy_deadlines`）：确定性提取续保/满期、月度应交、60 天宽限期与团险到期提醒；严格执行 `待提醒 → 已通知 → 客户已确认 → 已办妥` 闭环，标记“已办妥”必须填写办理凭证（落实“已通知不等于已办妥”）。
- **家庭档案增量对比**（`review_diff.py`）：同一客户多次检视自动对比新增、未见及字段变动保单与核心金额差值。
- **团险衔接视图**：自动识别团体保单并输出到期倒计时与医疗险转换/续保核对清单。
- **条款原文对照库**（`clause_references`）：按合同条款编号分别登记并核验保障范围、病房标准与除外责任，严格区分版本，未核对条目显式标记“需核对合同原文”。
- 数据库迁移升级至 `0006_service_loop_v1`，全部新接口强制租户隔离（跨账号返回 `404`）并在账号/客户删除时级联清理。
- **如实边界**：软件工程、设计体验、运维底座与合成测试已达 v1.0.0；第一阶段“未参与开发真实 PDF 样本 + 保险实务人员独立复核签字”仍待用户提供材料后补齐。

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
