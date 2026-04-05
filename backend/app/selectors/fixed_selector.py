"""
FixedAssetSelector: Lädt die 10 festen Assets aus der Seed-Datei.
Keine dynamische Auswahl – MVP V1.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import List

from app.models.pydantic_models import Asset, AssetSeedConfig
from app.selectors.base import BaseAssetSelector

logger = logging.getLogger(__name__)


class FixedAssetSelector(BaseAssetSelector):
    """
    Gibt die fest konfigurierten 10 Assets zurück.
    Quelle: config/assets_seed.json
    """

    def __init__(self, seed_path: Path):
        self._seed_path = seed_path
        self._assets: List[Asset] = []
        self._load()

    def _load(self) -> None:
        if not self._seed_path.exists():
            raise FileNotFoundError(f"Seed-Datei nicht gefunden: {self._seed_path}")

        with open(self._seed_path, "r", encoding="utf-8") as f:
            raw = json.load(f)

        self._assets = []
        for entry in raw:
            try:
                seed = AssetSeedConfig(**entry)
                asset = Asset(
                    symbol=seed.symbol,
                    name=seed.name,
                    category=seed.category,
                    currency=seed.currency,
                    isin=seed.isin,
                    wkn=seed.wkn,
                    alpaca_symbol=seed.alpaca_symbol,
                    fallback_url=seed.fallback_url,
                    fallback_selector=seed.fallback_selector,
                    note=seed.note,
                )
                self._assets.append(asset)
            except Exception as e:
                logger.warning(f"Asset konnte nicht geladen werden: {entry.get('symbol')} – {e}")

        logger.info(f"FixedAssetSelector: {len(self._assets)} Assets geladen aus {self._seed_path}")

    def get_assets(self) -> List[Asset]:
        return list(self._assets)
