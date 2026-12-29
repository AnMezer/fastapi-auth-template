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

## Шаг 3. Администратор и роли

- Быстрый способ: `CREATE_SUPERUSER=True` в `infra/.env` и перезапуск, суперпользователь создаётся из `SUPERUSER_EMAIL`/`SUPERUSER_PASSWORD`.
- Роль `admin` даёт доступ к `/users/all` и чужим профилям целиком; суперпользователь (флаг `is_superuser`) дополнительно может `PATCH` и `DELETE /users/{id}`.
- Создать пользователя из консоли (пароль хешируется, дубликат email - ошибка):

```bash
uv run python -c "import asyncio; from src.services.users import create_user; print(asyncio.run(create_user('admin2@example.com', 'StrongPass123')).id)"
```

- Роли и флаг суперпользователя выдаются по id пользователя (UUID): id виден из вывода команды выше или в БД (`SELECT id, email FROM fullauth_users`).
- Выдать роль `admin` или `user` (вместо `<id>` подставь UUID пользователя):

```bash
uv run python -c "import asyncio; from src.services.users import assign_role; asyncio.run(assign_role('<id>', 'admin'))"
```

- Сделать пользователя суперпользователем (флаг `is_superuser`):

```bash
uv run python -c "import asyncio; from src.services.users import set_superuser; asyncio.run(set_superuser('<id>'))"
```

- Можно сначала зарегистрировать пользователя через `POST /api/v1/auth/register`, затем выдать роль из консоли теми же командами.
- Несуществующий id даёт `UserNotFoundError`, некорректная строка id - `ValueError`; сервис пишет события `user.created`, `user.role_assigned`, `user.superuser_updated`.

## Шаг 4. Профиль и пароль

- `GET /api/v1/users/me` - свой профиль; `PATCH` и `DELETE /api/v1/users/me` не поддерживаются: без токена 401, не суперпользователю 403, суперпользователю 422 (`me` не UUID); `PUT /api/v1/users/me` - 405.
- `POST /api/v1/users/me/change-password` - смена пароля (`current_password`, `new_password`): 200 и старые сессии завершаются, 400 при неверном текущем, 422 при невалидном новом.
- Суперпользователь не может снять `is_active` с собственного аккаунта: `PATCH /api/v1/users/{свой_id}` с `is_active=false` даёт 400.
- `GET /api/v1/users/{user_id}` для чужого профиля обычному пользователю отдаёт `UserPublicRead` только с `id`; схема демонстрационная, под задачу её можно сузить или заменить.
- Сообщения собственных ошибок на русском; ответы 401/403/429 от `fastapi_fullauth` приходят на английском, это ожидаемо.

## Шаг 5. Проверки

Тесты, линтеры, pre-commit, миграции и CI описаны в [DEV.md](DEV.md).

## Шаг 6. Своя ручка и сущность

- Ручка: создай router в `src/api/endpoints/` и подключи его в `main_router` (`src/api/endpoints/__init__.py`).
- Сущность: модель от `Base` (`src/core/base_model.py`) в `src/models/`, экспорт модели в `src/models/__init__.py` (иначе Alembic её не увидит), схемы в `src/schemas/`, CRUD от `CRUDBase` (`src/crud/base.py`), затем `uv run alembic revision --autogenerate -m "..."`.
- При изменении своей сущности бери объект через `CRUDBase.get(..., for_update=True)` в той же сессии; `update` и `delete` отдельную блокировку не берут.
- Тесты: happy path и ошибка; для нового функционала API - два набора: HTTP-контракт и проверка сохранения напрямую в БД, плюс невалидные входы по умолчанию (NaN/null/пустые/нестроковые/лишние поля/битый JSON) с 4xx и без побочных эффектов.

## Структура

- `src/api/` - зависимости и ручки.
- `src/services/` - настройка fastapi-fullauth, системные сервисы, бизнес-логика.
- `src/core/` - настройки, БД, логирование, healthcheck.
- `src/models/`, `src/schemas/`, `src/crud/`, `src/exceptions/` - модели, схемы, CRUD, ошибки.
- `src/migrations/` - миграции Alembic.
- `tests/` - unit- и API-тесты.
- `infra/` - `docker-compose.yml` и env-файлы.
