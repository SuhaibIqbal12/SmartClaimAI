import os
from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


class Database:
    def __init__(self, url=None, *, testing=False):
        url = url or os.environ["SMARTCLAIM_DATABASE_URL"]
        parsed = make_url(url)
        if not testing and parsed.drivername != "mysql+pymysql":
            raise ValueError("Product mode requires mysql+pymysql and a migrated MySQL database")
        options = dict(pool_pre_ping=True, hide_parameters=True)
        if parsed.get_backend_name() == "sqlite":
            options.update(connect_args={"check_same_thread": False}, poolclass=StaticPool)
        else:
            options.update(pool_recycle=1800, pool_size=5, max_overflow=5, pool_timeout=5,
                           connect_args={"connect_timeout": 5, "read_timeout": 10, "write_timeout": 10})
        self.engine = create_engine(url, **options)
        if parsed.get_backend_name() == "sqlite":
            @event.listens_for(self.engine, "connect")
            def foreign_keys(connection, _):
                connection.execute("PRAGMA foreign_keys=ON")
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    def close(self):
        self.engine.dispose()
