"""Shared Alembic env: DB URL from LOCKDRESS_DB_URL, online mode only."""
import os

from alembic import context
from sqlalchemy import create_engine, pool


def run() -> None:
    engine = create_engine(os.environ["LOCKDRESS_DB_URL"], poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()
