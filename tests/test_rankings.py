from __future__ import annotations

import unittest
from unittest.mock import patch

from yingcapital_monitor.binance import BinanceClient, BinanceError


class LeaderboardDiscoveryTests(unittest.TestCase):
    def test_discovers_and_deduplicates_180d_and_1y_top_lists(self) -> None:
        client = BinanceClient("0")
        responses = [
            {"list": [
                {"leadPortfolioId": "1001", "nickname": "Alpha"},
                {"leadPortfolioId": "1002", "nickname": "Beta"},
            ]},
            {"list": [
                {"leadPortfolioId": "1001", "nickname": "Alpha"},
                {"leadPortfolioId": "1003", "nickname": "Gamma"},
            ]},
            {"list": [
                {"leadPortfolioId": "1002", "nickname": "Beta"},
            ]},
            {"list": [
                {"leadPortfolioId": "1003", "nickname": "Gamma"},
            ]},
        ]
        with patch.object(client, "_request", side_effect=responses) as request:
            traders = client.fetch_ranked_traders(top_n=10)

        self.assertEqual(
            {item.portfolio_id for item in traders},
            {"1001", "1002", "1003"},
        )
        alpha = next(item for item in traders if item.portfolio_id == "1001")
        self.assertEqual(alpha.periods, ("180D",))
        self.assertEqual(alpha.metrics, ("PNL", "ROI"))
        self.assertEqual(request.call_count, 4)
        first_payload = request.call_args_list[0].args[2]
        self.assertEqual(first_payload["timeRange"], "180D")
        self.assertEqual(first_payload["dataType"], "ROI")
        self.assertEqual(first_payload["portfolioType"], "PUBLIC")

    def test_rejects_partial_leaderboard_results(self) -> None:
        client = BinanceClient("0")
        responses = [
            {"list": [{"leadPortfolioId": "1001", "nickname": "Alpha"}]},
            BinanceError("temporary failure"),
            {"list": []},
            {"list": []},
        ]
        with patch.object(client, "_request", side_effect=responses):
            with self.assertRaises(BinanceError):
                client.fetch_ranked_traders(top_n=10)

    def test_rejects_invalid_top_n(self) -> None:
        with self.assertRaises(ValueError):
            BinanceClient("0").fetch_ranked_traders(top_n=30)


if __name__ == "__main__":
    unittest.main()
