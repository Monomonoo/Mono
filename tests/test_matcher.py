import tempfile
import unittest
from pathlib import Path

from mono.database import Database
from mono.matcher import match_unmatched


def _purchase(source_id, name, paid, wear=None, asset_id=None):
    return {
        "source_id": source_id,
        "name": name,
        "name_key": name.lower(),
        "paid": paid,
        "wear": wear,
        "asset_id": asset_id,
    }


def _sale(source_id, name, received, wear=None, asset_id=None):
    return {
        "source_id": source_id,
        "name": name,
        "name_key": name.lower(),
        "received": received,
        "wear": wear,
        "asset_id": asset_id,
    }


class MatcherTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temp_dir.name) / "mono.db")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_matching_prefers_wear_and_is_preserved(self):
        self.database.upsert_purchases(
            [
                _purchase("p1", "AK-47 | Redline", 80, wear=0.12),
                _purchase("p2", "AK-47 | Redline", 90, wear=0.22),
            ]
        )
        self.database.upsert_sales(
            [
                _sale("s1", "AK-47 | Redline", 100, wear=0.22),
                _sale("s2", "AK-47 | Redline", 110, wear=0.12),
            ]
        )
        self.assertEqual(match_unmatched(self.database), 2)
        rows = {row.paid: row for row in self.database.summary_rows()}
        self.assertEqual(rows[80.0].received, 110.0)
        self.assertEqual(rows[80.0].ratio, 80 / 110)
        self.assertEqual(match_unmatched(self.database), 0)

    def test_same_name_fallback_matches_once(self):
        self.database.upsert_purchases([_purchase("p1", "Fracture Case", 8)])
        self.database.upsert_sales([_sale("s1", "Fracture Case", 10)])
        self.assertEqual(match_unmatched(self.database), 1)
        row = self.database.summary_rows()[0]
        self.assertEqual(row.received, 10)
        self.assertIn("同名固定匹配", row.note)


if __name__ == "__main__":
    unittest.main()
