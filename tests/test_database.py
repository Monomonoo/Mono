import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from mono.database import Database


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temp_dir.name) / "mono.db")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_rows_use_sale_time_for_sold_items_and_sort_newest_first(self):
        purchase_time = int(datetime(2026, 8, 1, 12).timestamp())
        sale_time = int(datetime(2026, 8, 29).timestamp())
        stock_time = int(datetime(2026, 8, 20, 9).timestamp())
        self.database.upsert_purchases(
            [
                {
                    "source_id": "p-sold",
                    "name": "Sold item",
                    "name_key": "sold item",
                    "paid": 80,
                    "purchased_at": purchase_time,
                },
                {
                    "source_id": "p-stock",
                    "name": "Stock item",
                    "name_key": "stock item",
                    "paid": 50,
                    "purchased_at": stock_time,
                },
            ]
        )
        self.database.upsert_sales(
            [
                {
                    "source_id": "s-sold",
                    "name": "Sold item",
                    "name_key": "sold item",
                    "received": 100,
                    "sold_at": sale_time,
                }
            ]
        )
        with self.database.connect() as db:
            purchase_id = db.execute("SELECT id FROM purchases WHERE source_id='p-sold'").fetchone()[0]
            sale_id = db.execute("SELECT id FROM sales WHERE source_id='s-sold'").fetchone()[0]
        self.database.add_match(purchase_id, sale_id, "name")

        rows = self.database.summary_rows()
        self.assertEqual([row.name for row in rows], ["Sold item", "Stock item"])
        self.assertEqual(rows[0].record_time, sale_time)

        day_start = int(datetime(2026, 8, 29).timestamp())
        next_day = int(datetime(2026, 8, 30).timestamp())
        filtered = self.database.summary_rows(day_start, next_day)
        self.assertEqual([row.name for row in filtered], ["Sold item"])


if __name__ == "__main__":
    unittest.main()
