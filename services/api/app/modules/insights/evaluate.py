"""Offline evaluation of operational intelligence against simple baselines.

Run: ``python -m app.modules.insights.evaluate``
Reports: forecast error (naive vs weekday blend), pricing policy simulation
(static vs inventory-aware rule), and fraud rule precision/recall vs a single
threshold baseline. All datasets are synthetic and deterministic.
"""

from __future__ import annotations

import json
import random
from datetime import date, timedelta

from app.modules.insights import service


def evaluate_forecast() -> dict[str, float]:
    rng = random.Random(11)
    start = date(2026, 1, 1)
    weekday_factor = {0: 1.2, 1: 1.1, 2: 1.0, 3: 0.9, 4: 0.9, 5: 1.3, 6: 1.4}
    history: dict[date, int] = {}
    for index in range(200):
        day = start + timedelta(days=index)
        value = round((8 + 0.04 * index) * weekday_factor[day.weekday()] + rng.gauss(0, 1.2))
        history[day] = max(0, value)

    # Backtest: train on the first 186 days, forecast the next 14.
    horizon = 14
    train_days = 200 - horizon
    train_history = {day: value for day, value in history.items() if (day - start).days < train_days}
    cutoff = start + timedelta(days=train_days - 1)
    actuals = [
        history.get(cutoff + timedelta(days=offset), 0) for offset in range(1, horizon + 1)
    ]
    blend = service.forecast_series(train_history, cutoff, horizon)

    def _naive() -> list[float]:
        recent = [train_history.get(cutoff - timedelta(days=i), 0) for i in range(7)]
        return [sum(recent) / 7] * horizon

    naive = _naive()

    def metrics(predicted: list[float]) -> dict[str, float]:
        mae = sum(abs(p - a) for p, a in zip(predicted, actuals, strict=True)) / horizon
        mape = (
            sum(abs(p - a) / a for p, a in zip(predicted, actuals, strict=True) if a > 0)
            / max(1, sum(1 for a in actuals if a > 0))
            * 100
        )
        return {"mae": round(mae, 2), "mape_percent": round(mape, 2)}

    return {"naive_last_7_average": metrics(naive), "weekday_blend_v1": metrics(blend)}


def evaluate_pricing() -> dict[str, float]:
    rng = random.Random(23)
    base_price = 10000
    elasticity = -1.5
    days = 90

    def simulate(adaptive: bool) -> dict[str, float]:
        stock = 400.0
        price = base_price
        history: list[int] = []
        revenue = 0.0
        for _ in range(days):
            if adaptive and history:
                recent = history[-7:]
                avg = sum(recent) / len(recent)
                cover = stock / avg if avg > 0 else 999
                if cover > 30:
                    price = int(base_price * 0.9)
                elif cover < 5:
                    price = int(base_price * 1.1)
                else:
                    price = base_price
            else:
                price = base_price
            demand = 14 * (price / base_price) ** elasticity + rng.gauss(0, 0.8)
            units = min(max(0, stock), max(0.0, demand))
            revenue += units * price / 100
            stock -= units
            if stock < 40:
                stock += 40
            history.append(round(units))
        return {"revenue_egp": round(revenue, 2), "leftover_units": round(stock, 1)}

    return {"static_price": simulate(False), "inventory_aware_rule": simulate(True)}


def evaluate_fraud() -> dict[str, float]:
    rng = random.Random(31)
    total = 600
    flagged_rule = flagged_baseline = true_pos_rule = true_pos_baseline = 0
    positives = 0
    for _ in range(total):
        is_fraud = rng.random() < 0.05
        new_account = rng.random() < (0.75 if is_fraud else 0.15)
        high_value = rng.random() < (0.65 if is_fraud else 0.05)
        refund_abuse = rng.random() < (0.55 if is_fraud else 0.04)
        amount = rng.randint(80000, 300000) if high_value else rng.randint(5000, 60000)
        score = 0
        if new_account and high_value:
            score += 40
        if refund_abuse:
            score += 25
        if amount >= 50000:
            score += 15
        rule_positive = score >= 50
        baseline_positive = amount >= 50000
        if is_fraud:
            positives += 1
            if rule_positive:
                true_pos_rule += 1
            if baseline_positive:
                true_pos_baseline += 1
        if rule_positive:
            flagged_rule += 1
        if baseline_positive:
            flagged_baseline += 1

    def metrics(tp: int, flagged: int) -> dict[str, float]:
        precision = tp / flagged if flagged else 0.0
        recall = tp / positives if positives else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        return {"precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3)}

    return {
        "positive_rate": round(positives / total, 3),
        "rule_threshold_50": metrics(true_pos_rule, flagged_rule),
        "amount_threshold_500egp": metrics(true_pos_baseline, flagged_baseline),
    }


def main() -> None:
    report = {
        "forecast": evaluate_forecast(),
        "pricing": evaluate_pricing(),
        "fraud": evaluate_fraud(),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
