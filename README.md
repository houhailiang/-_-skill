# 收款通知上传

Codex Skill，通过图片凭证匹配成凯电子 Alpha ERP 应收款，按红章选择微信或支付宝账户，再通过 API 上传附件并新增收款通知单。

## 在新设备上安装

把下面这句话发到 Codex 对话即可。

> 请从 https://github.com/houhailiang/-_-skill/tree/main/skills/erp-receipt-notice 安装「收款通知上传」Skill，并用它的 `scripts/setup_runtime.py` 装好依赖。完成后只做本地扫描验证。

Codex 使用内置的 `skill-installer`，把 `skills/erp-receipt-notice` 安装到当前账号的个人技能目录，再运行 `scripts/setup_runtime.py`。本地需要 Python 3.11 或更新版，实际处理凭证时还需要 Google Chrome。安装和扫描阶段无需登录 ERP。

安装后的显示名是 **收款通知上传**，调用名是 `$erp-receipt-notice`。如果技能列表未刷新，重新打开 Codex 即可看到。

## 使用

在收款资料所在的项目目录开启 Codex，把图片放进 `未收款`。发送「用 `$erp-receipt-notice` 核对未收款图片」可以试跑。确认匹配结果后，发送「提交这笔」或明确指定要提交的图片。脚本第一次处理时会打开专用 Chrome，按 ERP 正常流程登录后再通过接口处理。

根目录的图片按提交当天填写收款日期。直属日期文件夹如 `未收款/20261207/凭证.jpg`，收款日期填 2026-12-07，归档也保留 `20261207` 这一层。日期无效的图片留在原处待核对。

保存并回查收款日期和附件后，图片移入 `已收款`。无法识别的图片移入 `未识别`。日志放在项目的 `日志` 目录，每次运行保留当天及前两天。业务图片、日志和 ERP 会话均存放在使用设备上。
