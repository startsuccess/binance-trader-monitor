# 币安合约交易员雷达与实盘提醒（Gmail）

本仓库用于**只读监控**币安公开合约带单榜与交易员操作记录，并通过 Gmail SMTP 发送邮件。它不跟单、不下单、不撤单，也不需要币安 API Key。

## 当前部署状态

- 自动发现币安公开合约带单榜：180天、365天两个周期；每个周期分别抓取 ROI 与 PNL 排名前 10 的公开项目，合并去重。
- 自动跟踪榜单入选者的公开操作记录；不需要手动填写每个项目 ID。
- `traders.json` 仍可额外添加手动关注对象；其中原来的风雨欲来ovo 占位配置保持禁用，直到获得并验证真实项目 ID。
- Gmail 通知代码与 GitHub Actions 工作流已接入；必须配置 GitHub Actions Secrets 才能发送邮件。
- GitHub Actions 定时任务：每 5 分钟运行一次（GitHub 计划任务可能延迟；币安排行榜本身也不是逐秒刷新）。
- 默认榜单规则：180D/365D × ROI/PNL × Top 10；合并后最多约 40 位候选，重复项目只监控一次。可在 Actions 环境变量中调整 `RANK_TOP_N`（1–20）。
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

## 自动排行榜发现

程序每次运行会调用币安公开榜单接口：

`POST /bapi/futures/v1/friendly/future/copy-trade/home-page/query-list`

分别请求 `timeRange=180D` / `365D` 与 `dataType=ROI` / `PNL`，`portfolioType=PUBLIC`、按降序取前 10 名，按 `leadPortfolioId` 去重。币安榜单接口字段或枚举如有调整，扫描会在日志中报错，不会凭空生成交易员。

> 排名靠前不代表风险低。ROI 容易受高杠杆和小本金影响，PNL 又受资金规模影响；本监控是提醒雷达，不是自动投资筛选结论。

## 手动添加交易员

编辑根目录 `traders.json`。若要额外关注风雨欲来ovo，只有拿到币安公开接口返回的真实 `leadPortfolioId`，并且返回昵称严格等于“风雨欲来ovo”后，才把占位值替换成实际 ID 并启用：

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
2. 在 Actions 页面运行 `test_notification`，确认 Gmail 收件成功。
3. 启用 `Monitor public operation records` 工作流。
4. 查看 Actions 日志，确认排行榜扫描成功，并对新发现的交易员建立首次基准。
5. 后续每 5 分钟轮询；新公开操作记录将发送 Gmail 邮件。首次建立基准时不会把历史记录当作新交易通知。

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
