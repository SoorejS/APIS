from logging.config import fileConfig
from sqlalchemy import engine_from_config
from sqlalchemy import pool
from alembic import context
import sys, os

# Add project root so backend package is importable
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from backend.db.database import Base
from backend.models import models  # noqa: F401 – imports all models so alembic sees them
from backend.core.config import settings

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Override sqlalchemy.url from settings (reads .env)
config.set_main_option("sqlalchemy.url", settings.SQLALCHEMY_DATABASE_URI.replace("%", "%%"))

target_metadata = Base.metadata


def compare_types(context, inspected_column, metadata_column, inspected_type, metadata_type):
    # Old SQLite migrations used PostgreSQL UUID, reflected as NUMERIC. UUID binding is unchanged.
    from sqlalchemy import Numeric, Uuid

    if (
        context.dialect.name == "sqlite"
        and isinstance(inspected_type, Numeric)
        and isinstance(metadata_type, Uuid)
    ):
        return False
    return None


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=connection.dialect.name == "sqlite",
            compare_type=compare_types,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
