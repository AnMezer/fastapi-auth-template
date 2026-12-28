# Разработка: тесты, проверки, миграции

## Тесты

- `uv run pytest` - весь набор; в режиме `postgres` Testcontainers сам поднимает Postgres в Docker.
- `DB_BACKEND=sqlite uv run pytest` - то же без Docker (база во временной папке).
- `uv run pytest -q --cov=src --cov-report=term-missing` - прогон с покрытием.
- Redis тестам не нужен: blacklist, lockout и rate limit подменяются in-memory, таблицы `fullauth_*` чистятся перед каждым тестом.
- `tests/unit/` - прямые тесты внутренностей, `tests/api/` - HTTP-тесты через ASGI.

## Линтеры и типы

- `uv run ruff check` - линтер, автофикс: `uv run ruff check --fix`.
- `uv run ruff format --check` - проверка формата, форматирование: `uv run ruff format`.
- `uv run pyright` - проверка типов, ошибок быть не должно.

## pre-commit

- `pre-commit` в dev-зависимостях (`uv sync`), но git-хук включается отдельно в каждом клоне: `uv run pre-commit install`.
- Прогнать вручную по всем файлам: `uv run pre-commit run --all-files`.
- Хуки: `ruff check --fix`, `ruff format`, `pyright`; тесты в хуки не входят.

## Миграции

- Применить: `uv run alembic upgrade head`.
- Новые модели класть в `src/models/` и экспортировать в `src/models/__init__.py`: `src/migrations/env.py` импортирует пакет целиком, иначе автогенерация и `alembic check` модель не увидят.
- Создать после правки моделей: `uv run alembic revision --autogenerate -m "short description"`, затем просмотреть файл.
- `tests/unit/test_migrations.py` проверяет `upgrade head` на временной SQLite и `alembic check`: расхождение моделей и миграций роняет тест.
- Имена индексов и констрейнтов задаёт `naming_convention` в `src/core/base_model.py`.

## CI

- Файл `.github/workflows/ci.yml`: `push` в `main` и `pull_request`, изменения только в `README.md` пропускаются.
- По умолчанию выключен: job идёт только при переменной репозитория `CI_ENABLED=true` (Settings, Secrets and variables, Actions, вкладка Variables).
- Шаги: `uv sync --frozen`, копирование `infra/.env.example` в `infra/.env`, `ruff check`, `ruff format --check`, `pyright`, `pytest --cov=src -q`.
- Postgres для тестов поднимается через Testcontainers на раннере, Redis не нужен; `concurrency` отменяет устаревшие запуски.
