# 私密真实报告回归测试

GitHub CI 只使用不含真实客户资料的合成测试。真实 58 页 PDF、密码和期望值文件只保存在操作者自己的电脑，不进入 Git。

先从原始页面独立标注，不以解析器输出作为标准答案。可运行 `uv run python scripts/private_blind_review.py "原PDF路径"` 生成本机盲审包；密码隐藏输入，空白表与全部原始页只存于已忽略的本机目录。该包未加密，须按客户敏感材料保管；它不是自动验收结果。人工双重复核及留出样本资格见 [第一阶段验收方法](PHASE1_TRUSTED_REVIEW.md#私密验收方法)。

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
$env:POLICY_REVIEW_SAMPLE_EXPECTATIONS='D:\保单检视\tests\private\expectations.json'
$env:TEMP='D:\保单检视\tmp\pytest-temp'
$env:TMP=$env:TEMP
$securePassword = Read-Host '请输入 PDF 密码（隐藏输入）' -AsSecureString
$passwordPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
try {
  $env:POLICY_REVIEW_SAMPLE_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordPointer)
  uv run pytest -q tests/test_parser.py::test_real_report_regression
} finally {
  Remove-Item Env:POLICY_REVIEW_SAMPLE_PASSWORD -ErrorAction SilentlyContinue
  Remove-Item Env:POLICY_REVIEW_SAMPLE_PDF -ErrorAction SilentlyContinue
  Remove-Item Env:POLICY_REVIEW_SAMPLE_EXPECTATIONS -ErrorAction SilentlyContinue
  [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPointer)
  $securePassword.Dispose()
}
```

不要把明文密码写进 PowerShell 命令、脚本或聊天，否则可能进入命令历史。上述方式仅为运行测试临时向子进程传递密码，结束后移除环境变量；不代表同账号进程或系统管理员无法读取运行中的内存。测试代码不打印密码，也不把 PDF 复制进 Git；真实期望值与报告不得进入 CI。
