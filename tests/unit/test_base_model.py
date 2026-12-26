from sqlalchemy.orm import Mapped, mapped_column

from src.core.base_model import Base


class OrderItem(Base):
    """Модель без __tablename__: имя таблицы генерируется из имени класса."""

    title: Mapped[str] = mapped_column()


class Category(Base):
    """Модель с окончанием на y: множественное число через ies."""

    title: Mapped[str] = mapped_column()


class Box(Base):
    """Модель с окончанием на x: множественное число через es."""

    title: Mapped[str] = mapped_column()


class ExplicitName(Base):
    """Модель с явным __tablename__: автогенерация не применяется."""

    __tablename__ = 'custom_table'

    title: Mapped[str] = mapped_column()


class AbstractThing(Base):
    """Абстрактная модель: своей таблицы и __tablename__ не получает."""

    __abstract__ = True

    title: Mapped[str] = mapped_column()


class Payment(AbstractThing):
    """Наследник абстрактной модели получает имя таблицы по своему классу."""


def test_table_name_generated_from_class_name() -> None:
    """__tablename__: CamelCase в snake_case и множественное число."""
    assert OrderItem.__tablename__ == 'order_items'


def test_table_name_plural_rules() -> None:
    """Окончания y и x дают ies и es."""
    assert Category.__tablename__ == 'categories'
    assert Box.__tablename__ == 'boxes'


def test_explicit_tablename_is_kept() -> None:
    """Явно заданный __tablename__ не перетирается."""
    assert ExplicitName.__tablename__ == 'custom_table'


def test_abstract_class_gets_no_table() -> None:
    """У абстрактного класса нет ни таблицы, ни сгенерированного __tablename__."""
    assert '__tablename__' not in AbstractThing.__dict__
    assert not hasattr(AbstractThing, '__table__')


def test_abstract_subclass_generates_own_table_name() -> None:
    """Наследник абстрактной модели получает своё имя таблицы."""
    assert Payment.__tablename__ == 'payments'
