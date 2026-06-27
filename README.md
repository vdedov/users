# Users Service

User identity and access management microservice.

**Stack:** Python 3.12 · FastAPI · PostgreSQL 16 · Redis 7 · JWT (HS256)

## Quick Start

```bash
cp .env.example .env
# Set DATABASE_URL, REDIS_URL, and SECRET_KEY in .env

python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload
```

Swagger UI: http://localhost:8000/docs

## Docker

```bash
docker compose up --build
```

## Tests

```bash
pytest -v
# or in Docker:
docker compose -f docker-compose.test.yml run --rm tests
```

See `users-service.md` for full documentation.
