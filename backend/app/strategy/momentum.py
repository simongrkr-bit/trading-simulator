"""
StrategyEngine: Einfache regelbasierte Momentum-Strategie für V1.

Logik (transparent, kein ML):
1. Für jedes Asset wird ein Score berechnet aus:
   - kurzfristiger Preisänderung gegenüber letzter Beobachtung (Momentum)
   - relativer Stärke im aktuellen Asset-Set (normierter Rang)
2. Assets werden nach Score absteigend sortiert
3. Nur die Top-N Assets werden gehalten (default: Top 3 von 10)
4. Schwacher Gesamtmarkt → erhöhter Cash-Anteil (alle Scores negativ → kein Kauf)
5. Rebalance: bestehende Positionen werden auf neue Gewichtung angepasst

Designprinzip: einfach, lesbar, nachvollziehbar.
Keine Optimierung, keine Parameterschätzung.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from app.models.pydantic_models import Asset, PriceQuote

logger = logging.getLogger(__name__)


@dataclass
class AssetScore:
    asset: Asset
    price: float
    score: float
    momentum: float     # prozentuale Änderung zum letzten Kurs
    rank_score: float   # normierter Rang [0,1]
    note: str = ""


@dataclass
class RebalanceDecision:
    """Ergebnis eines Rebalance-Zyklus."""
    buy: List[tuple[Asset, float]]   # (asset, target_cash_amount)
    sell: List[tuple[Asset, str]]    # (asset, "full" oder "partial")
    scores: List[AssetScore]
    cash_ratio: float                # Anteil Cash am Gesamtportfolio
    note: str = ""


class MomentumStrategy:
    """
    Einfache Momentum-Strategie.

    Parameter:
    - top_n: Wie viele Assets gleichzeitig gehalten werden (default 3)
    - min_score: Mindest-Score für einen Kauf (default 0 – kein Kauf bei negativem Momentum)
    - equal_weight: Alle gehaltenen Assets gleichgewichtet (True für MVP)
    """

    def __init__(
        self,
        top_n: int = 3,
        min_score: float = 0.0,
        equal_weight: bool = True,
    ):
        self._top_n = top_n
        self._min_score = min_score
        self._equal_weight = equal_weight
        self._price_history: Dict[str, float] = {}  # symbol -> letzter Kurs

    def score_assets(self, quotes: List[PriceQuote]) -> List[AssetScore]:
        """
        Berechnet Scores für alle Assets mit verfügbaren Kursen.
        Score = 0.6 * normiertes_momentum + 0.4 * relativer_rang
        """
        if not quotes:
            return []

        # Momentum berechnen
        momentums: Dict[str, float] = {}
        prices: Dict[str, float] = {}

        for q in quotes:
            prices[q.symbol] = q.price
            prev = self._price_history.get(q.symbol)
            if prev and prev > 0:
                momentum = (q.price - prev) / prev * 100  # in Prozent
            else:
                momentum = 0.0
            momentums[q.symbol] = momentum

        # Relativen Rang berechnen (höchster Preis-Momentum = höchster Rang)
        sorted_by_momentum = sorted(momentums.items(), key=lambda x: x[1])
        n = len(sorted_by_momentum)
        ranks: Dict[str, float] = {}
        for i, (sym, _) in enumerate(sorted_by_momentum):
            ranks[sym] = i / max(n - 1, 1)  # normiert [0,1]

        # Scores berechnen
        scores = []
        for q in quotes:
            sym = q.symbol
            momentum = momentums[sym]
            rank = ranks[sym]
            score = 0.6 * (momentum / 10.0) + 0.4 * rank  # momentum normiert auf ~[-1,1]

            scores.append(AssetScore(
                asset=q.asset if hasattr(q, "asset") else _dummy_asset(sym),
                price=q.price,
                score=score,
                momentum=momentum,
                rank_score=rank,
            ))

        # Preishistorie für nächsten Zyklus aktualisieren
        for sym, price in prices.items():
            self._price_history[sym] = price

        scores.sort(key=lambda s: s.score, reverse=True)
        return scores

    def decide_rebalance(
        self,
        quotes: List[PriceQuote],
        assets_by_symbol: Dict[str, Asset],
        current_positions: Dict[str, float],  # symbol -> quantity
        available_cash: float,
        portfolio_value: float,
    ) -> RebalanceDecision:
        """
        Entscheidet welche Positionen aufgebaut/abgebaut werden sollen.

        Gibt RebalanceDecision zurück mit:
        - sell: Assets die vollständig verkauft werden sollen
        - buy: Assets die (nach)gekauft werden sollen mit Zielbetrag
        """
        # Enriche quotes mit Asset-Objekten
        enriched: List[PriceQuote] = []
        for q in quotes:
            if q.symbol in assets_by_symbol:
                # PriceQuote ist immutable (Pydantic) – wir nutzen AssetScore direkt
                enriched.append(q)

        # Scoring
        scores = self._score_with_assets(enriched, assets_by_symbol)

        if not scores:
            logger.info("MomentumStrategy: Keine Scores – kein Rebalance")
            return RebalanceDecision(buy=[], sell=[], scores=[], cash_ratio=1.0,
                                     note="Keine Kursdaten")

        # Top-N auswählen (nur mit positivem Score)
        candidates = [s for s in scores if s.score >= self._min_score]
        top = candidates[:self._top_n]
        top_symbols = {s.asset.symbol for s in top}

        # Positionen die nicht mehr in Top-N sind → verkaufen
        sell_list = []
        for sym in list(current_positions.keys()):
            if sym not in top_symbols:
                if sym in assets_by_symbol:
                    sell_list.append((assets_by_symbol[sym], "full"))
                    logger.debug(f"MomentumStrategy: SELL {sym} (nicht mehr in Top-{self._top_n})")

        # Cash nach Verkäufen schätzen (optimistisch – genaue Berechnung in SimulationEngine)
        estimated_sell_proceeds = sum(
            current_positions.get(sym, 0)
            * next((q.price for q in quotes if q.symbol == sym), 0)
            for sym, _ in sell_list
        )
        total_investable = available_cash + estimated_sell_proceeds

        if not top:
            logger.info("MomentumStrategy: Keine kaufwürdigen Assets – Cash halten")
            return RebalanceDecision(
                buy=[], sell=sell_list, scores=scores,
                cash_ratio=1.0, note="Alle Scores negativ – Cash halten"
            )

        # Gleichgewichtung: investierbares Kapital gleichmäßig auf Top-N verteilen
        # Kleinen Cash-Puffer (5%) einbehalten
        invest_amount = total_investable * 0.95
        per_asset = invest_amount / len(top)

        buy_list = []
        for s in top:
            sym = s.asset.symbol
            # Bereits bestehende Position: nur aufstocken wenn deutlich untergewichtet
            current_val = current_positions.get(sym, 0) * s.price
            target_val = per_asset
            if target_val - current_val > 2.0:  # mindestens 2€ Differenz (> Gebühr)
                buy_list.append((s.asset, target_val - current_val))
                logger.debug(
                    f"MomentumStrategy: BUY {sym} "
                    f"target={target_val:.2f} current={current_val:.2f}"
                )

        cash_ratio = 1.0 - (invest_amount / max(portfolio_value, 1.0))

        return RebalanceDecision(
            buy=buy_list,
            sell=sell_list,
            scores=scores,
            cash_ratio=max(0.0, cash_ratio),
            note=f"Top-{len(top)}: {[s.asset.symbol for s in top]}",
        )

    def _score_with_assets(
        self,
        quotes: List[PriceQuote],
        assets_by_symbol: Dict[str, Asset],
    ) -> List[AssetScore]:
        """Intern: Scoring mit echten Asset-Objekten."""
        if not quotes:
            return []

        momentums: Dict[str, float] = {}
        prices: Dict[str, float] = {}

        for q in quotes:
            prices[q.symbol] = q.price
            prev = self._price_history.get(q.symbol)
            if prev and prev > 0:
                momentums[q.symbol] = (q.price - prev) / prev * 100
            else:
                momentums[q.symbol] = 0.0

        sorted_syms = sorted(momentums.items(), key=lambda x: x[1])
        n = len(sorted_syms)
        ranks = {sym: i / max(n - 1, 1) for i, (sym, _) in enumerate(sorted_syms)}

        scores = []
        for q in quotes:
            sym = q.symbol
            asset = assets_by_symbol.get(sym)
            if asset is None:
                continue
            momentum = momentums[sym]
            rank = ranks[sym]
            score = 0.6 * (momentum / 10.0) + 0.4 * rank

            scores.append(AssetScore(
                asset=asset,
                price=q.price,
                score=round(score, 5),
                momentum=round(momentum, 5),
                rank_score=round(rank, 4),
            ))

        for sym, price in prices.items():
            self._price_history[sym] = price

        scores.sort(key=lambda s: s.score, reverse=True)
        return scores


def _dummy_asset(symbol: str) -> Asset:
    from app.models.pydantic_models import AssetCategory
    return Asset(symbol=symbol, name=symbol, category=AssetCategory.STOCK)
