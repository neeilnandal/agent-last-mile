"""Loads the catalogue and answers simple questions about it."""
from __future__ import annotations

import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
SYNONYMS = {"shop": "store", "vendor": "supplier", "location": "site", "nr": "id", "sales_date": "date",
            "otd_pct": "on_time_share", "kpi": "performance", "list": "master", "product": "article",
            "articles": "article", "checker": "matching", "snapshot": "stock"}


def _words(text: str) -> set[str]:
    return {SYNONYMS.get(w, w) for w in re.split(r"[^a-z0-9]+", text.lower()) if w}


def _overlap(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


class Catalogue:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = {r["id"]: r for r in rows}

    @classmethod
    def load(cls, path: pathlib.Path | None = None) -> "Catalogue":
        return cls(json.loads((path or ROOT / "data" / "catalogue.json").read_text(encoding="utf-8")))

    def scored(self) -> list[dict]:
        """The 15 unclear items that are labelled and scored, fixed before the scored run."""
        return [self.get(i) for i in (ROOT / "labels" / "scored_items.txt").read_text().split()]

    def group(self, name: str) -> list[dict]:
        return [r for r in self.rows.values() if r["group"] == name]

    def get(self, item_id: str) -> dict:
        if item_id not in self.rows:
            raise KeyError(f"no item {item_id}")
        return self.rows[item_id]

    def similarity(self, a: dict, b: dict) -> float:
        """0 to 1: half column names, a quarter item names, a quarter same source."""
        columns = _overlap({SYNONYMS.get(c, c) for c in a["columns"]}, {SYNONYMS.get(c, c) for c in b["columns"]})
        names = _overlap(_words(a["name"]), _words(b["name"]))
        return round(0.5 * columns + 0.25 * names + 0.25 * (a["source"] == b["source"]), 2)

    def similar(self, item_id: str, top: int = 3) -> list[tuple[str, float]]:
        item = self.get(item_id)
        scored = [(r["id"], self.similarity(item, r)) for r in self.rows.values() if r["id"] != item_id]
        return sorted(scored, key=lambda s: (-s[1], s[0]))[:top]
