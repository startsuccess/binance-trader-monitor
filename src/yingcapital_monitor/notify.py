from __future__ import annotations

import smtplib
from dataclasses import replace
from decimal import Decimal
from datetime import datetime, timezone
from email.message import EmailMessage
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import Settings
from .models import ACTION_LABELS, TradeEvent, decimal_text


def _format_order_time(milliseconds: int, timezone_name: str) -> str:
    try:
        selected_timezone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        selected_timezone = timezone.utc
    value = datetime.fromtimestamp(milliseconds / 1000, tz=timezone.utc)
    return value.astimezone(selected_timezone).isoformat(timespec="seconds")


def render_event(event: TradeEvent, settings: Settings) -> tuple[str, str]:
    action = ACTION_LABELS[event.action]
    if event.action in {"BUY_DIRECTION", "SELL_DIRECTION"}:
        operation_text = f"{action}（开平待确认）"
    elif event.action == "DIRECTION_UNCONFIRMED":
        side_label = "买入" if event.side == "BUY" else "卖出"
        possibilities = "开多或平空" if event.side == "BUY" else "开空或平多"
        operation_text = (
            f"{action}（{side_label}；公开记录无法确认{possibilities}）"
        )
    else:
        direction = "多" if event.action.endswith("LONG") else "空"
        operation_text = f"{action}（{direction}）"
    quote_asset = event.quote_asset or "USDT"
    notional_value = event.executed_qty * event.avg_price
    subject = f"【币安实盘提醒】{settings.trader_name} · {event.symbol} · {action}"
    body = "\n".join([
        f"交易员：{settings.trader_name}",
        f"交易对：{event.symbol}",
        f"操作方向：{operation_text}",
        f"成交价格：{decimal_text(event.avg_price)} {quote_asset}",
        f"成交数量：{decimal_text(event.executed_qty)}",
        f"成交价值：{decimal_text(notional_value)} {quote_asset}",
        f"订单类型：{event.order_type}",
        f"已实现盈亏：{decimal_text(event.total_pnl)} {quote_asset}",
        f"操作时间：{_format_order_time(event.operation_time, settings.timezone)}",
        f"项目 ID：{settings.portfolio_id}",
        "数据源：币安网页公开最新操作记录（只读）",
        "",
        "注意：公开记录不保证零延迟；单向持仓模式可能无法判断开仓/平仓。",
    ])
    return subject, body


class GmailNotifier:
    def __init__(self, settings: Settings, *, timeout: float = 20) -> None:
        self.settings = settings
        self.timeout = timeout

    def send_gmail_batch(self, events: list[TradeEvent]) -> None:
        if not events:
            return
        # 同一交易员在同一轮对同一合约、同一方向的分批成交合并展示，
        # 避免把分批建仓误当成多次独立信号；原始成交数量仍计入汇总。
        grouped: dict[tuple[str, str, str, str, str], list[TradeEvent]] = {}
        for event in events:
            key = (
                event.symbol, event.action, event.side,
                event.position_side, event.order_type,
            )
            grouped.setdefault(key, []).append(event)

        compacted: list[TradeEvent] = []
        for batch in grouped.values():
            if len(batch) == 1:
                compacted.append(batch[0])
                continue
            quantity = sum((item.executed_qty for item in batch), Decimal("0"))
            notional = sum(
                (item.executed_qty * item.avg_price for item in batch),
                Decimal("0"),
            )
            newest_item = max(batch, key=lambda item: item.operation_time)
            compacted.append(replace(
                newest_item,
                order_fingerprint="batch-" + "-".join(
                    sorted(item.order_fingerprint for item in batch)
                ),
                executed_qty=quantity,
                avg_price=(notional / quantity) if quantity else Decimal("0"),
                total_pnl=sum(
                    (item.total_pnl for item in batch), Decimal("0")
                ),
            ))
        rendered = [render_event(event, self.settings) for event in compacted]
        newest = max(events, key=lambda event: event.operation_time)
        message = EmailMessage()
        message["From"] = self.settings.gmail_user
        message["To"] = self.settings.gmail_to
        message["Subject"] = (
            f"【币安5分钟实盘汇总】{self.settings.trader_name} · "
            f"{len(events)}笔成交 / {len(compacted)}组操作 · 最新{newest.symbol}"
        )
        message.set_content("\n\n" + ("\n" + "=" * 32 + "\n\n").join(
            body for _, body in rendered
        ))
        with smtplib.SMTP_SSL(
            "smtp.gmail.com", 465, timeout=self.timeout
        ) as server:
            server.login(
                self.settings.gmail_user, self.settings.gmail_app_password
            )
            server.send_message(message)

    def send_gmail(self, event: TradeEvent) -> None:
        # 兼容旧调用；正常监控统一走批量汇总发送。
        self.send_gmail_batch([event])

    def send_test(self) -> None:
        message = EmailMessage()
        message["From"] = self.settings.gmail_user
        message["To"] = self.settings.gmail_to
        message["Subject"] = "【币安实盘监控】Gmail 通知测试"
        message.set_content(
            "Gmail 通知配置测试成功。\n\n"
            "这是测试邮件，不代表币安接口已经验证或实盘监控已经启动。"
        )
        with smtplib.SMTP_SSL(
            "smtp.gmail.com", 465, timeout=self.timeout
        ) as server:
            server.login(
                self.settings.gmail_user, self.settings.gmail_app_password
            )
            server.send_message(message)
