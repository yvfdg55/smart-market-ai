"""Rebuild the product embedding index.

Usage: ``python -m app.modules.ai.reindex`` (needs the same SMA_* environment as the API).
"""

from __future__ import annotations

import asyncio

from app.core.db import dispose_engine, get_sessionmaker
from app.modules.ai.service import reindex_all_products


async def run() -> int:
    async with get_sessionmaker()() as session:
        indexed = await reindex_all_products(session)
        await session.commit()
    return indexed


async def main() -> None:
    try:
        indexed = await run()
        print(f"indexed {indexed} products")
    finally:
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
