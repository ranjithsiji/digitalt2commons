# A new Commons source template: `{{DigitaltMuseum data}}`

[Template:DigitaltMuseum](https://commons.wikimedia.org/wiki/Template:DigitaltMuseum)
is used on more than 4,500 files, and
[Template:DigitaltMuseum Sweden](https://commons.wikimedia.org/wiki/Template:DigitaltMuseum_Sweden)
on many more. **Do not edit them for this tool.** They only know the museums
listed in their `/normalize` subpages, and their number links to a search
instead of the object page, but changing them risks breaking thousands of
file pages.

Instead, `DigitaltMuseum_data.wikitext` is a draft for a **new** template,
`Template:DigitaltMuseum data`. It has **not** been created on Commons yet.
Nothing uses it until an admin of this tool switches it on.

## What the tool does today

- For museums the existing templates know, it writes the existing call
  with only the parameters those templates read:
  `{{DigitaltMuseum|NF|NF.1906-1573}}` and `{{DigitaltMuseum Sweden|JÄM|JvmKDAM00787}}`.
- For other museums it writes a plain link to the object page, plus the
  category `Images from Digitalt Museum, Norway` or `…, Sweden`.
- Every file also links the object page and the full-resolution image in
  `|source=`, so no information is lost either way.

## The new template

One template for Norway and Sweden and for every museum on DigitaltMuseum:

```
{{DigitaltMuseum data
 |id          = 0210214909466                 (required: DigitaltMuseum's unique id)
 |country     = se                            (no or se; default no)
 |identifier  = M 68419                       (the museum's inventory number)
 |institution = Kulturparken Småland/Smålands museum
 |institution_qid =                           (optional: Wikidata item, shown as its label)
 |collection  = Smålands museum
 |title       = Vas
 |license     = CC by
 |media       = 069EGLhFsrk64                 (optional: links the full-resolution image)
 |category    =                               (optional: one extra category)
}}
```

The tool fills in `institution_qid` and `category` for the museums that
`{{DigitaltMuseum}}`, `{{Oslobilder}}` and `{{DigitaltMuseum Sweden}}` name
(the `MUSEUMS` table in `app/metadata.py`).

It renders as "Kulturparken Småland/Smålands museum (Smålands museum):
DigitaltMuseum [M 68419](https://digitaltmuseum.se/0210214909466) – *Vas* –
CC by (full resolution)". On file pages it adds `Images from Digitalt Museum,
Sweden` or `…, Norway`.

## Steps to start using it

1. Create `Template:DigitaltMuseum data` on Commons from
   `DigitaltMuseum_data.wikitext`, and `Template:DigitaltMuseum data/doc`
   from `DigitaltMuseum_data_doc.wikitext` (a `{{TemplateBox}}` page, which
   also gives the template its TemplateData).
   Try it first in your user space, e.g. `User:<you>/DigitaltMuseum data`.
2. Optionally mention it on
   [Template talk:DigitaltMuseum](https://commons.wikimedia.org/wiki/Template_talk:DigitaltMuseum).
3. In this tool's **Admin → Settings**, turn on "Use {{DigitaltMuseum data}}"
   (or set `COMMONS_TEMPLATES_EXTENDED = "true"` in `config.toml`).
   New uploads then use the new template for every museum. Files that are
   already on Commons are not changed.
