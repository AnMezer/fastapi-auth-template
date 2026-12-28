# Документация

Пошаговое дополнение к корневому [README](../README.md): если быстрый старт непонятен, ответ ниже или в файлах-шагах.

## Зачем проект

- Готовая авторизация: регистрация, вход, refresh и logout (`/api/v1/auth/*`), refresh-токены ротируются.
- Готовая работа с пользователями: профиль, смена пароля, список и управление (`/api/v1/users/*`), доступ по роли `admin` и флагу суперпользователя.
- База для своего API: слои `api`, `services`, `crud`, `models`, `schemas`, `core`, миграции Alembic, тесты, линтеры, CI.
- Два режима инфраструктуры: PostgreSQL и Redis (полный) или SQLite и in-memory бэкенды (минимальный, без Docker).

## Шаг 1. Настройки

Скопируй `infra/.env.example` в `infra/.env`; что за переменные, в каком виде и зачем, описано в [ENV.md](ENV.md).

## Шаг 2. Запуск

```bash
uv sync
docker compose -f infra/docker-compose.yml up -d   # только полный режим
uv run alembic upgrade head
uv run uvicorn src.main:app --reload --port 8001
```

- `docker compose` поднимает только сервисы из `COMPOSE_PROFILES` (пусто - ничего).
- Миграции создают таблицы `fullauth_*`; при `CREATE_SUPERUSER=True` на старте создаётся суперпользователь из `SUPERUSER_*`.
- Swagger UI: `/docs`, OpenAPI: `/openapi.json`, отключается через `ENABLE_DOCS=False`.
- Healthcheck: `GET /health` отвечает 200, если БД доступна (и Redis при `REDIS_ENABLED=True`), иначе 503.

## Шаг 3. Проверки

Тесты, линтеры, pre-commit, миграции и CI описаны в [DEV.md](DEV.md).

## Шаг 4. Своя ручка и сущность

- Ручка: создай router в `src/api/endpoints/` и подключи его в `main_router` (`src/api/endpoints/__init__.py`).
- Сущность: модель от `Base` (`src/core/base_model.py`) в `src/models/`, экспорт модели в `src/models/__init__.py` (иначе Alembic её не увидит), схемы в `src/schemas/`, CRUD от `CRUDBase` (`src/crud/base.py`), затем `uv run alembic revision --autogenerate -m "..."`.
- Тесты: happy path и хотя бы одна ошибка (`tests/api/` для HTTP, `tests/unit/` для внутренностей).

## Структура

- `src/api/` - зависимости и ручки.
- `src/services/` - настройка fastapi-fullauth, системные сервисы, бизнес-логика.
- `src/core/` - настройки, БД, логирование, healthcheck.
- `src/models/`, `src/schemas/`, `src/crud/`, `src/exceptions/` - модели, схемы, CRUD, ошибки.
- `src/migrations/` - миграции Alembic.
- `tests/` - unit- и API-тесты.
- `infra/` - `docker-compose.yml` и env-файлы.
