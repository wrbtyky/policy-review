# v0.6.1 发布说明

v0.6.1 是 v0.6 系列的首个正式镜像发布版本。此前的 `v0.6.0` 标签在版本校验阶段因 Shell 引号错误中止，未登录 GHCR、未构建或上传镜像，也未创建 GitHub Release。

本版本继续包含 v0.6.0 已完成的安全、运维和可靠性升级，并额外完成：

- 修复 Release 工作流版本校验命令；
- 为正式发布测试安装 ReportLab 兼容的中文字体；
- 统一 API、Web、Compose、环境模板和部署文档版本号；
- 保留 `v0.6.0` 失败标签作为不可修改的审计记录。

正式镜像以 GitHub Release 附件 `release-manifest.json` 中的 digest 为准，不使用浮动的 `latest` 标签部署。
