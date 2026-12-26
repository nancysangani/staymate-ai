"""Alembic environment. The database URL comes from DATABASE_URL."""

from alembic import context
from dotenv import load_dotenv
from sqlalchemy import create_engine, pool

from app.core.config import get_settings
from app.db.models import Base
from app.db.session import connection_settings


def database_url() -> str:
    # Tests pass the URL directly.
    url = context.config.attributes.get("database_url")
    if url:
        return url

    load_dotenv()
    setting = get_settings().database_url
    if setting is None:
        raise RuntimeError("DATABASE_URL is not set.")
    return setting.get_secret_value()


url, tls_args = connection_settings(database_url(), get_settings())
engine = create_engine(url, connect_args=tls_args, poolclass=pool.NullPool)

with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
