# Digitalt2Commons

Upload images from [DigitaltMuseum](https://digitaltmuseum.org/) (digitaltmuseum.org, .no — including
museum sub-sites such as `/mh/` — and .se) to Wikimedia Commons, with a full file description,
caption and structured data.

## What it does

1. Paste an object page URL (or its id) from DigitaltMuseum.
2. The app reads the object from the [DigitaltMuseum API](https://api.dimu.org/doc/public_api.html):
   the `simple_json` record plus the full record for materials, techniques, dimensions and
   inscriptions.
3. You get a preview with:
   - the image, shown from the documented image server
     (`https://ems.dimu.org/image/<mediaId>?dimension=1200x1200`), and a link to the object page.
     The upload itself fetches the largest image on the server side; that address is not in
     the API documentation, so it is never shown as a link, on the tool's pages or on Commons;
   - an editable file name, caption (with language) and wikitext: `{{Photograph}}` for photographs,
     `{{Artwork}}` for museum objects (artist, title, object type, medium, dimensions, inscriptions,
     accession number, object history), with `|wikidata=` when the object has a Wikidata item
     (found through DigitaltMuseum ID, P7847), and the existing `{{DigitaltMuseum}}` /
     `{{DigitaltMuseum Sweden}}` source templates where the owner is supported (this tool never
     edits those templates);
   - an English translation of Swedish and Norwegian titles and texts from
     [MinT](https://translate.wmcloud.org/docs), Wikimedia's machine translation, shown next to the
     original for you to correct; it goes into the description as `{{en|1=…}}` and an English caption;
   - for objects with several images, every image's file name and an **Upload all images** button:
     each image becomes its own file (`…, bilde 1.jpg`, `…, bilde 2.jpg`), and the files are linked
     to each other with a `<gallery>` in `|other versions=`;
   - the license check: CC BY, CC BY-SA, CC0 and Public Domain Mark are accepted, NC/ND and
     "in copyright" images cannot be uploaded.
4. Log in with your Wikimedia account (OAuth 2.0) and upload. The app checks for duplicates (SHA-1)
   and existing file names, then adds the caption and structured data (source, copyright status,
   license, creator, date).

## Features

- **Search** DigitaltMuseum (free licenses only by default; filter by country, type and museum),
  or paste an object link, from the two blocks on the home page.
- **Preview and upload** in the largest available size, with editable file name, caption and wikitext.
- **My dashboard** for every user: their uploads (with status and links), statistics and activity.
- **Admin screen**: overview with statistics, users (make admin, block with a reason, notes),
  activity log (filter and search), all uploads (filter, CSV export) and app settings.
- **App settings** an admin can change without a deploy: switch uploads off, close the tool to
  new users, an announcement banner, a daily upload limit per user, the default CC version,
  the new `{{DigitaltMuseum data}}` template (see `commons_templates/`), English translation, extra categories for every upload, structured data on by default.
- **Dark and light mode** (follows the system, remembered per browser) and an **About** page.

## Database

SQLAlchemy with SQLite by default (`instance/digitalt2commons.db`) or MariaDB on Toolforge
(ToolsDB), connected with the credentials in the tool's `replica.my.cnf`. Tables: `users`, `uploads` (every upload attempt and its
result), `activity` (logins, opened objects, searches, uploads, admin actions) and `settings`.
Changes to the tables are **migrations** (Flask-Migrate / Alembic, in `migrations/`):

- `flask --app wsgi init-db` brings any database up to date (run it after each deploy on
  Toolforge; safe to repeat). Locally with SQLite, missing tables are also created on start
  (`AUTO_CREATE_TABLES` overrides this).
- After changing `app/models.py`, write a migration and check it:
  `flask --app wsgi db migrate -m "what changed"`, then `flask --app wsgi db check`.

Admins: users named in `ADMIN_USERS` are admins when they log in. You can also run:

```bash
uv run flask --app wsgi make-admin "Your user name"
```

The tool stores no IP addresses or passwords; see the About page.

## Development (uv)

The project uses [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env        # then fill in the values
./run.sh                    # uv sync + flask dev server on http://localhost:5000
./run.sh migrate            # create / update the database tables
./run.sh help               # all commands (install, migrate, flask ...)
```

Or step by step:

```bash
uv sync
uv run flask --app wsgi run --debug
```

```bash
uv run pytest
```

```bash
uv run flake8
```

Add a dependency with `uv add <package>` (or `uv add --dev <package>`) and commit `uv.lock`;
Toolforge installs from it with `./run.sh install` (uv sync into the tool's venv). Also refresh
`requirements.txt`, which the Build Service and pip-only setups use:

```bash
uv export --no-dev --no-hashes -o requirements.txt
```

## Configuration

Settings come from, highest priority first: `config.toml` (Toolforge, see `config.toml.example`),
environment variables, then `.env` (see `.env.example`).

| Setting | Meaning |
| --- | --- |
| `FLASK_ENV` | `development` locally; anything else (default) runs in production mode |
| `FLASK_SECRET_KEY` | Secret for the session cookie |
| `DM_API_KEY` | DigitaltMuseum API key (`demo` works for testing, with limits) |
| `DM_CC_VERSION` | CC version for licenses the API gives without one (default `4.0`) |
| `WIKIMEDIA_CLIENT_ID`, `WIKIMEDIA_CLIENT_SECRET` | Wikimedia OAuth 2.0 consumer |
| `OAUTH_CALLBACK_URL` | `http://localhost:5000/wikicallback` locally, `https://<tool>.toolforge.org/wikicallback` on Toolforge |
| `WIKIMEDIA_SCOPES` | Default `basic uploadfile createeditmovepage editpage` |
| `USER_AGENT` | User-Agent sent to DigitaltMuseum and Wikimedia |
| `DATABASE_URL` | SQLAlchemy URL, used when there is no `replica.my.cnf` in the tool's home (that file comes first on Toolforge); without either, SQLite in `instance/` |
| `TOOLSDB_DATABASE` | ToolsDB database name, full or after `<user>__`; default `digitalt2commons`. Don't use `_p` names (they are public) |
| `REPLICA_CNF` | Path to `replica.my.cnf` if it is not in `$TOOL_DATA_DIR` or `$HOME` |
| `AUTO_CREATE_TABLES` | Create missing tables on start; default only for SQLite (MariaDB uses `init-db`) |
| `ADMIN_USERS` | Comma-separated Wikimedia user names that are always admins |
| `SOURCE_URL`, `ISSUES_URL` | Links on the About page |
| `COMMONS_TEMPLATES_EXTENDED` | `true` to use the new `{{DigitaltMuseum data}}` source template for every museum (only once it exists on Commons; see `commons_templates/README.md`) |
| `TRANSLATE_TO_ENGLISH` | `false` to stop suggesting English translations (MinT); `MINT_URL` changes the service |

### Wikimedia OAuth 2.0 consumer

Propose one at
[Special:OAuthConsumerRegistration/propose/oauth2](https://meta.wikimedia.org/wiki/Special:OAuthConsumerRegistration/propose/oauth2):

- OAuth 2.0, confidential client, applicable project `commons.wikimedia.org`
- Callback URL: as `OAUTH_CALLBACK_URL` above
- Grants: Basic rights, Upload new files, Create/edit/move pages, **Edit existing pages**
  (needed for captions and structured data)

An OAuth 1.0a consumer key does not work here.

## Deployment

See [TOOLFORGE_DEPLOYMENT.md](TOOLFORGE_DEPLOYMENT.md). `app.py` is the Toolforge (uWSGI) entry
point, `wsgi.py` the one for `flask run` and gunicorn (`Procfile`).

## Layout

| Path | |
| --- | --- |
| `app/dm_api.py` | DigitaltMuseum API client (search, records, images) |
| `app/metadata.py` | Record → file name, wikitext, license, caption, structured data |
| `app/uploader.py` | OAuth 2.0 (PKCE) and Commons upload / structured data |
| `app/main.py` | Home, search, preview, upload, login and about routes |
| `app/dashboard.py`, `app/admin.py` | My dashboard and the admin screens |
| `app/models.py`, `app/settings.py`, `app/auth.py` | Database tables, runtime settings, users / CSRF / activity log |
| `app/extensions.py` | Shared extensions (server-side sessions, DigitaltMuseum client) |
| `app/drafts.py` | Upload drafts kept on disk across the login round trip |
| `commons_templates/` | Proposed extensions of the Commons DigitaltMuseum templates (not live) |

## License of images

Only free licenses are accepted. For Public Domain Mark images the app adds `{{PDMark-owner}}`
and suggests a public domain reason (for example `{{PD-Sweden-photo}}`); check it before uploading.
