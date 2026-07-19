# Hermes 模型与客户管理系统集成契约

独立版默认关闭所有 Hermes 写入。示例客户主档使用 `/srv/hermes/customers`；v0.6.3 通过独立文件桥接服务访问部署时配置的真实目录，不访问或修改任何 CRM 数据库。

多账号版本采用“一个账号、一个显式连接”。旧管理员可继续使用服务器已有的 `default` 连接；测试账号默认没有连接。外部 Hermes 必须先在服务器配置中定义连接名称，再由管理员一对一分配。未绑定账号不会显示导入区，也绝不回退到管理员连接。

## 适配边界

- `CustomerRepository.searchCandidates/getCustomer`
- `ReviewRepository.appendReview/getSyncStatus/withdrawReview`
- 当前版本继续使用保单检视本地登录；Hermes 单点登录属于后续扩展，尚未启用。
- 模型能力通过 `HERMES_MODEL_GATEWAY_URL` 接入 Hermes 内部的 OpenAI 兼容接口；模型固定为 `gpt-5.6-sol`、`reasoning=medium`。
- 原 PDF、PDF 密码和页面图片不发送给 Hermes 模型，只发送去标识化结构化审核快照。
- AI 输出只保存为草稿，必须由当前登录用户编辑并确认后才进入正式报告。
- 客户资料同步只写入人工选定的现有客户目录，生成 `保单检视.md`，并用受控标记块在 `基本信息.md` 中加入读取链接。
- 完整、已审核且不含 AI 的保单检视正文同时幂等写入 Nowledge Mem，客户目录仍是事实主档。

本服务预留的版本化接口：

- `POST /api/v1/integrations/customer-candidates`（姓名放在 JSON 请求体，不进入 URL 日志）
- `GET /api/v1/integrations/reviews/{id}/link`
- `POST /api/v1/integrations/customer-links`
- `POST /api/v1/integrations/reviews/{id}/sync`
- `GET /api/v1/integrations/reviews/{id}/status`
- `DELETE /api/v1/integrations/reviews/{id}/sync`

## 匹配与确认

姓名只用于列出候选人。证件后四位、姓名加手机号后四位、姓名加出生日期可形成强匹配证据；无论候选人多少，PWA 都要求营销员点击“确认是此客户”。出现重名时同时展示手机号后四位、出生日期和证件后四位，系统不会自动建档或仅凭同名静默写入。

## 写入与幂等

同步只接受已人工确认且已有 `snapshot_id` 的审核。`snapshot_id` 同时作为幂等键；重复提交同一快照直接返回原同步记录。客户文件、Nowledge 和撤回分别显示状态；总状态为 `pending / syncing / synced / needs_attention / withdrawn`。连接失败不会留下半写文件，可安全重试。

每个客户目录会获得不可变外部 ID；重命名文件夹不会破坏已有关联，复制目录造成 ID 冲突时则拒绝模糊写入。Bridge 使用客户级锁、临时文件和原子替换，拒绝覆盖不带受控标记的人工 `保单检视.md`。

`HermesConnector` 按 `/api/insurance-review/v1` 契约调用桥接服务。管理员默认桥接仍只监听 Docker 私有网桥；外部账号连接则必须使用服务器可访问的独立 HTTPS Bridge。两种方式都使用各自的 CRM 服务令牌，不接触 Hermes Agent 的模型服务令牌。具体步骤见 [v0.6.3 升级与朋友测试](UPGRADE_0.6.3_ZH.md)。

## AI 授权边界

- `APP_AI_LICENSE_SECRET` 只保存在服务器，用于签发和校验 Key。
- v0.6.3 只允许管理员账号激活 AI Key；测试账号默认不显示 AI 工作区。
- Key 可在签发时预绑定管理员用户名，也可在第一次使用时绑定当前管理员账号。
- 激活时再次验证当前登录密码，但不把密码写入数据库、日志或授权记录。
- 授权过期后不能重新生成、编辑或确认 AI 草稿；已经人工确认的历史解读仍随审核快照保留，并按七天规则删除。
