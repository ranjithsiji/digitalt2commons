import configparser
import os
import tomllib
from datetime import timedelta

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_settings():
    """Put settings in os.environ.

    Order, highest first:
      1. config.toml next to this file (Toolforge secrets; never committed),
         or the file named by D2C_CONFIG
      2. real environment variables
      3. .env (local development)
    Keys in config.toml use the environment variable names below.
    """
    path = os.environ.get("D2C_CONFIG") or os.path.join(BASE_DIR, "config.toml")
    if os.path.exists(path):
        with open(path, "rb") as fh:
            for key, value in tomllib.load(fh).items():
                if isinstance(value, bool):
                    value = "true" if value else "false"
                os.environ[str(key)] = str(value)
    load_dotenv(os.path.join(BASE_DIR, ".env"))


load_settings()


def _int(name, default):
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


TOOLSDB_HOST = "tools.db.svc.wikimedia.cloud"


def replica_cnf_path():
    """Where Toolforge keeps the tool's ToolsDB credentials: REPLICA_CNF if
    set, else replica.my.cnf in the tool's home ($TOOL_DATA_DIR, then $HOME)."""
    if os.environ.get("REPLICA_CNF"):
        return os.environ["REPLICA_CNF"]
    for home in (os.environ.get("TOOL_DATA_DIR"), os.path.expanduser("~")):
        if home and os.path.isfile(os.path.join(home, "replica.my.cnf")):
            return os.path.join(home, "replica.my.cnf")
    return None


def read_replica_cnf(path):
    """(user, password) from a MySQL option file such as replica.my.cnf
    ([client] user = ..., password = ...), or None."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        with open(path, encoding="utf-8") as fh:
            parser.read_file(fh)
        section = parser["client"]
        user, password = section.get("user"), section.get("password")
    except (OSError, KeyError, configparser.Error):
        return None
    clean = lambda v: (v or "").strip().strip("'\"")  # noqa: E731
    if not clean(user) or not clean(password):
        return None
    return clean(user), clean(password)


def toolsdb_url(path=None, database=None, host=None):
    """A SQLAlchemy URL for the tool's ToolsDB database, from replica.my.cnf.

    ``database`` (TOOLSDB_DATABASE) is the full name ("s12345__digitalt2commons")
    or just the part after "<user>__" ("digitalt2commons", the default).
    Returns None when there is no usable replica.my.cnf."""
    path = path or replica_cnf_path()
    credentials = path and read_replica_cnf(path)
    if not credentials:
        return None
    from sqlalchemy.engine import URL

    user, password = credentials
    database = (database or os.environ.get("TOOLSDB_DATABASE") or "digitalt2commons").strip()
    if "__" not in database:
        database = f"{user}__{database}"
    return URL.create("mysql+pymysql", username=user, password=password,
                      host=host or os.environ.get("TOOLSDB_HOST") or TOOLSDB_HOST,
                      database=database, query={"charset": "utf8mb4"}
                      ).render_as_string(hide_password=False)


def database_url():
    """ToolsDB from replica.my.cnf in the tool's home (Toolforge); when that
    file is not there, DATABASE_URL (config.toml / .env); else SQLite in
    instance/ (local)."""
    return (toolsdb_url() or os.environ.get("DATABASE_URL", "").strip()
            or "sqlite:///digitalt2commons.db")


class Config:
    """Base configuration (values come from the environment / .env)."""
    SECRET_KEY = os.environ.get("FLASK_SECRET_KEY") or "dev-key-change-me"

    # DigitaltMuseum API: https://api.dimu.org/doc/public_api.html
    DM_API_BASE = os.environ.get("DM_API_BASE", "https://api.dimu.org/api").strip()
    DM_API_KEY = os.environ.get("DM_API_KEY", "3KkwDEfsRC64jx3Ir4XtTw").strip()
    DM_API_TIMEOUT = _int("DM_API_TIMEOUT", 15)

    # English machine translation of the museum's text (MinT, Wikimedia):
    # https://translate.wmcloud.org/docs
    TRANSLATE_TO_ENGLISH = os.environ.get("TRANSLATE_TO_ENGLISH", "true").strip().lower() \
        in ("1", "true", "yes", "on")
    MINT_URL = os.environ.get("MINT_URL", "https://translate.wmcloud.org/api/translate").strip()
    MINT_TIMEOUT = _int("MINT_TIMEOUT", 15)

    # Wikimedia asks every client to send a descriptive User-Agent.
    USER_AGENT = os.environ.get(
        "USER_AGENT",
        "Digitalt2Commons/1.0 (https://github.com/Ranjithsiji/digitalt2commons)")

    # Wikimedia OAuth 2.0 consumer (confidential client), register at
    # https://meta.wikimedia.org/wiki/Special:OAuthConsumerRegistration/propose/oauth2
    # Grants: basic rights, upload new files, create/edit/move pages and edit
    # existing pages. "editpage" carries the mediainfo-term right that
    # captions and structured data need; without it wbeditentity is refused.
    WIKIMEDIA_OAUTH = {
        "scopes": os.environ.get("WIKIMEDIA_SCOPES",
                                 "basic uploadfile createeditmovepage editpage"),
        "client_id": os.environ.get("WIKIMEDIA_CLIENT_ID")
        or os.environ.get("WIKIMEDIA_CONSUMER_KEY"),
        "client_secret": os.environ.get("WIKIMEDIA_CLIENT_SECRET")
        or os.environ.get("WIKIMEDIA_CONSUMER_SECRET"),
        "callback_url": os.environ.get("OAUTH_CALLBACK_URL"),
        "oauth_url": os.environ.get("WIKIMEDIA_OAUTH_URL",
                                    "https://commons.wikimedia.org/w/rest.php/oauth2"),
        "api_url": os.environ.get("WIKIMEDIA_API_URL",
                                  "https://commons.wikimedia.org/w/api.php"),
    }

    # Use {{DigitaltMuseum}} / {{DigitaltMuseum Sweden}} for every owner.
    # Only enable once the extended templates in commons_templates/ are live.
    COMMONS_TEMPLATES_EXTENDED = os.environ.get(
        "COMMONS_TEMPLATES_EXTENDED", "").lower() in ("1", "true", "yes")

    # CC version used when DigitaltMuseum gives a license without one
    # (its object pages show CC BY / BY-SA as 4.0).
    DM_CC_VERSION = os.environ.get("DM_CC_VERSION", "4.0")

    # Database: SQLite in instance/ by default (a relative sqlite path is
    # relative to the instance folder). On Toolforge use ToolsDB, e.g.
    # mysql+pymysql://USER:PASSWORD@tools.db.svc.wikimedia.cloud/USER__digitalt2commons
    SQLALCHEMY_DATABASE_URI = database_url()
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "pool_recycle": 280}
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # Create missing tables when the app starts. Default: only for SQLite
    # (local use). MariaDB on Toolforge uses migrations: flask db upgrade.
    AUTO_CREATE_TABLES = os.environ.get("AUTO_CREATE_TABLES", "").strip().lower()

    # Wikimedia user names that are always admins (comma-separated).
    ADMIN_USERS = [n.strip() for n in os.environ.get("ADMIN_USERS", "").split(",") if n.strip()]

    CSRF_ENABLED = True

    # Shown on the about page.
    SOURCE_URL = os.environ.get("SOURCE_URL", "https://github.com/Ranjithsiji/digitalt2commons")
    ISSUES_URL = os.environ.get("ISSUES_URL", SOURCE_URL + "/issues")
    VERSION = "2.0.1"
    # Wikimedia Commons logo (served by Wikimedia) for the login buttons.
    COMMONS_LOGO_URL = os.environ.get(
        "COMMONS_LOGO_URL",
        "https://upload.wikimedia.org/wikipedia/commons/4/4a/Commons-logo.svg")

    # Sessions are kept on the server (instance/sessions, see create_app):
    # OAuth 2 tokens are long JWTs and would overflow a 4 KB cookie.
    SESSION_TYPE = "cachelib"
    SESSION_PERMANENT = True
    PERMANENT_SESSION_LIFETIME = timedelta(days=1)
    SESSION_COOKIE_NAME = "d2c_session"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    # HTTPS-only cookie when the app is served over https (Toolforge).
    SESSION_COOKIE_SECURE = (os.environ.get("OAUTH_CALLBACK_URL") or "").startswith("https://")


class DevelopmentConfig(Config):
    DEBUG = True


class ProductionConfig(Config):
    DEBUG = False


class TestingConfig(Config):
    TESTING = True
    SECRET_KEY = "test"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_ENGINE_OPTIONS = {}
    ADMIN_USERS = []
    CSRF_ENABLED = False  # tests/test_admin.py turns it on to test it
    TRANSLATE_TO_ENGLISH = False  # tests/test_translate.py turns it on


config = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
    "default": ProductionConfig,
}
