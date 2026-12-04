# Hosting Digitalt2Commons on Wikimedia Toolforge

The tool runs as a Toolforge Python webservice (uWSGI on Kubernetes). Below `<tool>` is the
tool account name, e.g. `digitalt2commons`.

## 1. Code and virtual environment

```bash
ssh <username>@login.toolforge.org
become <tool>
mkdir -p $HOME/www/python
git clone <repository-url> $HOME/www/python/src
```

Toolforge's Python images have no uv, so the venv is built with pip from `requirements.txt`
(exported from `uv.lock`; see the README):

```bash
webservice python3.13 shell
python3 -m venv $HOME/www/python/venv
$HOME/www/python/venv/bin/pip install --upgrade pip
$HOME/www/python/venv/bin/pip install -r $HOME/www/python/src/requirements.txt
exit
```

## 2. Wikimedia OAuth 2.0 consumer

Propose it at
[Special:OAuthConsumerRegistration/propose/oauth2](https://meta.wikimedia.org/wiki/Special:OAuthConsumerRegistration/propose/oauth2):

- OAuth 2.0, confidential client
- Applicable project: `commons.wikimedia.org`
- Callback URL: `https://<tool>.toolforge.org/wikicallback`
- Grants: Basic rights, Upload new files, Create/edit/move pages, Edit existing pages

Keep the client id and secret for the next step.

## 3. Secrets: config.toml

```bash
cd $HOME/www/python/src
cp config.toml.example config.toml
chmod u=rw,go= config.toml
nano config.toml
```

Fill in `FLASK_SECRET_KEY`, `DM_API_KEY`, `WIKIMEDIA_CLIENT_ID`, `WIKIMEDIA_CLIENT_SECRET`,
`OAUTH_CALLBACK_URL` and `USER_AGENT`. `config.toml` is in `.gitignore`.

## 3b. Database (ToolsDB)

The tool keeps users, uploads, the activity log and settings in a MariaDB database on ToolsDB.
Your ToolsDB user name (e.g. `s56884`) and password are in `$HOME/replica.my.cnf`:

```bash
cat $HOME/replica.my.cnf
```

**Use a private database.** On ToolsDB a database whose name ends in `_p` (such as
`s56884__digitalt2commons_p`) can be read by **every Toolforge user**. This tool's database
holds each user's upload history and activity log, and admins' notes and block reasons, so
create it without `_p`:

```bash
mariadb --defaults-file=$HOME/replica.my.cnf -h tools.db.svc.wikimedia.cloud \
  -e "CREATE DATABASE IF NOT EXISTS s56884__digitalt2commons CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
```

(Replace `s56884` with your user from `replica.my.cnf`.) If you already made
`s56884__digitalt2commons_p` and nothing is in it yet, you can drop it:

```bash
mariadb --defaults-file=$HOME/replica.my.cnf -h tools.db.svc.wikimedia.cloud \
  -e "DROP DATABASE s56884__digitalt2commons_p"
```

The app connects to it by itself: it reads the user and password from `replica.my.cnf` in
the tool's home folder (`$TOOL_DATA_DIR`, then `$HOME`) and uses the database
`<user>__digitalt2commons` on `tools.db.svc.wikimedia.cloud`. Nothing about the database
goes in `config.toml`, and the password stays only in `replica.my.cnf`. Optional settings in
`config.toml`:

```toml
# Another database of the tool: the full name or the part after "<user>__".
TOOLSDB_DATABASE = "digitalt2commons"
ADMIN_USERS = "YourWikimediaUserName"
```

If there is no `replica.my.cnf`, the app uses `DATABASE_URL` from `config.toml` instead:

```toml
DATABASE_URL = "mysql+pymysql://<user>:<password>@tools.db.svc.wikimedia.cloud/<user>__digitalt2commons?charset=utf8mb4"
```

### Migrations

The tables are created and changed by **migrations** (Flask-Migrate / Alembic, in
`migrations/`), not when the app starts. Run them once now, and again after every update:

```bash
webservice python3.13 shell -- bash -c 'cd $HOME/www/python/src && $HOME/www/python/venv/bin/flask --app wsgi init-db'
```

Or, inside `webservice python3.13 shell` (the tool's venv is found by itself; uv is not needed):

```bash
cd $HOME/www/python/src && ./run.sh install && ./run.sh migrate
```

It prints `Database is up to date: tools.db.svc.wikimedia.cloud/s56884__digitalt2commons`.
`init-db` runs all migrations that have not run yet and is safe to run any number of times.
If the database already has the tables from an older version (made before migrations
existed), it marks them as the first migration instead of creating them again.

Make yourself an admin (or list your name in `ADMIN_USERS`):

```bash
webservice python3.13 shell -- bash -c 'cd $HOME/www/python/src && $HOME/www/python/venv/bin/flask --app wsgi make-admin "YourWikimediaUserName"'
```

Other migration commands, run the same way (`flask --app wsgi db …`): `db current` shows the
database's revision, `db history` lists the migrations, `db upgrade --sql` prints the SQL
without running it.

## 4. uWSGI settings

Toolforge reads `uwsgi.ini` one level above `src/`:

```bash
cp $HOME/www/python/src/uwsgi.ini $HOME/www/python/uwsgi.ini
```

It raises `buffer-size` to 32768 (the OAuth callback URL is too long for the 4 KB default) and
the request timeout for large uploads.

## 5. Start

```bash
webservice python3.13 start
```

uWSGI loads `src/app.py`, which builds the app. The app runs in production mode (no debug)
unless `FLASK_ENV = "development"`. `ProxyFix` makes URLs and cookies https behind the
Toolforge proxy. Sessions and drafts are stored in `src/instance/`.

Logs:

```bash
webservice logs
```

```bash
tail -f $HOME/uwsgi.log
```

## Updating

```bash
become <tool>
cd $HOME/www/python/src
git pull
```

```bash
webservice python3.13 shell -- $HOME/www/python/venv/bin/pip install -r $HOME/www/python/src/requirements.txt
```

Run the migrations (always safe; needed when a release changes the database):

```bash
webservice python3.13 shell -- bash -c 'cd $HOME/www/python/src && $HOME/www/python/venv/bin/flask --app wsgi init-db'
```

```bash
webservice python3.13 restart
```

## Build Service (alternative)

The `Procfile` runs gunicorn (`wsgi:app`) for the
[Toolforge Build Service](https://wikitech.wikimedia.org/wiki/Help:Toolforge/Build_Service).
There, set the settings as environment variables with `toolforge envvars create` instead of
`config.toml`, and give the session directory persistent storage.
