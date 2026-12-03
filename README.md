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
   - the full-resolution image (`https://mm.dimu.org/image/<mediaId>?dimension=max&mediaType=image/jpeg`;
     DigitaltMuseum serves full resolution only for freely licensed images);
   - an editable file name, caption (with language) and `{{Photograph}}` wikitext, including the
     `{{DigitaltMuseum}}` / `{{DigitaltMuseum Sweden}}` source templates where the owner is supported;
   - the license check: CC BY, CC BY-SA, CC0 and Public Domain Mark are accepted, NC/ND and
     "in copyright" images cannot be uploaded.
4. Log in with your Wikimedia account (OAuth 2.0) and upload. The app checks for duplicates (SHA-1)
   and existing file names, then adds the caption and structured data (source, copyright status,
   license, creator, date).

## Development (uv)

The project uses [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env        # then fill in the values
./run.sh                    # uv sync + flask dev server on http://localhost:5000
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

Add a dependency with `uv add <package>` (or `uv add --dev <package>`), then refresh the
`requirements.txt` that Toolforge uses:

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
| `OAUTH_CALLBACK_URL` | `http://localhost:5000/oauth_callback` locally, `https://<tool>.toolforge.org/oauth_callback` on Toolforge |
| `WIKIMEDIA_SCOPES` | Default `basic uploadfile createeditmovepage editpage` |
| `USER_AGENT` | User-Agent sent to DigitaltMuseum and Wikimedia |
| `COMMONS_TEMPLATES_EXTENDED` | `true` to use the DigitaltMuseum templates for every owner (only after the extended templates are live) |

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
| `app/main.py` | Routes |
| `app/extensions.py` | Shared extensions (server-side sessions, DigitaltMuseum client) |
| `app/drafts.py` | Upload drafts kept on disk across the login round trip |
| `commons_templates/` | Proposed extensions of the Commons DigitaltMuseum templates (not live) |

## License of images

Only free licenses are accepted. For Public Domain Mark images the app adds `{{PDMark-owner}}`
and suggests a public domain reason (for example `{{PD-Sweden-photo}}`); check it before uploading.
