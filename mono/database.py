from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Optional


@dataclass(frozen=True)
class SummaryRow:
    purchase_id: int
    status: str
    name: str
    paid: float
    received: Optional[float]
    ratio: Optional[float]
    note: str
    record_time: Optional[int]


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self.connect() as db:
            db.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA foreign_keys=ON;

                CREATE TABLE IF NOT EXISTS purchases (
                    id INTEGER PRIMARY KEY,
                    source_id TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    name_key TEXT NOT NULL,
                    paid REAL NOT NULL,
                    purchased_at INTEGER,
                    wear REAL,
                    asset_id TEXT,
                    note TEXT NOT NULL DEFAULT '',
                    is_manual INTEGER NOT NULL DEFAULT 0,
                    raw_json TEXT NOT NULL DEFAULT '{}',
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sales (
                    id INTEGER PRIMARY KEY,
                    source_id TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    name_key TEXT NOT NULL,
                    received REAL NOT NULL,
                    sold_at INTEGER,
                    wear REAL,
                    asset_id TEXT,
                    note TEXT NOT NULL DEFAULT '',
                    is_manual INTEGER NOT NULL DEFAULT 0,
                    raw_json TEXT NOT NULL DEFAULT '{}',
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS matches (
                    purchase_id INTEGER PRIMARY KEY,
                    sale_id INTEGER NOT NULL UNIQUE,
                    method TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    FOREIGN KEY (purchase_id) REFERENCES purchases(id) ON DELETE CASCADE,
                    FOREIGN KEY (sale_id) REFERENCES sales(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS ix_purchases_name_key ON purchases(name_key);
                CREATE INDEX IF NOT EXISTS ix_sales_name_key ON sales(name_key);
                """
            )

    def repair_record_times(self) -> dict[str, int]:
        """Backfill dates saved by older Mono versions from their raw records."""
        from .parsers import _first, _to_timestamp, parse_steam_sold_timestamp

        repaired_purchases = 0
        repaired_sales = 0
        with self.connect() as db:
            for row in db.execute("SELECT id, purchased_at, raw_json FROM purchases"):
                try:
                    raw = json.loads(row["raw_json"] or "{}")
                except (TypeError, json.JSONDecodeError):
                    continue
                if not isinstance(raw, dict):
                    continue
                actual_time = _to_timestamp(
                    _first(
                        raw,
                        "buyer_pay_time",
                        "pay_time",
                        "transact_time",
                        "created_at",
                        "create_time",
                        "created_time",
                    )
                )
                if actual_time and actual_time != row["purchased_at"]:
                    db.execute(
                        "UPDATE purchases SET purchased_at=? WHERE id=?",
                        (actual_time, row["id"]),
                    )
                    repaired_purchases += 1

            for row in db.execute("SELECT id, sold_at, raw_json FROM sales WHERE sold_at IS NULL"):
                try:
                    raw = json.loads(row["raw_json"] or "{}")
                except (TypeError, json.JSONDecodeError):
                    continue
                sold_at = parse_steam_sold_timestamp(raw.get("status_text", "")) if isinstance(raw, dict) else None
                if sold_at:
                    db.execute("UPDATE sales SET sold_at=? WHERE id=?", (sold_at, row["id"]))
                    repaired_sales += 1
        return {"purchases": repaired_purchases, "sales": repaired_sales}

    def upsert_purchases(self, records: Iterable[dict]) -> int:
        count = 0
        now = int(time.time())
        with self.connect() as db:
            for item in records:
                db.execute(
                    """
                    INSERT INTO purchases (
                        source_id, name, name_key, paid, purchased_at, wear,
                        asset_id, note, is_manual, raw_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source_id) DO UPDATE SET
                        name=excluded.name,
                        name_key=excluded.name_key,
                        paid=excluded.paid,
                        purchased_at=COALESCE(excluded.purchased_at, purchases.purchased_at),
                        wear=COALESCE(excluded.wear, purchases.wear),
                        asset_id=COALESCE(excluded.asset_id, purchases.asset_id),
                        raw_json=excluded.raw_json,
                        updated_at=excluded.updated_at
                    """,
                    (
                        item["source_id"],
                        item["name"],
                        item["name_key"],
                        float(item["paid"]),
                        item.get("purchased_at"),
                        item.get("wear"),
                        item.get("asset_id"),
                        item.get("note", ""),
                        int(bool(item.get("is_manual"))),
                        json.dumps(item.get("raw", {}), ensure_ascii=False),
                        now,
                    ),
                )
                count += 1
        return count

    def upsert_sales(self, records: Iterable[dict]) -> int:
        count = 0
        now = int(time.time())
        with self.connect() as db:
            for item in records:
                db.execute(
                    """
                    INSERT INTO sales (
                        source_id, name, name_key, received, sold_at, wear,
                        asset_id, note, is_manual, raw_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source_id) DO UPDATE SET
                        name=excluded.name,
                        name_key=excluded.name_key,
                        received=excluded.received,
                        sold_at=COALESCE(excluded.sold_at, sales.sold_at),
                        wear=COALESCE(excluded.wear, sales.wear),
                        asset_id=COALESCE(excluded.asset_id, sales.asset_id),
                        raw_json=excluded.raw_json,
                        updated_at=excluded.updated_at
                    """,
                    (
                        item["source_id"],
                        item["name"],
                        item["name_key"],
                        float(item["received"]),
                        item.get("sold_at"),
                        item.get("wear"),
                        item.get("asset_id"),
                        item.get("note", ""),
                        int(bool(item.get("is_manual"))),
                        json.dumps(item.get("raw", {}), ensure_ascii=False),
                        now,
                    ),
                )
                count += 1
        return count

    def known_purchase_source_ids(self) -> set[str]:
        with self.connect() as db:
            return {str(row[0]) for row in db.execute("SELECT source_id FROM purchases")}

    def known_sale_source_ids(self) -> set[str]:
        with self.connect() as db:
            return {str(row[0]) for row in db.execute("SELECT source_id FROM sales")}

    def unmatched_purchases(self) -> list[sqlite3.Row]:
        with self.connect() as db:
            return list(
                db.execute(
                    """
                    SELECT p.* FROM purchases p
                    LEFT JOIN matches m ON m.purchase_id=p.id
                    WHERE m.purchase_id IS NULL
                    ORDER BY COALESCE(p.purchased_at, 0), p.id
                    """
                )
            )

    def unmatched_sales(self) -> list[sqlite3.Row]:
        with self.connect() as db:
            return list(
                db.execute(
                    """
                    SELECT s.* FROM sales s
                    LEFT JOIN matches m ON m.sale_id=s.id
                    WHERE m.sale_id IS NULL
                    ORDER BY COALESCE(s.sold_at, 0), s.id
                    """
                )
            )

    def add_match(self, purchase_id: int, sale_id: int, method: str) -> None:
        with self.connect() as db:
            db.execute(
                """
                INSERT OR IGNORE INTO matches(purchase_id, sale_id, method, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (purchase_id, sale_id, method, int(time.time())),
            )

    def add_manual_record(
        self,
        *,
        name: str,
        name_key: str,
        paid: float,
        received: Optional[float],
        purchased_at: Optional[int],
        sold_at: Optional[int],
        wear: Optional[float],
        order_id: str,
        note: str,
    ) -> int:
        token = uuid.uuid4().hex
        purchase_source = f"manual-purchase:{order_id or token}"
        self.upsert_purchases(
            [
                {
                    "source_id": purchase_source,
                    "name": name,
                    "name_key": name_key,
                    "paid": paid,
                    "purchased_at": purchased_at,
                    "wear": wear,
                    "note": note,
                    "is_manual": True,
                }
            ]
        )
        with self.connect() as db:
            purchase_id = int(
                db.execute(
                    "SELECT id FROM purchases WHERE source_id=?", (purchase_source,)
                ).fetchone()[0]
            )
        if received is not None:
            sale_source = f"manual-sale:{token}"
            self.upsert_sales(
                [
                    {
                        "source_id": sale_source,
                        "name": name,
                        "name_key": name_key,
                        "received": received,
                        "sold_at": sold_at,
                        "wear": wear,
                        "note": note,
                        "is_manual": True,
                    }
                ]
            )
            with self.connect() as db:
                sale_id = int(
                    db.execute(
                        "SELECT id FROM sales WHERE source_id=?", (sale_source,)
                    ).fetchone()[0]
                )
            self.add_match(purchase_id, sale_id, "manual")
        return purchase_id

    def possible_manual_duplicate(
        self, name_key: str, paid: float, purchased_at: Optional[int]
    ) -> bool:
        with self.connect() as db:
            row = db.execute(
                """
                SELECT 1 FROM purchases
                WHERE name_key=? AND ABS(paid-?) < 0.005
                  AND (purchased_at IS ? OR ABS(COALESCE(purchased_at, 0)-COALESCE(?, 0)) < 86400)
                LIMIT 1
                """,
                (name_key, paid, purchased_at, purchased_at),
            ).fetchone()
            return row is not None

    def summary_rows(
        self, start_timestamp: Optional[int] = None, end_timestamp: Optional[int] = None
    ) -> list[SummaryRow]:
        clauses: list[str] = []
        params: list[int] = []
        record_time = "COALESCE(s.sold_at, p.purchased_at)"
        if start_timestamp is not None:
            clauses.append(f"{record_time} >= ?")
            params.append(start_timestamp)
        if end_timestamp is not None:
            clauses.append(f"{record_time} < ?")
            params.append(end_timestamp)
        where = "WHERE " + " AND ".join(clauses) if clauses else ""
        sql = f"""
            SELECT p.id AS purchase_id, p.name, p.paid, p.purchased_at,
                   p.note AS purchase_note, s.received, m.method,
                   s.note AS sale_note, s.sold_at,
                   {record_time} AS record_time
            FROM purchases p
            LEFT JOIN matches m ON m.purchase_id=p.id
            LEFT JOIN sales s ON s.id=m.sale_id
            {where}
            ORDER BY COALESCE(record_time, 0) DESC, p.id DESC
        """
        with self.connect() as db:
            rows = list(db.execute(sql, params))
        output: list[SummaryRow] = []
        method_labels = {
            "asset": "资产ID精确匹配",
            "wear": "磨损精确匹配",
            "name": "同名固定匹配",
            "manual": "手动补录",
        }
        for row in rows:
            received = float(row["received"]) if row["received"] is not None else None
            paid = float(row["paid"])
            ratio = paid / received if received and received > 0 else None
            notes = [
                value
                for value in (
                    method_labels.get(row["method"], "") if row["method"] else "",
                    row["purchase_note"] or "",
                    row["sale_note"] or "",
                )
                if value
            ]
            output.append(
                SummaryRow(
                    purchase_id=int(row["purchase_id"]),
                    status="已售出" if received is not None else "库存中",
                    name=str(row["name"]),
                    paid=paid,
                    received=received,
                    ratio=ratio,
                    note="；".join(dict.fromkeys(notes)),
                    record_time=row["record_time"],
                )
            )
        return output

    def stats(
        self, start_timestamp: Optional[int] = None, end_timestamp: Optional[int] = None
    ) -> dict:
        rows = self.summary_rows(start_timestamp, end_timestamp)
        total_cost = sum(row.paid for row in rows)
        sold_rows = [row for row in rows if row.received is not None]
        received = sum(row.received or 0 for row in sold_rows)
        sold_cost = sum(row.paid for row in sold_rows)
        pending_cost = sum(row.paid for row in rows if row.received is None)
        return {
            "total_cost": total_cost,
            "received": received,
            "pending_cost": pending_cost,
            "ratio": sold_cost / received if received > 0 else None,
            "item_count": len(rows),
            "unmatched_count": len(rows) - len(sold_rows),
        }
