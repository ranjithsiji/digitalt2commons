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
