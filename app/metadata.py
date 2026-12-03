"""Turn a DigitaltMuseum ``simple_json`` artifact into Wikimedia Commons data:
license, file name, wikitext description, categories and structured data.
"""
import datetime
import re
import unicodedata

UNKNOWN_NAMES = {"okänd", "ukjent", "ukjend", "unknown", "okänd fotograf",
                 "ukjent fotograf", "n.n.", "nn"}

# DigitaltMuseum owner code -> code accepted by {{DigitaltMuseum}}
# (see Template:Oslobilder/normalize on Commons).
NO_TEMPLATE_OWNERS = {
    "ARB": "ARB", "KFS": "KFS", "EM": "EM", "HH": "HH", "NF": "NF",
    "NF-A": "NF-A", "NFA": "NF-A", "BAR": "BAR", "OMU": "OMU", "LAR": "LAR",
    "TELE": "TELE", "NTM": "NTM", "UBB": "UBB", "SKU": "SKU", "NSM": "NSM",
    "HS": "HS", "ROM": "ROM", "TFM-SVB": "TFM-SVB", "FBIB": "FBIB",
    "ØFB": "ØFB", "GM": "GM",
}
# DigitaltMuseum owner code -> code accepted by {{DigitaltMuseum Sweden}}
# (see Template:DigitaltMuseum Sweden/normalize on Commons).
SE_TEMPLATE_OWNERS = {"S-JVM": "JÄM", "S-SKA": "SKA", "S-SKN": "SKA"}

# Wikidata items used in structured data
Q_COPYRIGHTED = "Q50423863"
Q_PUBLIC_DOMAIN = "Q19652"
Q_DEDICATED_TO_PD = "Q88088423"
Q_FILE_ON_INTERNET = "Q74228490"
Q_PHOTOGRAPH = "Q125191"
Q_PHOTOGRAPHER = "Q33231"

# DigitaltMuseum shows CC licenses as version 4.0 on its object pages; the API
# gives only the code ("by-sa"). The old ESE mapping says 3.0, which is legacy.
DEFAULT_CC_VERSION = "4.0"
CC_VERSIONS = {
    # (code, version): P275 license QID
    ("by", "4.0"): "Q20007257", ("by-sa", "4.0"): "Q18199165",
    ("by", "3.0"): "Q14947546", ("by-sa", "3.0"): "Q14946043",
    ("by", "2.5"): "Q18810333", ("by-sa", "2.5"): "Q19113751",
    ("by", "2.0"): "Q19125117", ("by-sa", "2.0"): "Q19068220",
}

LICENSES = {
    # normalized code: (label, commons template, free?, P275 license QID, P6216 status QID)
    # (CC BY and BY-SA get their version in get_license.)
    "by": ("CC BY", "{{Cc-by}}", True, None, Q_COPYRIGHTED),
    "by-sa": ("CC BY-SA", "{{Cc-by-sa}}", True, None, Q_COPYRIGHTED),
    "cc0": ("CC0 1.0", "{{Cc-zero}}", True, "Q6938433", Q_DEDICATED_TO_PD),
    "pdm": ("Public Domain Mark 1.0", "{{PDMark-owner}}", True, None, Q_PUBLIC_DOMAIN),
    "by-nc": ("CC BY-NC", None, False, None, None),
    "by-nd": ("CC BY-ND", None, False, None, None),
    "by-nc-sa": ("CC BY-NC-SA", None, False, None, None),
    "by-nc-nd": ("CC BY-NC-ND", None, False, None, None),
    "inc": ("In copyright", None, False, None, None),
    "inc-edu": ("In copyright – educational use", None, False, None, None),
    "copyright": ("All rights reserved (©)", None, False, None, None),
}


def _clean(value):
    if value is None:
        return ""
    value = re.sub(r"\s+", " ", str(value)).strip()
    return value


def _wiki_escape(value):
    """Make free text safe inside a template parameter."""
    value = _clean(value)
    return (value.replace("|", "&#124;").replace("{{", "&#123;&#123;")
            .replace("}}", "&#125;&#125;").replace("[[", "&#91;&#91;")
            .replace("]]", "&#93;&#93;"))


def normalize_license_code(lic):
    """Map a DiMu license dict ({'system': 'CC', 'code': 'by-sa'}) to a key of LICENSES."""
    system = _clean(lic.get("system")).lower()
    code = _clean(lic.get("code")).lower()
    code = re.sub(r"^cc[\s-]+", "", code)  # "CC BY-ND" -> "by-nd"
    code = code.replace(" ", "-")
    if code in ("zero", "cc0", "cc0-1.0", "0", "publicdomain"):
        return "cc0"
    if code in ("pdm", "pd", "pdm-1.0", "public-domain"):
        return "pdm"
    if code in ("inc", "inc-edu"):
        return code
    if system == "ac" or code in ("©", "none", "1", "{}", ""):
        return "copyright"
    code = re.sub(r"-\d(\.\d)?$", "", code)  # drop a version suffix
    return code if code in LICENSES else "copyright"


def license_version(lic, default=DEFAULT_CC_VERSION):
    """The CC version in a DiMu license dict ("by-sa-3.0", "CC BY 3.0"), else ``default``."""
    text = " ".join(_clean(lic.get(k)) for k in ("code", "url", "description"))
    match = re.search(r"(?<![\d.])([1-4]\.\d)(?![\d.])", text)
    return match.group(1) if match else default


def country_of(artifact):
    """Swedish owners in DiMu are prefixed 'S-'; the rest are Norwegian."""
    return "se" if _clean(artifact.get("owner")).upper().startswith("S-") else "no"


def language_of(artifact):
    return "sv" if country_of(artifact) == "se" else "nb"


def object_url(artifact):
    return f"https://digitaltmuseum.{country_of(artifact)}/{artifact['unique_id']}"


def get_images(artifact):
    return [img for img in artifact.get("images") or [] if img.get("mediaId")]


def get_license(artifact, image=None, cc_version=DEFAULT_CC_VERSION):
    """License that applies to an image of the artifact.

    For physical objects the photograph may carry its own license, so the
    image license wins over the artifact license.
    """
    candidates = list((image or {}).get("licenses") or []) + list(
        artifact.get("licenses") or [])
    version = None
    if not candidates:
        key = "copyright"
        raw = "none given"
    else:
        lic = candidates[0]
        key = normalize_license_code(lic)
        raw = " ".join(filter(None, [_clean(lic.get("system")),
                                     _clean(lic.get("code"))]))
    label, template, free, p275, p6216 = LICENSES[key]
    if key in ("by", "by-sa"):
        version = license_version(candidates[0], cc_version)
        label = f"{label} {version}"
        template = f"{{{{Cc-{key}-{version}}}}}"
        p275 = CC_VERSIONS.get((key, version))
    return {"key": key, "label": label, "raw": raw, "template": template,
            "free": free, "license_qid": p275, "status_qid": p6216, "version": version}


def get_years(artifact):
    """(from_year, to_year) from production/photography events."""
    for event in (artifact.get("history") or {}).get("events") or []:
        span = event.get("timespan") or {}
        if span.get("fromYear") or span.get("toYear"):
            return span.get("fromYear"), span.get("toYear")
    return None, None


def format_date(artifact):
    start, end = get_years(artifact)
    if start and end and start != end:
        return f"{{{{other date|between|{start}|{end}}}}}"
    if start or end:
        return str(start or end)
    return ""


def _person(name):
    name = _clean(name)
    if not name:
        return ""
    if name.lower() in UNKNOWN_NAMES:
        return "{{unknown|author}}"
    # DiMu uses "Surname, Given names"; show it as "Given names Surname".
    if name.count(",") == 1:
        last, first = [p.strip() for p in name.split(",")]
        if first and last:
            name = f"{first} {last}"
    return _wiki_escape(name)


def get_people(artifact, roles=None):
    people = []
    for event in (artifact.get("history") or {}).get("events") or []:
        for person in event.get("relatedPersons") or []:
            role = _clean(person.get("role")).lower()
            if roles is None or role in roles:
                people.append(person.get("name"))
    return people


PHOTOGRAPHER_ROLES = {"fotograf", "photographer"}


def get_creator(artifact, image=None):
    """Author of the *photograph* we upload."""
    if artifact.get("type") == "Photograph":
        names = get_people(artifact, PHOTOGRAPHER_ROLES) or [artifact.get("producer")]
    else:
        names = [(image or {}).get("photographer")]
    names = [n for n in names if _clean(n)]
    if not names:
        return "{{unknown|author}}"
    return ", ".join(dict.fromkeys(_person(n) for n in names))


# History events that record who acquired or owned the object, not who made it.
NON_PRODUCTION_EVENTS = {"accession", "förvärv", "ervervelse", "erverving", "aksesjon",
                         "innsamling", "insamling", "gave", "gåva", "kjøp", "köp",
                         "bruk", "användning", "use"}


def get_object_creator(artifact):
    """Makers of a photographed object, with their roles:
    "Gunnel Sahlin (Designer/Formgivare), Kosta Boda AB (Tillverkare)"."""
    if artifact.get("type") == "Photograph":
        return ""
    makers = []
    for event in (artifact.get("history") or {}).get("events") or []:
        if _clean(event.get("eventType")).lower() in NON_PRODUCTION_EVENTS:
            continue
        for person in event.get("relatedPersons") or []:
            name = _person(person.get("name"))
            if name:
                role = _wiki_escape(person.get("role"))
                makers.append(f"{name} ({role})" if role else name)
    if not makers and _clean(artifact.get("producer")):
        makers.append(_person(artifact.get("producer")))
    return ", ".join(dict.fromkeys(makers))


def _wiki_lines(value):
    """Free text with its line breaks kept as <br />."""
    if value is None:
        return ""
    lines = [_wiki_escape(line) for line in str(value).splitlines()]
    return "<br />\n".join(line for line in lines if line)


def _names(values):
    """Strings or {"name": ...} dicts (DiMu uses both) as escaped text."""
    out = []
    for value in values or []:
        if isinstance(value, dict):
            value = value.get("name") or value.get("description")
        if _clean(value):
            out.append(_wiki_escape(value))
    return list(dict.fromkeys(out))


def suggest_pd_reason(artifact):
    """A Commons PD template to go with {{PDMark-owner}} (which is not a license)."""
    start, end = get_years(artifact)
    year = end or start
    this_year = datetime.date.today().year
    is_photo = artifact.get("type") == "Photograph"
    if is_photo and year:
        if country_of(artifact) == "se" and year < 1969:
            return "{{PD-Sweden-photo}}"
        if country_of(artifact) == "no" and year <= this_year - 50:
            return "{{PD-Norway50}}"
    if year and year < this_year - 150:
        return "{{PD-old-assumed}}"
    return ""


def source_template(artifact, extended=False, license_info=None):
    """A call to the Commons DigitaltMuseum templates.

    Uses the template only for owners its ``/normalize`` subpage knows, unless
    ``extended`` is set (the extended templates in ``commons_templates/`` accept
    any owner). Returns (wikitext, adds_categories).
    """
    owner = _clean(artifact.get("owner")).upper()
    se = country_of(artifact) == "se"
    known = SE_TEMPLATE_OWNERS if se else NO_TEMPLATE_OWNERS
    if owner not in known and not extended:
        return "", False
    params = [known.get(owner, owner), _wiki_escape(artifact.get("identifier"))]
    collection = _wiki_escape((artifact.get("partOfCollection") or {}).get("name"))
    if collection and collection.upper() != owner:
        params.append(f"collection={collection}")
    params.append(f"id={artifact['unique_id']}")
    if owner not in known:
        params.append(f"institution={_wiki_escape(owner_name(artifact))}")
    if _clean(artifact.get("title")):
        params.append(f"title={_wiki_escape(artifact.get('title'))}")
    if license_info and license_info.get("raw"):
        params.append(f"license={_wiki_escape(license_info['raw'])}")
    name = "DigitaltMuseum Sweden" if se else "DigitaltMuseum"
    return "{{" + name + "|" + "|".join(params) + "}}", True


def owner_name(artifact):
    coll = artifact.get("partOfCollection") or {}
    return _clean((coll.get("owner") or {}).get("name")) or _clean(artifact.get("owner"))


def make_filename(artifact, image_index=0, ext="jpg"):
    """A Commons-safe, descriptive and unique file name."""
    title = _clean(artifact.get("title")) or _clean(artifact.get("type")) or "Object"
    ident = _clean(artifact.get("identifier")) or artifact.get("unique_id", "")
    owner = _clean(artifact.get("owner"))
    suffix = f" ({image_index + 1})" if image_index else ""
    name = f"{title} - {owner} {ident}{suffix}"
    return sanitize_filename(name) + "." + ext


def sanitize_filename(name, max_bytes=230):
    name = unicodedata.normalize("NFC", name)
    name = re.sub(r"[#<>\[\]|{}:/\\\x00-\x1f\x7f~]", "-", name)
    name = re.sub(r"\s+", " ", name).strip(" .-_")
    name = re.sub(r"-{2,}", "-", name)
    while len(name.encode("utf-8")) > max_bytes:
        name = name[:-1]
    return name.strip() or "DigitaltMuseum object"


def _number(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return _clean(value)
    return f"{value:g}"


def get_details(artifact):
    """Materials, techniques, measures and inscriptions from the full DiMu
    record (``artifact["details"]``, see DigitaltMuseumClient.get_details).
    simple_json does not have them."""
    full = artifact.get("details") or {}

    def listed(key, inner, field):
        value = full.get(key) or {}
        items = value.get(inner) if isinstance(value, dict) else value
        items = sorted(items or [], key=lambda i: i.get("sort") or 0)
        return [_wiki_escape(i.get(field)) for i in items if _clean(i.get(field))]

    measures = []
    for m in sorted(full.get("measures") or [], key=lambda i: i.get("sort") or 0):
        amount = _number(m.get("measure"))
        if not amount:
            continue
        text = " ".join(filter(None, [amount, _clean(m.get("unit"))]))
        label = _clean(m.get("type"))
        measures.append(_wiki_escape(f"{label}: {text}" if label else text))
    inscriptions = []
    for i in sorted(full.get("inscriptions") or [], key=lambda i: i.get("sort") or 0):
        text = _clean(i.get("text"))
        if text:
            label = _clean(i.get("type"))
            inscriptions.append(_wiki_escape(f"{label}: {text}" if label else text))
    return {
        "materials": listed("material", "materials", "material"),
        "techniques": listed("technique", "techniques", "technique"),
        "measures": measures,
        "inscriptions": inscriptions,
    }


def build_description(artifact, image=None):
    """The museum's own text in its language, then labelled facts."""
    lang = language_of(artifact)
    texts = []
    title = _wiki_escape(artifact.get("title"))
    for text in (artifact.get("description"),
                 (artifact.get("motif") or {}).get("description"),
                 (artifact.get("history") or {}).get("description"),
                 artifact.get("otherInformation")):
        text = _wiki_lines(text)
        if text and text not in texts and text != title:
            texts.append(text)

    facts = []
    alt_names = [n for n in _names(n for n in artifact.get("names") or []
                                   if isinstance(n, dict) and n.get("type") != "name")
                 if n != title]
    if alt_names:
        facts.append("Also known as: " + ", ".join(alt_names))
    object_creator = get_object_creator(artifact)
    if object_creator:
        facts.append(f"Made by: {object_creator}")
    if artifact.get("type") != "Photograph":
        # For a photographed object these describe the object, not the photo,
        # so they go in the description rather than {{Photograph}}'s fields.
        details = get_details(artifact)
        for label, key in (("Material", "materials"), ("Technique", "techniques"),
                           ("Dimensions", "measures"), ("Inscription", "inscriptions")):
            if details[key]:
                facts.append(f"{label}: " + "; ".join(details[key]))
    subjects = _names(artifact.get("subjects"))
    if subjects:
        facts.append("Subjects: " + ", ".join(subjects))
    classes = _names(artifact.get("classifications"))
    if classes:
        facts.append("Classification: " + ", ".join(classes))

    parts = []
    if texts:
        body = "<br />\n".join(texts)
        parts.append(f"{{{{{lang}|1={body}}}}}")
    parts += facts
    return "<br />\n".join(parts)


def places(artifact):
    found = []
    for key in ("place", "placeOfProduction", "locality"):
        value = artifact.get(key)
        if isinstance(value, dict):
            value = value.get("name") or value.get("description")
        if _clean(value):
            found.append(_wiki_escape(value))
    for event in (artifact.get("history") or {}).get("events") or []:
        for place in event.get("relatedPlaces") or []:
            if isinstance(place, dict) and _clean(place.get("name")):
                found.append(_wiki_escape(place["name"]))
    return ", ".join(dict.fromkeys(found))


def build_categories(artifact, extended=False):
    _, template_cats = source_template(artifact, extended)
    cats = []
    if not template_cats:
        cats.append("Images from Digitalt Museum, Sweden" if country_of(artifact) == "se"
                    else "Images from Digitalt Museum, Norway")
    return cats


def build_wikitext(artifact, image=None, license_info=None, categories=None,
                   extended_templates=False):
    image = image or (get_images(artifact) or [None])[0]
    license_info = license_info or get_license(artifact, image)
    details = get_details(artifact) if artifact.get("type") == "Photograph" else {}
    lang = language_of(artifact)
    title = _wiki_escape(artifact.get("title"))
    template, _ = source_template(artifact, extended_templates, license_info)
    url = object_url(artifact)
    owner = _wiki_escape(owner_name(artifact))
    collection = _wiki_escape((artifact.get("partOfCollection") or {}).get("name"))

    source_lines = [f"[{url} DigitaltMuseum – {owner}]"]
    if template:
        source_lines.append(template)
    if image and image.get("mediaId"):
        source_lines.append(f"Image: [https://mm.dimu.org/image/{image['mediaId']}"
                            f"?dimension=max&mediaType=image/jpeg {image['mediaId']}]")

    fields = [
        ("photographer", get_creator(artifact, image)),
        ("title", f"{{{{{lang}|1={title}}}}}" if title else ""),
        ("description", build_description(artifact, image)),
        ("depicted place", places(artifact)),
        ("date", format_date(artifact)),
        ("medium", ", ".join(details.get("materials", []) + details.get("techniques", []))),
        ("dimensions", "; ".join(details.get("measures", []))),
        ("inscriptions", "<br />\n".join(details.get("inscriptions", []))),
        ("institution", owner),
        ("department", collection if collection.upper() not in (
            _clean(artifact.get("owner")).upper(), owner.upper()) else ""),
        ("accession number", _wiki_escape(artifact.get("identifier"))),
        ("source", "<br />\n".join(source_lines)),
        ("permission", f"License on DigitaltMuseum: {_wiki_escape(license_info['raw'])}"),
    ]
    keep = {"photographer", "title", "description", "date", "source", "permission"}
    fields = [(k, v) for k, v in fields if v or k in keep]
    width = max(len(k) for k, _ in fields)
    lines = ["== {{int:filedesc}} ==", "{{Photograph"]
    lines += [f" |{k.ljust(width)} = {v}" for k, v in fields]
    lines.append("}}")
    lines += ["", "== {{int:license-header}} =="]
    if license_info.get("template"):
        lines.append(license_info["template"])
    if license_info["key"] == "pdm":
        reason = suggest_pd_reason(artifact)
        lines.append(reason or "<!-- {{PDMark-owner}} is not a license: "
                               "add a public domain template, e.g. {{PD-old-70-expired}} -->")
    lines.append("")
    if categories is None:
        categories = build_categories(artifact, extended_templates)
    for cat in categories:
        lines.append(f"[[Category:{cat}]]")
    return "\n".join(lines).rstrip() + "\n"


MAX_CAPTION_LENGTH = 250  # Commons refuses longer captions


def _plain_name(name):
    """A person's name for structured data: no wikitext, None when unknown."""
    name = _clean(name)
    if not name or name.lower() in UNKNOWN_NAMES or re.search(r"[\[\]{}|<>]", name):
        return None
    if name.count(",") == 1:
        last, first = [p.strip() for p in name.split(",")]
        if first and last:
            name = f"{first} {last}"
    return name


def creator_names(artifact, image=None):
    """Plain names of whoever made the photograph we upload."""
    if artifact.get("type") == "Photograph":
        names = get_people(artifact, PHOTOGRAPHER_ROLES) or [artifact.get("producer")]
    else:
        names = [(image or {}).get("photographer")]
    return list(dict.fromkeys(n for n in map(_plain_name, names) if n))


def default_caption(artifact):
    """Caption (file label) suggestion: the title plus where it comes from."""
    title = _clean(artifact.get("title")) or _clean(artifact.get("type")) or "Object"
    owner = owner_name(artifact)
    ident = _clean(artifact.get("identifier"))
    caption = f"{title} ({owner}, {ident})" if owner and ident else title
    return caption[:MAX_CAPTION_LENGTH]


def build_structured_data(artifact, license_info, image=None, caption=None,
                          caption_lang=None):
    """Caption and statements for Structured Data on Commons
    (the ``data`` of one wbeditentity edit)."""
    def snak(prop, value, kind="wikibase-item"):
        if kind == "wikibase-item":
            datavalue = {"type": "wikibase-entityid",
                         "value": {"entity-type": "item", "numeric-id": int(value[1:]),
                                   "id": value}}
        elif kind == "year":
            datavalue = {"type": "time", "value": {
                "time": f"+{int(value):04d}-00-00T00:00:00Z", "timezone": 0, "before": 0,
                "after": 0, "precision": 9,
                "calendarmodel": "http://www.wikidata.org/entity/Q1985727"}}
        else:
            datavalue = {"type": "string", "value": value}
        return {"snaktype": "value", "property": prop, "datavalue": datavalue}

    def claim(mainsnak, qualifiers=None):
        c = {"mainsnak": mainsnak, "type": "statement", "rank": "normal"}
        if qualifiers:
            c["qualifiers"] = {}
            for q in qualifiers:
                c["qualifiers"].setdefault(q["property"], []).append(q)
            c["qualifiers-order"] = list(c["qualifiers"])
        return c

    is_photo = artifact.get("type") == "Photograph"
    claims = [claim(snak("P7482", Q_FILE_ON_INTERNET), [
        snak("P973", object_url(artifact), "url"),
    ])]
    if license_info.get("status_qid"):
        claims.append(claim(snak("P6216", license_info["status_qid"])))
    if license_info.get("license_qid"):
        claims.append(claim(snak("P275", license_info["license_qid"])))
    claims.append(claim(snak("P1163", "image/jpeg", "string")))
    if is_photo:
        claims.append(claim(snak("P31", Q_PHOTOGRAPH)))
        start, end = get_years(artifact)
        if start and (not end or end == start):
            claims.append(claim(snak("P571", start, "year")))
    for name in creator_names(artifact, image):
        qualifiers = [snak("P2093", name, "string")]
        if is_photo or image:
            qualifiers.insert(0, snak("P3831", Q_PHOTOGRAPHER))
        claims.append(claim({"snaktype": "somevalue", "property": "P170"}, qualifiers))

    data = {"claims": claims}
    caption = _clean(caption)[:MAX_CAPTION_LENGTH]
    if caption:
        lang = _clean(caption_lang) or language_of(artifact)
        data["labels"] = {lang: {"language": lang, "value": caption}}
    return data
