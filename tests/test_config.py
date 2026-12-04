import config

CNF = """[client]
user = s99999
password = 'p@ss:w/rd%x'
disable-ssl = true
"""


def _cnf(tmp_path, text=CNF):
    path = tmp_path / "replica.my.cnf"
    path.write_text(text)
    return str(path)


def test_reads_replica_cnf(tmp_path):
    assert config.read_replica_cnf(_cnf(tmp_path)) == ("s99999", "p@ss:w/rd%x")
    assert config.read_replica_cnf(str(tmp_path / "missing.cnf")) is None
    assert config.read_replica_cnf(_cnf(tmp_path, "[client]\nuser = s1\n")) is None


def test_toolsdb_url(tmp_path, monkeypatch):
    monkeypatch.delenv("TOOLSDB_DATABASE", raising=False)
    monkeypatch.delenv("TOOLSDB_HOST", raising=False)
    url = config.toolsdb_url(_cnf(tmp_path))
    # Special characters in the password are escaped.
    assert url == ("mysql+pymysql://s99999:p%40ss%3Aw%2Frd%25x@tools.db.svc.wikimedia.cloud/"
                   "s99999__digitalt2commons?charset=utf8mb4")
    from sqlalchemy.engine import make_url
    assert make_url(url).password == "p@ss:w/rd%x"
    assert config.toolsdb_url(_cnf(tmp_path), database="s99999__other").endswith(
        "/s99999__other?charset=utf8mb4")
    monkeypatch.setenv("TOOLSDB_DATABASE", "test")
    assert "/s99999__test?" in config.toolsdb_url(_cnf(tmp_path))


def test_database_url_order(tmp_path, monkeypatch):
    path = _cnf(tmp_path)
    monkeypatch.setenv("REPLICA_CNF", path)
    monkeypatch.delenv("TOOLSDB_DATABASE", raising=False)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///explicit.db")
    # replica.my.cnf first ...
    assert config.database_url().startswith("mysql+pymysql://s99999:")
    # ... DATABASE_URL from config.toml when the file is not there ...
    monkeypatch.setenv("REPLICA_CNF", str(tmp_path / "missing.cnf"))
    assert config.database_url() == "sqlite:///explicit.db"
    # ... else SQLite.
    monkeypatch.delenv("DATABASE_URL")
    assert config.database_url() == "sqlite:///digitalt2commons.db"


def test_finds_replica_cnf_in_tool_home(tmp_path, monkeypatch):
    monkeypatch.delenv("REPLICA_CNF", raising=False)
    monkeypatch.setenv("TOOL_DATA_DIR", str(tmp_path))
    path = _cnf(tmp_path)
    assert config.replica_cnf_path() == path


class _FakeServer:
    """Stands in for a MariaDB server in ensure_database()."""

    def __init__(self, existing=()):
        self.existing, self.sql, self.url = set(existing), [], None

    def __call__(self, url, **kwargs):  # create_engine(url, ...)
        self.url = url
        return self

    def connect(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, statement, params=None):
        self.sql.append((str(statement), params))
        server = self

        class Result:
            def first(self):
                name = (params or {}).get("name")
                return (name,) if name in server.existing else None
        return Result()

    def dispose(self):
        pass


def test_ensure_database_creates_missing_toolsdb_database(monkeypatch):
    import sqlalchemy
    from sqlalchemy.engine import make_url

    from app import ensure_database

    url = make_url("mysql+pymysql://s99999:pw@tools.db.svc.wikimedia.cloud/"
                   "s99999__digitalt2commons?charset=utf8mb4")
    fake = _FakeServer()
    monkeypatch.setattr(sqlalchemy, "create_engine", fake)
    assert ensure_database(url) is True
    assert fake.url.database in ("", None)  # connected to the server, not the database
    assert fake.sql[-1][0] == ("CREATE DATABASE `s99999__digitalt2commons` "
                               "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")

    fake = _FakeServer(existing={"s99999__digitalt2commons"})
    monkeypatch.setattr(sqlalchemy, "create_engine", fake)
    assert ensure_database(url) is False
    assert not any("CREATE" in sql for sql, _ in fake.sql)

    assert ensure_database(make_url("sqlite:///x.db")) is False


def test_init_db_reports_database_errors_briefly(app, monkeypatch):
    import app as app_module
    from sqlalchemy.exc import OperationalError

    def fail(url):
        raise OperationalError("connect", {}, Exception("(1045, Access denied)"))
    monkeypatch.setattr(app_module, "ensure_database", fail)
    result = app.test_cli_runner().invoke(args=["init-db"])
    assert result.exit_code != 0
    assert "Cannot use the database" in result.output and "Access denied" in result.output
    assert "Traceback" not in result.output
