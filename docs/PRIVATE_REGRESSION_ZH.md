# 私密真实报告回归测试

GitHub CI 只使用不含真实客户资料的合成测试。真实 58 页 PDF、密码和期望值文件只保存在操作者自己的电脑，不进入 Git。

## 1. 准备忽略跟踪的目录

在 Windows PowerShell 的项目目录执行：

```powershell
New-Item -ItemType Directory -Force tests/private
Copy-Item tests/private_expectations.example.json tests/private/expectations.json
```

`tests/private/` 已在 `.gitignore` 中排除。

## 2. 填写真实期望值

用记事本打开 `tests/private/expectations.json`，只在本机填写已经人工核对的汇总和抽样保单。不要把该文件发群或上传 GitHub。

## 3. 临时设置路径和密码

```powershell
$env:POLICY_REVIEW_SAMPLE_PDF='D:\你的私密报告.pdf'
$env:POLICY_REVIEW_SAMPLE_PASSWORD='只在当前窗口填写PDF密码'
$env:POLICY_REVIEW_SAMPLE_EXPECTATIONS='D:\保单检视\tests\private\expectations.json'
$env:TEMP='D:\保单检视\tmp\pytest-temp'
$env:TMP=$env:TEMP
uv run pytest -q tests/test_parser.py::test_real_report_regression
```

密码只存在当前 PowerShell 进程环境中。测试结束后立即执行：

```powershell
Remove-Item Env:POLICY_REVIEW_SAMPLE_PASSWORD
Remove-Item Env:POLICY_REVIEW_SAMPLE_PDF
Remove-Item Env:POLICY_REVIEW_SAMPLE_EXPECTATIONS
```

测试代码不会打印密码，也不会把 PDF 复制进项目或 Git。
