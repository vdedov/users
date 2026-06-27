# Migrations Reference

Alembic async configuration and migration workflow for the `users` service.

---

## `alembic/env.py` — async setup

```python
import asyncio
from logging.config import fileConfig

from sqlalchemy.ext.asyncio import create_async_engine
from alembic import context

# Import Base with all models registered
from app.db.base import Base
from app.core.config import settings

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

def run_migrations_offline() -> None:
    url = settings.DATABASE_URL
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()

def do_run_migrations(connection):
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()

async def run_migrations_online() -> None:
    connectable = create_async_engine(settings.DATABASE_URL)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()

if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
```

---

## `alembic.ini` — key setting

```ini
[alembic]
script_location = alembic
# URL is read from env.py via settings — leave blank here
sqlalchemy.url =
```

---

## Migration Commands

```bash
# Create a new auto-generated migration
alembic revision --autogenerate -m "add users table"

# Apply all pending migrations
alembic upgrade head

# Roll back the last migration
alembic downgrade -1

# Roll back to a specific revision
alembic downgrade <revision_id>

# Show current revision
alembic current

# Show migration history
alembic history --verbose
```

---

## When to create a migration

Always create a new migration when:
- Adding a new model (`User`, `Resource`, `Permission`)
- Adding, renaming, or removing a column
- Adding or removing an index or unique constraint
- Changing a column type or nullability

Never edit an existing migration that has already been applied to any environment.

---

## `pyproject.toml` — Alembic dependency

```toml
[project]
dependencies = [
    ...
    "alembic>=1.13.0",
]
```

## Dockerfile migration step

```dockerfile
# Run migrations before starting the app
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
```
