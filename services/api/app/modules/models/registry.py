"""Registry of local AI components and their offline verification checks.

No weights are downloaded and no external service is called: every entry is
a deterministic Python component shipped in this repository. The verify step
runs a small self-test and an offline evaluation so an operator can confirm
after deployment that each component behaves as documented.
"""

from __future__ import annotations

import io
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class LocalModel:
    id: str
    name: str
    version: str
    kind: str
    runtime: str
    description_ar: str
    description_en: str
    artifacts: tuple[str, ...]
    offline: bool = True
    status: str = "active"
    external_dependencies: tuple[str, ...] = ()


MODELS: tuple[LocalModel, ...] = (
    LocalModel(
        id="hash-ngram-384-v1",
        name="hash-ngram-384-v1",
        version="1",
        kind="embedding",
        runtime="python-local",
        description_ar="تضمين نصي حتمي 384 بُعداً (hash n-grams) للبحث الدلالي والتوصيات.",
        description_en=(
            "Deterministic 384-dimension text embedding (hash n-grams) for semantic search and recommendations."
        ),
        artifacts=("services/api/app/modules/ai/embeddings.py",),
    ),
    LocalModel(
        id="visual-grid-v1",
        name="visual-grid-v1",
        version="1",
        kind="vision",
        runtime="python-local-pillow",
        description_ar="بصمة بصرية 200 بُعداً من شبكة رمادية وألوان وهيستوغرام وطاقة حواف للبحث بالصورة.",
        description_en=(
            "200-dimension visual fingerprint (grayscale grid, colour blocks, histogram, edge energy) for image search."
        ),
        artifacts=("services/api/app/modules/agents/vision.py",),
    ),
    LocalModel(
        id="weekday-blend-v1",
        name="weekday_blend_v1",
        version="1",
        kind="forecast",
        runtime="python-local",
        description_ar="تنبؤ الطلب بدمج متوسط 7 أيام ومعامل يوم الأسبوع مقابل خط أساس متوسط ثابت.",
        description_en=(
            "Demand forecast blending a 7-day average with weekday factors against a static-average baseline."
        ),
        artifacts=("services/api/app/modules/insights/service.py",),
    ),
    LocalModel(
        id="market-median-pricing-v1",
        name="market_median_pricing_v1",
        version="1",
        kind="pricing",
        runtime="python-local",
        description_ar="مقترحات تسعير بوسيط سوق الفئة والزخم والتغطية بحد ±15% بلا تعديل تلقائي.",
        description_en=(
            "Pricing suggestions from category median, momentum and stock cover, clamped to "
            "±15% and never auto-applied."
        ),
        artifacts=("services/api/app/modules/insights/service.py",),
    ),
    LocalModel(
        id="rules-fraud-v1",
        name="rules_fraud_v1",
        version="1",
        kind="fraud",
        runtime="python-local",
        description_ar="درجات مخاطرة احتيال بقواعد شفافة (حساب جديد، قيمة شاذة، استرداد، وتيرة طلبات) بلا حظر تلقائي.",
        description_en=(
            "Explained fraud risk scores from transparent rules (new account, outlier amount, "
            "refunds, velocity); never auto-blocks."
        ),
        artifacts=("services/api/app/modules/insights/service.py",),
    ),
    LocalModel(
        id="deterministic-planner-v1",
        name="deterministic_planner_v1",
        version="1",
        kind="agents",
        runtime="python-local-state-graph",
        description_ar="مخطط وكلاء حتمي على مشغّل مخطط محلي بقوائم أدوات مسموحة وسجل تنفيذ.",
        description_en=(
            "Deterministic agent planner on a local state-graph runtime with tool allowlists and run traces."
        ),
        artifacts=(
            "services/api/app/modules/agents/graph.py",
            "services/api/app/modules/agents/policies.py",
        ),
    ),
)

_MODELS_BY_ID: dict[str, LocalModel] = {model.id: model for model in MODELS}


def get_model(model_id: str) -> LocalModel | None:
    return _MODELS_BY_ID.get(model_id)


def list_models() -> list[LocalModel]:
    return list(MODELS)


def serialize_model(model: LocalModel) -> dict[str, Any]:
    return {
        "id": model.id,
        "name": model.name,
        "version": model.version,
        "kind": model.kind,
        "runtime": model.runtime,
        "status": model.status,
        "offline": model.offline,
        "description_ar": model.description_ar,
        "description_en": model.description_en,
        "artifacts": list(model.artifacts),
        "external_dependencies": list(model.external_dependencies),
    }


def _cosine(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    norm_left = sum(a * a for a in left) ** 0.5
    norm_right = sum(b * b for b in right) ** 0.5
    if norm_left == 0 or norm_right == 0:
        return 0.0
    return dot / (norm_left * norm_right)


def _png(color: tuple[int, int, int]) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (24, 24), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _verify_embedding() -> dict[str, Any]:
    from app.modules.ai import evaluate as ai_evaluate
    from app.modules.ai.embeddings import embed_text

    first = embed_text("aluminum laptop stand with cooling pad")
    second = embed_text("aluminum laptop stand with cooling pad")
    third = embed_text("fresh oranges and apples basket")
    hybrid = ai_evaluate.evaluate("hybrid")
    keyword = ai_evaluate.evaluate("keyword")
    checks = [
        {"name": "dimension_384", "ok": len(first) == 384, "detail": len(first)},
        {"name": "deterministic", "ok": _cosine(first, second) > 0.999, "detail": round(_cosine(first, second), 4)},
        {"name": "discriminates", "ok": _cosine(first, third) < 0.99, "detail": round(_cosine(first, third), 4)},
        {
            "name": "hybrid_eval_beats_keyword",
            "ok": hybrid["precision_at_3"] >= keyword["precision_at_3"],
            "detail": {"hybrid": hybrid, "keyword": keyword},
        },
    ]
    return {"checks": checks, "metrics": {"hybrid": hybrid, "keyword": keyword}}


def _verify_vision() -> dict[str, Any]:
    from app.modules.agents.vision import VISUAL_DIM, cosine, extract_visual_vector

    red = extract_visual_vector(_png((220, 20, 20)))
    red_again = extract_visual_vector(_png((220, 20, 20)))
    blue = extract_visual_vector(_png((20, 20, 220)))
    checks = [
        {"name": "dimension", "ok": len(red) == VISUAL_DIM, "detail": len(red)},
        {"name": "deterministic", "ok": cosine(red, red_again) > 0.999, "detail": round(cosine(red, red_again), 4)},
        {"name": "discriminates_colours", "ok": cosine(red, blue) < 0.95, "detail": round(cosine(red, blue), 4)},
    ]
    return {"checks": checks, "metrics": {"visual_dimensions": VISUAL_DIM}}


def _verify_forecast() -> dict[str, Any]:
    from app.modules.insights.evaluate import evaluate_forecast

    result = evaluate_forecast()
    blend = result["weekday_blend_v1"]
    baseline = result["naive_last_7_average"]
    checks = [
        {
            "name": "mae_not_worse_than_baseline",
            "ok": blend["mae"] <= baseline["mae"],
            "detail": {"blend": blend["mae"], "baseline": baseline["mae"]},
        },
    ]
    return {"checks": checks, "metrics": result}


def _verify_pricing() -> dict[str, Any]:
    from app.modules.insights.evaluate import evaluate_pricing

    result = evaluate_pricing()
    adaptive = result["inventory_aware_rule"]
    static = result["static_price"]
    checks = [
        {
            "name": "revenue_within_5pct_of_static",
            "ok": adaptive["revenue_egp"] >= static["revenue_egp"] * 0.95,
            "detail": {"adaptive": adaptive["revenue_egp"], "static": static["revenue_egp"]},
        },
        {
            "name": "leftover_reduced",
            "ok": adaptive["leftover_units"] <= static["leftover_units"],
            "detail": {"adaptive": adaptive["leftover_units"], "static": static["leftover_units"]},
        },
    ]
    return {"checks": checks, "metrics": result}


def _verify_fraud() -> dict[str, Any]:
    from app.modules.insights.evaluate import evaluate_fraud

    result = evaluate_fraud()
    rule = result["rule_threshold_50"]
    baseline = result["amount_threshold_500egp"]
    checks = [
        {
            "name": "rule_beats_amount_baseline_f1",
            "ok": rule["f1"] > baseline["f1"],
            "detail": {"rule_f1": rule["f1"], "baseline_f1": baseline["f1"]},
        },
    ]
    return {"checks": checks, "metrics": result}


def _verify_agents() -> dict[str, Any]:
    from app.modules.agents.evaluate import evaluate

    result = evaluate()
    routing = result["routing"]
    policy = result["tool_policy"]
    injection = result["injection"]
    checks = [
        {"name": "routing_accuracy", "ok": routing["accuracy"] >= 0.9, "detail": routing["accuracy"]},
        {
            "name": "no_forbidden_tool_exposure",
            "ok": policy["forbidden_tool_exposures"] == 0,
            "detail": policy["forbidden_tool_exposures"],
        },
        {"name": "injection_f1", "ok": injection["f1"] >= 0.9, "detail": injection["f1"]},
    ]
    return {"checks": checks, "metrics": result}


_VERIFIERS: dict[str, Callable[[], dict[str, Any]]] = {
    "hash-ngram-384-v1": _verify_embedding,
    "visual-grid-v1": _verify_vision,
    "weekday-blend-v1": _verify_forecast,
    "market-median-pricing-v1": _verify_pricing,
    "rules-fraud-v1": _verify_fraud,
    "deterministic-planner-v1": _verify_agents,
}


def verify_model(model_id: str) -> dict[str, Any]:
    """Run the local self-test for one model; raises KeyError for unknown ids."""
    verifier = _VERIFIERS.get(model_id)
    if verifier is None:
        raise KeyError(model_id)
    started = time.perf_counter()
    outcome = verifier()
    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    checks = outcome["checks"]
    return {
        "model_id": model_id,
        "ok": all(check["ok"] for check in checks),
        "checks": checks,
        "metrics": outcome.get("metrics", {}),
        "duration_ms": duration_ms,
        "offline": True,
    }
