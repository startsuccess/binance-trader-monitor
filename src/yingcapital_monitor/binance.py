from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any


BASE_URL = "https://www.binance.com/bapi/futures/v1/friendly/future/copy-trade"
MILLISECONDS_PER_DAY = 86_400_000


class BinanceError(RuntimeError):
    pass


class OperationDataUnavailable(BinanceError):
    """接口无法提供可验证的公开操作记录。"""


@dataclass(frozen=True)
class RankedTrader:
    portfolio_id: str
    nickname: str
    periods: tuple[str, ...]
    metrics: tuple[str, ...]


@dataclass(frozen=True)
class BinanceOperationsSnapshot:
    detail: dict[str, Any]
    order_rows: list[dict[str, Any]]
    total: int
    index_value: str | None


class BinanceClient:
    def __init__(
        self,
        portfolio_id: str,
        *,
        timeout: float = 25,
        max_attempts: int = 3,
    ) -> None:
        self.portfolio_id = portfolio_id
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.headers = {
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 YingCapitalOperationMonitor/2.0",
            "clienttype": "web",
            "Origin": "https://www.binance.com",
            "Referer": (
                "https://www.binance.com/zh-CN/copy-trading/lead-details/"
                f"{portfolio_id}"
            ),
        }

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{BASE_URL}/{path}"
        data: bytes | None = None
        if method == "GET":
            query = urllib.parse.urlencode({"portfolioId": self.portfolio_id})
            url = f"{url}?{query}"
        elif payload is not None:
            data = json.dumps(payload, separators=(",", ":")).encode("utf-8")

        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            request = urllib.request.Request(
                url=url,
                data=data,
                headers=self.headers,
                method=method,
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    result = json.loads(response.read().decode("utf-8"))
                if (
                    not isinstance(result, dict)
                    or result.get("success") is not True
                    or result.get("code") != "000000"
                ):
                    code = getattr(result, "get", lambda *_: None)("code")
                    message = getattr(result, "get", lambda *_: None)("message")
                    error = BinanceError(
                        f"币安接口返回失败：code={code} message={message}"
                    )
                    # Binance's public copy-trading endpoint intermittently
                    # responds with 11012005 ("system is currently busy").
                    # Treat this specific response as transient and retry with
                    # the same bounded exponential backoff used for transport
                    # failures; all other API errors remain fail-closed.
                    if str(code) == "11012005":
                        last_error = error
                        if attempt < self.max_attempts:
                            time.sleep(2 ** (attempt - 1))
                            continue
                    raise error
                return result.get("data")
            except urllib.error.HTTPError as error:
                last_error = error
                if error.code not in {429, 500, 502, 503, 504}:
                    break
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
                last_error = error

            if attempt < self.max_attempts:
                time.sleep(2 ** (attempt - 1))

        raise BinanceError(f"币安接口请求失败：{last_error}") from last_error

    def fetch_operations(
        self,
        *,
        lookback_days: int = 7,
        page_size: int = 100,
    ) -> BinanceOperationsSnapshot:
        detail = self._request("GET", "lead-portfolio/detail")
        if not isinstance(detail, dict):
            raise BinanceError("币安项目详情格式无效")
        if str(detail.get("leadPortfolioId")) != self.portfolio_id:
            raise BinanceError("币安返回了不匹配的项目 ID")

        end_time = int(time.time() * 1000)
        history = self._request(
            "POST",
            "lead-portfolio/order-history",
            {
                "portfolioId": self.portfolio_id,
                "startTime": end_time - lookback_days * MILLISECONDS_PER_DAY,
                "endTime": end_time,
                "pageNumber": 1,
                "pageSize": page_size,
            },
        )
        if not isinstance(history, dict):
            raise OperationDataUnavailable(
                "最新操作记录 data 为空或格式无效，不能确认交易状态"
            )

        rows = history.get("list")
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise OperationDataUnavailable(
                "最新操作记录 list 为空或格式无效，不能确认交易状态"
            )

        try:
            total = int(history.get("total", len(rows)))
        except (TypeError, ValueError):
            total = len(rows)

        # Binance commonly returns more than one page of operation history.
        # Fetch a bounded number of additional pages so a short outage or burst
        # of activity is less likely to hide new records behind the first 100.
        # The API's newest-first ordering means the first page remains the
        # primary source; cap at 10 pages to avoid unbounded request volume.
        all_rows = list(rows)
        max_pages = 10
        page_number = 2
        while len(all_rows) < total and len(all_rows) < page_size * max_pages:
            page = self._request(
                "POST",
                "lead-portfolio/order-history",
                {
                    "portfolioId": self.portfolio_id,
                    "startTime": end_time - lookback_days * MILLISECONDS_PER_DAY,
                    "endTime": end_time,
                    "pageNumber": page_number,
                    "pageSize": page_size,
                },
            )
            if not isinstance(page, dict):
                raise OperationDataUnavailable(
                    f"操作记录第 {page_number} 页不可用；本轮不更新基准"
                )
            page_rows = page.get("list")
            if not isinstance(page_rows, list) or not all(
                isinstance(row, dict) for row in page_rows
            ):
                raise OperationDataUnavailable(
                    f"操作记录第 {page_number} 页格式无效；本轮不更新基准"
                )
            if not page_rows:
                break
            all_rows.extend(page_rows)
            page_number += 1

        return BinanceOperationsSnapshot(
            detail=detail,
            order_rows=all_rows,
            total=total,
            index_value=(
                str(history["indexValue"])
                if history.get("indexValue") is not None
                else None
            ),
        )
    def fetch_ranked_traders(
        self,
        *,
        top_n: int = 10,
        periods: tuple[str, ...] = ("180D", "365D"),
        metrics: tuple[str, ...] = ("ROI", "PNL"),
    ) -> list[RankedTrader]:
        """Discover public copy-trading portfolios from Binance ranking lists."""
        if not 1 <= top_n <= 20:
            raise ValueError("排行榜每个维度的 top_n 必须在 1 到 20 之间")

        discovered: dict[str, dict[str, Any]] = {}
        successful_queries = 0
        query_errors: list[str] = []
        for period in periods:
            for metric in metrics:
                try:
                    data = self._request(
                        "POST",
                        "home-page/query-list",
                        {
                            "pageNumber": 1,
                            "pageSize": top_n,
                            "timeRange": period,
                            "dataType": metric,
                            "favoriteOnly": False,
                            "hideFull": False,
                            "nickname": "",
                            "order": "DESC",
                            "userAsset": 0,
                            "portfolioType": "PUBLIC",
                        },
                    )
                    if not isinstance(data, dict):
                        raise BinanceError("排行榜返回格式无效")
                    rows = data.get("list", data.get("rows"))
                    if not isinstance(rows, list):
                        raise BinanceError("排行榜缺少 list")
                    successful_queries += 1
                except BinanceError as error:
                    query_errors.append(f"{period}/{metric}: {type(error).__name__}")
                    continue

                for row in rows[:top_n]:
                    if not isinstance(row, dict):
                        continue
                    portfolio_id = str(
                        row.get("leadPortfolioId", row.get("portfolioId", ""))
                    ).strip()
                    nickname = str(row.get("nickname", "")).strip()
                    if not portfolio_id.isdigit() or not nickname:
                        continue
                    entry = discovered.setdefault(
                        portfolio_id,
                        {"nickname": nickname, "periods": set(), "metrics": set()},
                    )
                    if entry["nickname"] != nickname:
                        raise BinanceError(
                            f"排行榜同一项目 ID 返回了不同昵称：{portfolio_id}"
                        )
                    entry["periods"].add(period)
                    entry["metrics"].add(metric)

        expected_queries = len(periods) * len(metrics)
        if successful_queries != expected_queries:
            raise BinanceError(
                "排行榜数据不完整："
                f"成功 {successful_queries}/{expected_queries} 组；"
                + ", ".join(query_errors)
            )

        return [
            RankedTrader(
                portfolio_id=portfolio_id,
                nickname=str(value["nickname"]),
                periods=tuple(sorted(value["periods"])),
                metrics=tuple(sorted(value["metrics"])),
            )
            for portfolio_id, value in sorted(discovered.items())
        ]

