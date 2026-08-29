import unittest
from datetime import date, datetime

from mono.parsers import (
    parse_buff_history_page,
    parse_steam_history_page,
    parse_steam_sold_timestamp,
)

class ParserTests(unittest.TestCase):
    def test_buff_parser_keeps_only_successful_orders(self):
        payload = {
            "code": "OK",
            "data": {
                "goods_infos": {"42": {"market_hash_name": "Fracture Case"}},
                "items": [
                    {
                        "id": "ok-1",
                        "goods_id": 42,
                        "price": "8.00",
                        "state": "SUCCESS",
                        "buyer_pay_time": 1_700_000_120,
                        "created_at": 1_700_000_000,
                        "asset_info": {"paintwear": "0.1234567", "assetid": "10"},
                    },
                    {
                        "id": "bad-1",
                        "goods_id": 42,
                        "price": "9.00",
                        "state": "FAIL",
                        "state_text": "购买失败-已退款",
                    },
                ],
            },
        }
        rows = parse_buff_history_page(payload)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source_id"], "buff:ok-1")
        self.assertEqual(rows[0]["paid"], 8.0)
        self.assertEqual(rows[0]["wear"], 0.1234567)
        self.assertEqual(rows[0]["purchased_at"], 1_700_000_120)

    def test_steam_parser_reads_seller_received_amount_without_fee_reverse_calculation(self):
        payload = {
            "success": True,
            "total_count": 1,
            "hovers": "CreateItemHoverFromContainer( g_rgAssets, 'history_row_1_2_name', 730, '2', '99' );",
            "assets": {
                "730": {
                    "2": {
                        "99": {"market_hash_name": "Fracture Case"}
                    }
                }
            },
            "results_html": """
            <div class="market_listing_row" id="history_row_1_2">
              <div class="market_listing_listed_date_combined">Sold: 29 Aug</div>
              <span class="market_listing_price">¥ 10.00</span>
              <span class="market_listing_item_name">Fracture Case</span>
            </div>
            """,
        }
        rows = parse_steam_history_page(payload)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["received"], 10.0)
        self.assertEqual(rows[0]["asset_id"], "99")
        sold_date = datetime.fromtimestamp(rows[0]["sold_at"]).date()
        self.assertEqual((sold_date.month, sold_date.day), (8, 29))

    def test_steam_date_parser_handles_new_year_and_chinese(self):
        timestamp = parse_steam_sold_timestamp("Sold: 31 Dec", today=date(2026, 1, 2))
        self.assertEqual(datetime.fromtimestamp(timestamp).date(), date(2025, 12, 31))
        timestamp = parse_steam_sold_timestamp("已售出：2026年8月29日", today=date(2026, 8, 30))
        self.assertEqual(datetime.fromtimestamp(timestamp).date(), date(2026, 8, 29))


if __name__ == "__main__":
    unittest.main()
