"""FastAPI dependencies, overridable in tests."""

from collections.abc import AsyncIterator

from arq import ArqRedis, create_pool
from arq.connections import RedisSettings

from hireagent.config import settings
from hireagent.graph.deps import Deps


def get_graph_deps() -> Deps:
    from hireagent.graph.runtime import default_deps

    return default_deps()


async def get_redis() -> AsyncIterator[ArqRedis]:
    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    try:
        yield redis
    finally:
        await redis.aclose()
