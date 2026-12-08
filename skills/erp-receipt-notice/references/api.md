# 成凯电子 Alpha ERP 收款接口

适用站点 `https://chengkai.alperp.cn`。鉴权样本来自登录后的 `POST /api/browser/login?action=CheckPageIdentity`。直接 HTTPS 调用验证使用 `Cookie` 中的 `erp_token`、`X-Alpha-Page-Identity`、`X-Requested-With` 和站内 `Referer`。脚本不跟随重定向。服务器提示重新认证时，让用户在专用 Chrome 走正常登录流程并重新发起。

| 工作 | 请求 | 验证情况 |
| --- | --- | --- |
| 查询应收 | `POST /api/pay/yingshou/list`，表单 `searchData[PENO]` 或 `searchData[CompanyName]`，按 `pageindex` 取全 | 已用登录校验请求的头在浏览器外收到预期出货单 |
| 查询账户 | `GET /api/pay/bank/select` | 已直连确认 `微信(25.08.12)` 和 `支付宝(25.08.12)`，保存 `BankID` 来自账户结果的 `BillID` |
| 生成草稿数据 | `POST /api/sale/chuhuodan/view-build-xsshoukuantz`，传 ERP 出货记录 ID | 浏览器已返回主表和明细数组，保留来源和客户 ID |
| 上传草稿附件 | `POST /api/uploader/attachments`，`BillPage=XSShouKuanTZ`、`PENO=<草稿申请单号>`、`BillID=0`，multipart `file` | 上传器代码和录像确认上传在保存之前，首笔真实凭证已验证上传并关联 |
| 保存通知单 | `POST /api/renshi/xsshoukuantz/operations?action=Save&BillID=0`，表单 `TopData[...]`、JSON `DetailData`、`DetailData2`、`BillData[images]` | 保存字段经离线抓包核对，首笔真实提交通过已保存通知单详情回查确认 |
| 回查附件 | `POST /api/comm/attachments?action=init_Bill_Files`，用通知单 ID 和单号 | 首笔真实提交已使用保存后的通知单 ID 回查到服务器文件名 |

上传器把服务器返回的文件名加 `$` 传给 `BillData[images]`，并记录草稿的 `PENO` 至 `TopData[_DraftFilePENOs]`。保存响应提供正数 `BillID` 时直接回查附件。遇到业务提示或中断时，先按申请单号只读查找已保存的通知单，再核对明细来源、金额、账户和客户，取得同一张通知单 ID 后回查附件。收款日期写入 `TopData[PEDate]`。根目录使用北京时间提交当天，有效的直属 YYYYMMDD 目录提供日历日期，时分秒沿用填写时的北京时间。归档前回查通知单详情的 `PEDate` 和实际附件，两者核对成功后移走原图。无法确认时保留原图和恢复记录。
