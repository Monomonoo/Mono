from __future__ import annotations

import hashlib
from collections import defaultdict

from .database import Database


def _valid_time_order(purchase, sale) -> bool:
    purchased_at = purchase["purchased_at"]
    sold_at = sale["sold_at"]
    if not purchased_at or not sold_at:
        return True
    return int(sold_at) >= int(purchased_at)


def _stable_candidate(purchase, candidates):
    def score(sale):
        seed = f"{purchase['source_id']}|{sale['source_id']}".encode("utf-8")
        return hashlib.sha256(seed).digest()

    return min(candidates, key=score)


def match_unmatched(database: Database) -> int:
    purchases = database.unmatched_purchases()
    sales = database.unmatched_sales()
    available = {int(sale["id"]): sale for sale in sales}
    by_name: dict[str, list] = defaultdict(list)
    for sale in sales:
        by_name[str(sale["name_key"])].append(sale)

    matched = 0
    for purchase in purchases:
        candidates = [
            sale
            for sale in by_name.get(str(purchase["name_key"]), [])
            if int(sale["id"]) in available and _valid_time_order(purchase, sale)
        ]
        if not candidates:
            continue

        selected = None
        method = "name"
        purchase_asset = str(purchase["asset_id"] or "")
        if purchase_asset:
            exact_assets = [sale for sale in candidates if str(sale["asset_id"] or "") == purchase_asset]
            if exact_assets:
                selected = _stable_candidate(purchase, exact_assets)
                method = "asset"

        if selected is None and purchase["wear"] is not None:
            exact_wear = [
                sale
                for sale in candidates
                if sale["wear"] is not None
                and abs(float(sale["wear"]) - float(purchase["wear"])) <= 0.0000001
            ]
            if exact_wear:
                selected = _stable_candidate(purchase, exact_wear)
                method = "wear"

        if selected is None:
            selected = _stable_candidate(purchase, candidates)

        database.add_match(int(purchase["id"]), int(selected["id"]), method)
        available.pop(int(selected["id"]), None)
        matched += 1
    return matched

