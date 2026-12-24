# 收款通知上传

Codex Skill，通过图片凭证匹配成凯电子 Alpha ERP 应收款，按红章选择微信或支付宝账户，再通过 API 上传附件并新增收款通知单。

## 在新设备上安装

把下面这句话发到 Codex 对话即可。

> 请从 https://github.com/houhailiang/-_-skill/tree/main/skills/erp-receipt-notice 安装「收款通知上传」Skill，并用它的 `scripts/setup_runtime.py` 装好依赖。完成后只做本地扫描验证。

Codex 使用内置的 `skill-installer`，把 `skills/erp-receipt-notice` 安装到当前账号的个人技能目录，再运行 `scripts/setup_runtime.py`。本地需要 Python 3.11 或更新版，浏览器备用登录需要 Google Chrome。安装和扫描阶段无需登录 ERP。

安装后的显示名是 **收款通知上传**，调用名是 `$erp-receipt-notice`。如果技能列表未刷新，重新打开 Codex 即可看到。

## 使用

在收款资料所在的项目目录开启 Codex，把图片放进 `未收款`。发送「用 `$erp-receipt-notice` 核对未收款图片」可以试跑。确认匹配结果后，发送「提交这笔」或明确指定要提交的图片。脚本先校验缓存登录态，仍有效就直接调用接口。无有效会话时先尝试已配置账号，未配置、失败或要求短信和设备验证时再打开专用 Chrome。

### 本机登录设置

在 Windows PowerShell 运行以下命令，按提示输入账号和密码，密码不回显。与 [小递闪送技能](https://github.com/houhailiang/xiaodiss_alpha) 共享阿尔法账号和缓存，只需配置一次。

```powershell
python "$HOME\.codex\skills\erp-receipt-notice\scripts\vault.py" alpha set
```

也可设置环境变量 `ALPHA_USERNAME` 和 `ALPHA_PASSWORD`，优先于本机配置。Windows 用当前用户的 DPAPI 加密，其他系统在用户状态目录用 0600 文件明文保存。把 `set` 换为 `logout` 清除技能缓存，换为 `forget` 同时清除保存的密码。不会注销浏览器或清理环境变量。

### 收款日期和归档

根目录的图片按提交当天填写收款日期。直属日期文件夹如 `未收款/20261207/凭证.jpg`，收款日期填 2026-12-07，归档也保留 `20261207` 这一层。日期无效的图片留在原处待核对。

保存并回查收款日期和附件后，图片移入 `已收款`。无法识别的图片移入 `未识别`。日志放在项目的 `日志` 目录，正式提交时保留当天及前两天，扫描和预览不清理日志。业务图片、日志和 ERP 会话均存放在使用设备上。
