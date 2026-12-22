import asyncio
import random
import uuid
from typing import Any
from urllib.parse import urlparse

from peewee import fn
from playhouse.pwasyncio import (
    AsyncMySQLDatabase,
    AsyncPostgresqlDatabase,
    AsyncSqliteDatabase,
)

from common.base import Benchmark
from peewee_bench.models import User, Post, Tag, PostTag


# Same connection ceiling as the SQLAlchemy and Oxyde benchmarks.
POOL_SIZE = 20


class PeeweeBenchmark(Benchmark):
    """Benchmark implementation for Peewee ORM (playhouse.pwasyncio)."""

    name = "peewee"
    is_async = True

    def __init__(self):
        self.db = None

    # =========================================================================
    # Lifecycle
    # =========================================================================

    async def setup(self, db_url: str) -> None:
        """Create a pooled async database and bind the models to it."""
        url = urlparse(db_url)
        if url.scheme == "sqlite":
            self.db = AsyncSqliteDatabase(
                db_url.removeprefix("sqlite://"),
                pool_size=POOL_SIZE,
                pragmas={"foreign_keys": 1},
            )
        elif url.scheme == "mysql":
            self.db = AsyncMySQLDatabase(
                url.path.lstrip("/"),
                user=url.username,
                password=url.password,
                host=url.hostname,
                port=url.port or 3306,
                pool_size=POOL_SIZE,
            )
        elif url.scheme.startswith("postgres"):
            self.db = AsyncPostgresqlDatabase(db_url, pool_size=POOL_SIZE)
        else:
            raise ValueError(f"Unsupported database URL: {db_url}")

        self.db.bind([User, Post, Tag, PostTag])

    async def teardown(self) -> None:
        """Close the connection pool."""
        if self.db:
            await self.db.close_pool()
            self.db = None

    async def clean_data(self) -> None:
        """Clear all data from tables."""
        for model in (PostTag, Post, Tag, User):
            await model.delete().aexecute()

    # =========================================================================
    # CRUD Operations
    # =========================================================================

    async def insert_single(self) -> int:
        """Insert a single User record."""
        user = await User.acreate(
            name="TestUser",
            email=f"test_{uuid.uuid4().hex}@example.com",
            age=25,
        )
        return user.id

    async def insert_bulk(self, count: int) -> list[int]:
        """Insert multiple User records at once."""
        batch_id = uuid.uuid4().hex[:8]
        rows = [
            {
                "name": f"BulkUser{i}",
                "email": f"bulk_{batch_id}_{i}@example.com",
                "age": 20 + i % 50,
            }
            for i in range(count)
        ]
        await User.insert_many(rows).aexecute()
        # Placeholders, since insert_many does not return IDs on every backend.
        return list(range(count))

    async def select_pk(self, pk: int) -> Any:
        """Select a single User by primary key."""
        return await User.aget_by_id(pk)

    async def select_filter(self) -> list:
        """Select all Users where age >= 18."""
        return await self.db.list(User.select().where(User.age >= 18))

    async def update_single(self, pk: int) -> None:
        """Update a single User's name."""
        await User.update(name="Updated").where(User.id == pk).aexecute()

    async def update_bulk(self) -> int:
        """Update all Users with age < 18 to set is_active=False."""
        query = User.update(is_active=False).where(User.age < 18)
        return await query.aexecute()

    async def delete_single(self, pk: int) -> None:
        """Delete a single User by primary key."""
        await User.adelete_by_id(pk)

    # =========================================================================
    # Queries
    # =========================================================================

    async def filter_simple(self) -> list:
        """Filter Users WHERE name = 'User0'."""
        return await self.db.list(User.select().where(User.name == "User0"))

    async def filter_complex(self) -> list:
        """Complex filter: (age >= 18 AND is_active) OR name LIKE 'A%'."""
        query = User.select().where(
            ((User.age >= 18) & (User.is_active == True))
            | (User.name % "A%")
        )
        return await self.db.list(query)

    async def filter_in(self, ids: list[int]) -> list:
        """Filter Users WHERE id IN (...)."""
        return await self.db.list(User.select().where(User.id.in_(ids)))

    async def order_limit(self) -> list:
        """Order by created_at DESC and limit to 10 rows."""
        query = User.select().order_by(User.created_at.desc()).limit(10)
        return await self.db.list(query)

    async def aggregate_count(self) -> int:
        """Count all Users."""
        return await self.db.count(User.select())

    async def aggregate_mixed(self) -> dict:
        """Multiple aggregates: COUNT, AVG(age), MAX(age)."""
        query = User.select(fn.COUNT(User.id), fn.AVG(User.age), fn.MAX(User.age))
        count, avg_age, max_age = await self.db.run(query.scalar, as_tuple=True)
        return {
            "count": count or 0,
            "avg_age": float(avg_age) if avg_age else 0.0,
            "max_age": max_age or 0,
        }

    # =========================================================================
    # Relations
    # =========================================================================

    async def join_simple(self) -> list:
        """Join Posts with Users."""
        return await self.db.list(Post.select(Post, User).join(User))

    async def join_filter(self) -> list:
        """Join Posts with Users WHERE user.age >= 18."""
        query = Post.select(Post, User).join(User).where(User.age >= 18)
        return await self.db.list(query)

    async def prefetch_related(self) -> list:
        """Load Users with their Posts (avoid N+1)."""
        return await self.db.aprefetch(User.select(), Post.select())

    async def nested_prefetch(self) -> list:
        """Load Users -> Posts -> Tags."""
        return await self.db.aprefetch(
            User.select(), Post.select(), PostTag.select(), Tag.select()
        )

    # =========================================================================
    # Concurrent
    # =========================================================================

    async def concurrent_select(self, concurrency: int) -> list:
        """Run multiple SELECT queries concurrently."""
        # gather() runs each query in its own task, and pwasyncio gives each
        # task its own pooled connection.
        pks = [random.randint(1, 1000) for _ in range(concurrency)]
        return await asyncio.gather(*(User.aget_by_id(pk) for pk in pks))
