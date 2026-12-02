"""Alembic environment configuration for ROB RUN Intelligence."""

from __future__ import annotations

from alembic import context
from sqlalchemy import engine_from_config, event, pool

from rob_run.storage.database import DatabaseConfig
from rob_run.storage.orm import Base

config = context.config
x_args = context.get_x_argument(as_dictionary=True)
if "sqlalchemy.url" in x_args:
    config.set_main_option("sqlalchemy.url", x_args["sqlalchemy.url"].replace("%", "%%"))
elif not config.get_main_option("sqlalchemy.url"):
    config.set_main_option("sqlalchemy.url", DatabaseConfig().url.replace("%", "%%"))
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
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
    """Run migrations in 'online' mode."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    # Real BEGIN/COMMIT around DDL, so an interrupted migration leaves the old schema intact.
    event.listen(connectable, "connect", lambda dbapi, _: setattr(dbapi, "isolation_level", None))
    event.listen(connectable, "begin", lambda conn: conn.exec_driver_sql("BEGIN IMMEDIATE"))
    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata, transactional_ddl=True
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
