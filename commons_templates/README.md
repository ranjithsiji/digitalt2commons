# Proposed Commons template changes

Drafts for
[Template:DigitaltMuseum](https://commons.wikimedia.org/wiki/Template:DigitaltMuseum) (Norway) and
[Template:DigitaltMuseum Sweden](https://commons.wikimedia.org/wiki/Template:DigitaltMuseum_Sweden).
They have **not** been saved on Commons. Both templates are used on many
files, so propose the change on the template talk pages (or test it in
`Template:DigitaltMuseum/sandbox` with `Template:TemplateSandbox`) before
editing the live templates.

## What changes

Fully backward compatible: existing `{{DigitaltMuseum|NF|NFL.25695}}` calls
render as before. New optional named parameters:

| Parameter     | Meaning | Example |
|---------------|---------|---------|
| `id`          | DigitaltMuseum unique id; the number becomes a working link to the object page instead of a search | `021018179726` |
| `institution` | Owner name, shown when the owner code is not in `/normalize`; with `id` or `institution` set, an unknown owner no longer gives an error | `Järnvägsmuseet` |
| `title`       | Object title | `Bogserbåten "Simson".` |
| `license`     | License as given by the museum | `CC pdm` |
| `collection`  | (already existed as 3rd parameter) | `Järnvägsmuseets foton` |

`DigitaltMuseum_Sweden_normalize.wikitext` adds the DigitaltMuseum owner
codes (`S-JVM`, `S-SKN`) so the codes from the API work directly.

The upload tool already passes `id=`, `title=` and `license=`. The current
templates ignore unknown named parameters, so nothing breaks before these
changes go live. Set `COMMONS_TEMPLATES_EXTENDED=1` once they are live to use
the templates for every owner, not only the ones in `/normalize`.
