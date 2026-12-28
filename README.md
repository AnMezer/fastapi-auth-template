# FastAPI Auth Template

Шаблон бэкенда на FastAPI с готовой аутентификацией и авторизацией на `fastapi-fullauth`: регистрация, вход, refresh-токены, роли и суперпользователь уже работают, новый проект стартует не с нуля.

## Стек

- Python 3.13
- FastAPI
- SQLAlchemy 2 (async)
- Alembic
- fastapi-fullauth
- uv
- PostgreSQL или SQLite
- Redis (опционально)
- Docker (опционально)

## Требования

- `uv`
- `git`
- `docker` и `docker compose` - только для режима PostgreSQL (для SQLite не нужны).

## Запуск

```bash
cp infra/.env.example infra/.env                  # 1. настройки
uv sync                                           # 2. зависимости
docker compose -f infra/docker-compose.yml up -d  # 3. только для PostgreSQL
uv run alembic upgrade head                       # 4. миграции
uv run uvicorn src.main:app --reload --port 8001  # 5. запуск
```

Swagger UI: <http://127.0.0.1:8001/docs>.

Минимальный режим без Docker: в `infra/.env` указать `DB_BACKEND=sqlite`, `SQLITE_DB_PATH=db.sqlite3`, `REDIS_ENABLED=False`, `COMPOSE_PROFILES=` и пропустить шаг 3.

## Тесты

```bash
uv run pytest                    # Postgres поднимается в Docker автоматически
DB_BACKEND=sqlite uv run pytest  # без Docker
```

## Документация

- [Docs/README.md](Docs/README.md) - подробнее о проекте, запуске и структуре.
- [Docs/ENV.md](Docs/ENV.md) - как заполнить `infra/.env` и зачем каждая переменная.
- [Docs/DEV.md](Docs/DEV.md) - тесты, линтеры, pre-commit, миграции, CI.

