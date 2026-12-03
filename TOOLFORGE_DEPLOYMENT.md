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

```bash
mariadb --defaults-file=$HOME/replica.my.cnf -h tools.db.svc.wikimedia.cloud \
  -e "CREATE DATABASE \`$(grep user $HOME/replica.my.cnf | cut -d= -f2 | tr -d " '")__digitalt2commons\`"
```

Put the URL in `config.toml` (user and password from `$HOME/replica.my.cnf`):

```toml
DATABASE_URL = "mysql+pymysql://<user>:<password>@tools.db.svc.wikimedia.cloud/<user>__digitalt2commons?charset=utf8mb4"
ADMIN_USERS = "YourWikimediaUserName"
```

The tables are created when the app starts.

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

```bash
webservice python3.13 restart
```

## Build Service (alternative)

The `Procfile` runs gunicorn (`wsgi:app`) for the
[Toolforge Build Service](https://wikitech.wikimedia.org/wiki/Help:Toolforge/Build_Service).
There, set the settings as environment variables with `toolforge envvars create` instead of
`config.toml`, and give the session directory persistent storage.
