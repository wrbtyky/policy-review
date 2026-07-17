# 衡见 · 保单检视

移动端优先的保单 PDF 解析、人工校验与报告系统。基础流程完全不依赖 AI；AI 深度解读和问答是默认关闭的可选增值能力。

## 当前可用能力

- 带密码的中国银保信保单检视 PDF 解析
- 扫描型 PDF 中文 OCR（容器版内置 Tesseract `chi_sim`）
- 多 PDF 任务结构与保单号去重
- 概览、保单、保障责任和未来一年缴费提取
- 概览与明细勾稽、异常进入人工复核
- 客户、检视、AI 会话、Hermes 映射和审计数据模型
- 上传、解锁、进度、草稿修改、问题关闭、人工确认和删除 API
- 上传前三项强制声明及 API 二次校验，未确认时不能上传
- 结构化客户资料最长保留 7 天，到期由 Worker 级联删除
- PDF、1600px 长图、密码加密离线 HTML 三种导出
- 六大险种结构、家庭成员矩阵、12 个月缴费计划和分类 Excel 式保单明细
- 不依赖 AI 的家庭保障状况梳理、家庭保障亮点、家庭保险资产配置推荐、低利率时代说明和保障优化建议
- 解析完成后在手机/iPad 网页内直接查看四视角全景报告，无需先导出或使用电脑
- 单营销员登录、可选 TOTP、顾问信息与微信二维码配置
- React/Vite 移动端 PWA，已验证 390px 手机与 768px iPad
- 默认关闭的 Hermes 客户候选、人工关联、幂等同步与撤回接口
- 已审核保单可写入同名客户目录的 `保单检视.md`，并同步完整内容到 Nowledge Mem；不包含 AI 解读
- Docker Compose 独立部署骨架、Alembic 数据库迁移与临时文件/七天留存清理 Worker
- AI 功能开关与权益边界，默认关闭
- 签名 AI 授权 Key、首次绑定登录账号、Hermes `gpt-5.6-sol` 草稿生成、人工编辑确认和报告落稿
- Hermes CRM 按姓名搜索候选、同名人工核对、客户关联及审核快照幂等追加

## 本地开发

```powershell
Copy-Item .env.example .env
uv sync --extra dev
$env:PYTHONPATH="apps/api"
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

另开终端：

```powershell
Set-Location apps/web
npm install
npm run dev
```

本地默认 `APP_AUTH_DISABLED=true`。生产环境必须关闭该选项，并设置强随机 `APP_SESSION_SECRET`、管理员密码和 TOTP Secret。

## 私密样本回归

真实 PDF 和密码不得加入仓库。通过环境变量运行：

```powershell
$env:POLICY_REVIEW_SAMPLE_PDF="D:\path\to\report.pdf"
$env:POLICY_REVIEW_SAMPLE_PASSWORD="仅在当前终端设置"
uv run pytest tests/test_parser.py
```

## AI 边界

- `APP_AI_FEATURE_ENABLED=false` 时，上传、解析、校验、归档和导出均可正常工作。
- 开启 AI 还需要 `OPENAI_SUPPORTED_REGION_CONFIRMED=true`、服务端 API Key 和对应 entitlement。
- `OPENAI_ZDR_APPROVED=false` 时不得发送完整 PDF，只允许发送去标识化结构化数据。
- 产品匹配首版不开放；必须先接入正式、可追溯的产品库。

## 当前开发状态

详见 [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)。

## 部署与集成

- [独立服务器版新手逐步部署、备份与恢复](docs/DEPLOYMENT_ZH.md)
- [v0.3.0 五个分析模块傻瓜式升级说明](docs/HOTFIX_0.3.0_ZH.md)
- [v0.4.0 AI 授权与 Hermes 对接傻瓜式升级说明](docs/HOTFIX_0.4.0_ZH.md)
- [v0.4.1 Hermes AI 返回结构兼容修复](docs/HOTFIX_0.4.1_ZH.md)
- [v0.4.2 AI 解读报告排版修复](docs/HOTFIX_0.4.2_ZH.md)
- [v0.5.0 Hermes 客户资料与 Nowledge Mem 傻瓜式升级说明](docs/HOTFIX_0.5.0_ZH.md)
- [v0.5.1 Nowledge Mem 超时后台同步修复](docs/HOTFIX_0.5.1_ZH.md)
- [Hermes 第二阶段集成契约](docs/HERMES_INTEGRATION_ZH.md)

生产部署复制 `.env.production.example` 为 `.env.production`。程序会拒绝使用开发默认密码、短会话密钥、关闭认证或非 HTTPS 来源启动生产环境。
