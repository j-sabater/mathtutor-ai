#!/usr/bin/env python3
"""Runner de migraciones Cypher (envoltorio fino sobre ``mathtutor.graph.migrations``)."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from returns.result import Failure  # noqa: E402

from mathtutor.core.config import settings  # noqa: E402
from mathtutor.core.logging import get_logger, setup_logging  # noqa: E402
from mathtutor.graph.migrations import apply_migrations  # noqa: E402
from mathtutor.graph.session import close_neo4j, get_session_manager, init_neo4j  # noqa: E402

logger = get_logger(__name__)

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


async def main() -> int:
    setup_logging()
    await init_neo4j()
    try:
        result = await apply_migrations(
            get_session_manager().driver, settings.neo4j_database, MIGRATIONS_DIR
        )
    finally:
        await close_neo4j()
    if isinstance(result, Failure):
        logger.error("migrations_failed", error=result.failure().message)
        return 1
    logger.info("migrations_completed", applied=result.unwrap())
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
