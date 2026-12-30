"""Smart Market API application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.core.config import Settings, get_settings
from app.core.db import dispose_engine
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import MetricsMiddleware, RequestContextMiddleware, SessionCommitMiddleware
from app.modules.addresses.router import router as addresses_router
from app.modules.admin.router import router as admin_router
from app.modules.agents import models as _agent_models  # noqa: F401 - registers tables on Base.metadata
from app.modules.agents.router import router as agents_router
from app.modules.agents.router import visual_router as agents_visual_router
from app.modules.ai.router import router as ai_router
from app.modules.analytics.router import router as analytics_router
from app.modules.audit import models as _audit_models  # noqa: F401 - registers tables on Base.metadata
from app.modules.cart.router import router as cart_router
from app.modules.catalog.router import public_router as catalog_public_router
from app.modules.catalog.router import seller_router as catalog_seller_router
from app.modules.health.router import api_router as health_api_router
from app.modules.health.router import close_redis
from app.modules.health.router import router as health_router
from app.modules.identity.router import router as identity_router
from app.modules.insights.router import admin_router as insights_admin_router
from app.modules.insights.router import seller_router as insights_seller_router
from app.modules.inventory import models as _inventory_models  # noqa: F401 - registers tables
from app.modules.ledger import models as _ledger_models  # noqa: F401 - registers tables
from app.modules.media.router import router as media_router
from app.modules.models.router import router as models_router
from app.modules.notifications.router import router as notifications_router
from app.modules.orders.router import customer_router as orders_customer_router
from app.modules.orders.router import seller_router as orders_seller_router
from app.modules.promotions.router import admin_router as promotions_admin_router
from app.modules.promotions.router import seller_router as promotions_seller_router
from app.modules.questions.router import public_router as questions_public_router
from app.modules.questions.router import seller_router as questions_seller_router
from app.modules.reviews.router import admin_router as reviews_admin_router
from app.modules.reviews.router import mine_router as reviews_mine_router
from app.modules.reviews.router import router as reviews_router
from app.modules.reviews.router import seller_router as reviews_seller_router
from app.modules.search.router import public_router as search_public_router
from app.modules.search.router import similar_router as search_similar_router
from app.modules.stores.router import router as stores_router
from app.modules.tickets.router import router as tickets_router
from app.modules.wishlist.router import router as wishlist_router

logger = logging.getLogger("smart_market")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await close_redis()
    await dispose_engine()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI application for the given settings."""
    settings = settings or get_settings()
    if settings.environment != "test":
        configure_logging(settings.log_level, json_format=settings.log_format != "text")
    docs_enabled = not settings.is_production

    app = FastAPI(
        title=settings.app_name,
        version=settings.version,
        debug=False,
        docs_url="/docs" if docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs_enabled else None,
        lifespan=lifespan,
    )
    register_exception_handlers(app)

    allowed_hosts = list(settings.allowed_hosts)
    if settings.environment == "test":
        allowed_hosts.append("testserver")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)
    app.add_middleware(RequestContextMiddleware, request_id_header=settings.request_id_header)
    app.add_middleware(MetricsMiddleware)
    app.add_middleware(SessionCommitMiddleware)

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Content-Type", "X-CSRF-Token", "X-Request-ID"],
        )

    app.include_router(health_router)
    app.include_router(health_api_router, prefix=settings.api_prefix)
    app.include_router(identity_router, prefix=settings.api_prefix)
    app.include_router(stores_router, prefix=settings.api_prefix)
    app.include_router(admin_router, prefix=settings.api_prefix)
    app.include_router(models_router, prefix=settings.api_prefix)
    app.include_router(media_router, prefix=settings.api_prefix)
    app.include_router(catalog_public_router, prefix=settings.api_prefix)
    app.include_router(catalog_seller_router, prefix=settings.api_prefix)
    app.include_router(cart_router, prefix=settings.api_prefix)
    app.include_router(orders_customer_router, prefix=settings.api_prefix)
    app.include_router(orders_seller_router, prefix=settings.api_prefix)
    app.include_router(promotions_admin_router, prefix=settings.api_prefix)
    app.include_router(promotions_seller_router, prefix=settings.api_prefix)
    app.include_router(notifications_router, prefix=settings.api_prefix)
    app.include_router(tickets_router, prefix=settings.api_prefix)
    app.include_router(wishlist_router, prefix=settings.api_prefix)
    app.include_router(reviews_router, prefix=settings.api_prefix)
    app.include_router(reviews_mine_router, prefix=settings.api_prefix)
    app.include_router(reviews_seller_router, prefix=settings.api_prefix)
    app.include_router(reviews_admin_router, prefix=settings.api_prefix)
    app.include_router(addresses_router, prefix=settings.api_prefix)
    app.include_router(questions_public_router, prefix=settings.api_prefix)
    app.include_router(questions_seller_router, prefix=settings.api_prefix)
    app.include_router(analytics_router, prefix=settings.api_prefix)
    app.include_router(insights_seller_router, prefix=settings.api_prefix)
    app.include_router(insights_admin_router, prefix=settings.api_prefix)
    app.include_router(ai_router, prefix=settings.api_prefix)
    app.include_router(agents_router, prefix=settings.api_prefix)
    app.include_router(agents_visual_router, prefix=settings.api_prefix)
    app.include_router(search_public_router, prefix=settings.api_prefix)
    app.include_router(search_similar_router, prefix=settings.api_prefix)

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        # Scraped internally by Prometheus only; never proxied by nginx.
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
