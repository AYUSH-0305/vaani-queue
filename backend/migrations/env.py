from alembic import context

from vaani.config import get_settings
from vaani.db import make_engine
from vaani.models import Base

url = context.config.get_main_option("sqlalchemy.url") or get_settings().database_url

with make_engine(url).connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
