# 风雨欲来ovo 币安公开合约实盘监控（Gmail）

本仓库用于**只读监控**币安公开合约带单操作记录，并通过 Gmail SMTP 发送邮件。它不跟单、不下单、不撤单，也不需要币安 API Key。

## 当前部署状态

- 监控目标昵称已设置为：风雨欲来ovo
- 币安项目 ID：**尚未验证**。当前配置中的 `0` 是禁用占位值，不是实际 ID。
- 目标监控默认关闭，直到通过币安公开接口确认项目 ID 与昵称匹配。
- Gmail 通知代码与 GitHub Actions 工作流已接入；必须配置 GitHub Actions Secrets 才能发送邮件。
- GitHub Actions 定时任务：每 5 分钟运行一次（GitHub 计划任务可能延迟，不是实时推送）。
- 首次成功读取会建立基准，不会把旧记录当成新交易通知。

## 配置 Gmail Secrets

在 GitHub 仓库进入 Settings → Secrets and variables → Actions → New repository secret，分别创建：

| Secret | 值 |
|---|---|
| `GMAIL_USER` | 发件 Gmail 地址 |
| `GMAIL_APP_PASSWORD` | Google 两步验证后生成的应用专用密码（不是 Gmail 登录密码） |
| `GMAIL_TO` | 接收提醒的邮箱地址 |

应用专用密码入口：https://myaccount.google.com/apppasswords

不要把密码写入代码、`.env` 或公开 issue，也不要把应用专用密码发给任何人。

## 启用交易员

编辑根目录 `traders.json`。只有拿到币安公开接口返回的真实 `leadPortfolioId`，并且返回昵称严格等于“风雨欲来ovo”后，才把占位值替换成实际 ID 并启用：

```json
[
  {
    "nickname": "风雨欲来ovo",
    "portfolio_id": "币安接口核实后的数字项目ID",
    "enabled": true
  }
]
```

不要把二维码短链中的随机字符串当成 Portfolio ID。币安二维码短链 `dplkd5950f673b0044229b33938ba681717d` 不是已验证的数字项目 ID。若接口暂时不可读，保持禁用，不要猜测。

## 启用步骤

1. 配置上述三个 Gmail Secrets。
2. 验证并填写真实项目 ID。
3. 将 `enabled` 改为 `true`。
4. 在 Actions 页面运行工作流，检查日志是否显示首次基准建立。
5. 后续 GitHub Actions 每 5 分钟轮询一次；新记录将发送 Gmail 邮件。

也可以在 Actions → Monitor public operation records → Run workflow 勾选 `test_notification`，单独发送 Gmail 测试邮件。测试邮件只验证 SMTP 凭据，不代表币安接口已验证。

## 监控数据与识别边界

数据来源为币安网页公开只读接口：

```
POST /bapi/futures/v1/friendly/future/copy-trade/lead-portfolio/order-history
```

程序读取项目详情并核对返回的项目 ID；昵称也会与配置值比较。数据接口可能随币安网页调整而变化，公开数据不保证实时或持续可用。

识别规则：
- BUY + LONG：开多
- SELL + SHORT：开空
- SELL + LONG：平多
- BUY + SHORT：平空
- positionSide=BOTH：仅报告做多/做空方向，不猜测开仓或平仓，因为公开记录没有足够字段确认。

邮件包含交易员、交易对、方向、成交价格/数量/名义价值、订单类型、记录中的盈亏字段、操作时间和项目 ID。接口字段的含义依币安公开数据为准，不能将未实现盈亏误认为已实现盈亏。

## 状态、去重和可靠性

每个项目使用独立状态文件，保存已见交易指纹与待发送事件。先保存待发事件再发邮件；发送成功后标记 Gmail 已送达，避免重复邮件。邮件发送失败时，下轮重试。公开接口缺失、返回 null 或格式异常时，不生成虚假交易提醒。

## 本地检查

```bash
PYTHONPATH=src python -m yingcapital_monitor --check-api
python -m unittest discover -s tests -v
```

当前未配置 Gmail Secrets、未验证 Portfolio ID 时，系统不会启动目标监控，也不会声称已经发送测试邮件。
