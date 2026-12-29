# Разработка: тесты, проверки, миграции

## Тесты

- `uv run pytest` - весь набор; в режиме `postgres` Testcontainers сам поднимает Postgres в Docker.
- `DB_BACKEND=sqlite uv run pytest` - то же без Docker (база во временной папке).
- `uv run pytest -q --cov=src --cov-report=term-missing` - прогон с покрытием; порог в `[tool.coverage.report] fail_under = 80`, фактическое покрытие около 99%.
- Redis тестам не нужен: blacklist подменяется in-memory, базовая фикстура `fullauth` отключает rate limiter и lockout; реальная проводка лимитов проверяется в `tests/api/test_rate_limit_lockout.py`, таблицы `fullauth_*` чистятся перед каждым тестом.
- `tests/unit/` - прямые тесты внутренностей, `tests/api/` - HTTP-тесты через ASGI.
- По умолчанию тесты ручек и работы с БД проверяют невалидные входы (NaN/Infinity, null, пустые строки, нестроковые типы, лишние и слишком длинные значения, битый JSON) и отсутствие побочных эффектов; новый функционал API покрывается через HTTP и проверкой сохранения напрямую в БД.

## Линтеры и типы

- `uv run ruff check` - линтер, автофикс: `uv run ruff check --fix`.
- `uv run ruff format --check` - проверка формата, форматирование: `uv run ruff format`.
- `uv run pyright` - проверка типов, ошибок быть не должно.

## pre-commit

- `pre-commit` в dev-зависимостях (`uv sync`), но git-хук включается отдельно в каждом клоне: `uv run pre-commit install`.
- Прогнать вручную по всем файлам: `uv run pre-commit run --all-files`.
- Хуки: `ruff check --fix`, `ruff format`, `pyright`; тесты в хуки не входят.

## Docker

- Запуск сервисов из профилей: `docker compose -f infra/docker-compose.yml up -d`.
- Остановка: `docker compose -f infra/docker-compose.yml down`; команда `down -v` удаляет тома `pgdata` и `redisdata` вместе с локальными данными, не используйте ее.
- Порты БД и Redis проброшены только на `127.0.0.1`; для доступа с других машин меняйте `infra/docker-compose.yml` осознанно.

## Миграции

- Применить: `uv run alembic upgrade head`.
- Новые модели класть в `src/models/` и экспортировать в `src/models/__init__.py`: `src/migrations/env.py` импортирует пакет целиком, иначе автогенерация и `alembic check` модель не увидят.
- Создать после правки моделей: `uv run alembic revision --autogenerate -m "short description"`, затем просмотреть файл.
- `tests/unit/test_migrations.py` проверяет `upgrade head` на временной SQLite и `alembic check`: расхождение моделей и миграций роняет тест.
- Имена индексов и констрейнтов задаёт `naming_convention` в `src/core/base_model.py`.

## CI

- Файл `.github/workflows/ci.yml`: `push` в `main` и `pull_request`, изменения только в `README.md` пропускаются.
- По умолчанию выключен: job идёт только при переменной репозитория `CI_ENABLED=true` (Settings, Secrets and variables, Actions, вкладка Variables).
- Шаги: `uv sync --frozen`, копирование `infra/.env.example` в `infra/.env`, `ruff check`, `ruff format --check`, `pyright`, `uv run pytest -q --cov=src --cov-report=term-missing`.
- Postgres для тестов поднимается через Testcontainers на раннере, Redis не нужен; `concurrency` отменяет устаревшие запуски.
