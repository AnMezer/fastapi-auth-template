# FastAPI Auth Template

Шаблон проекта на FastAPI с готовой системой аутентификации и авторизации на базе `fastapi-fullauth`.

## Стек
- Python 3.13
- FastAPI
- SQLAlchemy
- Alembic
- FastAPI-Fullauth
- uv
- Docker / Docker Compose (опционально)
- PostgreSQL или SQLite
- Redis (опционально)

## Требования
- `uv`
- `docker`, `docker compose` (нужны для режима с PostgreSQL и для тестов в этом режиме)

## Запуск проекта

Режим выбирается в `infra/.env`:

- полный: PostgreSQL в контейнере и Redis-бэкенды `fastapi_fullauth`
  (`DB_BACKEND=postgres`, `REDIS_ENABLED=True`, `COMPOSE_PROFILES=postgres,redis`);
- минимальный: SQLite-файл и in-memory бэкенды, без контейнеров
  (`DB_BACKEND=sqlite`, `SQLITE_DB_PATH=db.sqlite3`, `REDIS_ENABLED=False`, `COMPOSE_PROFILES=`).

`DATABASE_URL` и `REDIS_URL` в env не задаются: они вычисляются в настройках из `POSTGRES_*`
и `REDIS_*` (для sqlite URL строится из `SQLITE_DB_PATH`, при `REDIS_ENABLED=False` адрес
Redis не нужен).

1. Настройка окружения:
   Скопируйте файл с примером переменных окружения и заполните необходимые значения.
   ```bash
   cp infra/.env.example infra/.env
   ```
2. Установка зависимостей:
   ```bash
   uv sync
   ```
3. Инфраструктура (только для полного режима; поднимает сервисы из `COMPOSE_PROFILES`):
   ```bash
   docker compose -f infra/docker-compose.yml up -d
   ```
4. Применение миграций:
   ```bash
   uv run alembic upgrade head
   ```
5. Запуск приложения:
   ```bash
   uv run uvicorn src.main:app --reload --port 8001
   ```

Документация API доступна по адресу: http://127.0.0.1:8001/docs

## Тесты

```bash
uv run pytest
```

В режиме postgres тесты поднимают Postgres в Docker-контейнере автоматически (testcontainers,
образ, как в `infra/docker-compose.yml`): нужен запущенный Docker, поднимать `docker compose`
перед тестами не требуется. В режиме sqlite Docker не нужен (база создаётся во временной
папке):

```bash
DB_BACKEND=sqlite uv run pytest
```

Redis для тестов не требуется: blacklist, lockout и rate limit в тестах подменяются in-memory
реализациями. Таблицы `fullauth_*` очищаются перед каждым тестом.

