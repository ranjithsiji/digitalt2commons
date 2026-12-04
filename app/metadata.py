"""Turn a DigitaltMuseum ``simple_json`` artifact into Wikimedia Commons data:
license, file name, wikitext description, categories and structured data.
"""
import datetime
import os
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

# Museums named in {{DigitaltMuseum}}, {{Oslobilder}} and
# {{DigitaltMuseum Sweden}} on Commons: template code -> (name, Wikidata
# item, Commons category). HFU, NVIM, SKMS, SM and WF have a label and a
# category there but Template:Oslobilder/normalize does not accept them,
# so they never get {{DigitaltMuseum}} (it would show "Unknown source").
MUSEUMS = {
    "ARB": ("Arbeiderbevegelsens arkiv og bibliotek", "Q16893838",
            "Media from Arbeiderbevegelsens arkiv og bibliotek"),
    "BAR": ("Oslo byarkiv", "Q11994264", "Media from the collection of Oslo City Archives"),
    "EM": ("Eidsvoll 1814", "Q11184985", "Media from the collection of Eidsvoll 1814"),
    "GM": ("Glomdalsmuseet", "Q15727804", "Media from Glomdalsmuseet"),
    "HH": ("Domkirkeodden", "Q5697531", "Media from Domkirkeodden"),
    "HS": ("Hvalfangstmuseet i Sandefjord", "Q1512515",
           "Media from the Whaling Museum in Sandefjord"),
    "HFU": ("Hardanger folkemuseum", "Q19373643", "Media from Hardanger Folkemuseum"),
    "KFS": ("DEXTRA Photo / Norsk Teknisk Museum", None,
            "Media from the Norwegian Museum of Science and Technology"),
    "LAR": ("Larvik museum", "Q11983381", "Media from the collection of Larvik Museum"),
    "NF": ("Norsk Folkemuseum", "Q937521", "Photos from Norwegian Museum of Cultural History"),
    "NF-A": ("Norsk Farmasihistorisk Museum", "Q2276082",
             "Media from the collection of Norwegian Pharmacy Museum"),
    "NSM": ("Norsk Maritimt Museum", "Q1334270", "Media from the Norwegian Maritime Museum"),
    "NTM": ("Norsk Teknisk Museum", "Q7061184",
            "Media from the Norwegian Museum of Science and Technology"),
    "NVIM": ("Norsk Vasskraft- og Industristadmuseum", "Q6976969",
             "Media from the Norsk Vasskraft- og Industristadmuseum"),
    "OMU": ("Oslo Museum", "Q6877320", "Media from the collection of Oslo Museum"),
    "UBB": ("Universitetsbiblioteket i Bergen", "Q12719270",
            "Media from the University of Bergen Library"),
    "SKMS": ("Stavanger kunstmuseum", "Q12002797",
             "Media from the collection of Museum Stavanger"),
    "SM": ("Sunnmøre museum", "Q2366575", "Media from the collection of Sunnmøre museum"),
    "SKU": ("Saviomuseet", "Q16799144", "Media from the collection of Saviomuseet"),
    "TELE": ("Telemuseet", "Q81181513", "Media from the Norwegian Telecom Museum"),
    "WF": ("Kystmuseet i Nord-Trøndelag", "Q11992651", "Media from Kystmuseet i Nord-Trøndelag"),
    "TFM-SVB": ("Sverresborg Trøndelag Folkemuseum", "Q6516903",
                "Media from Sverresborg Trøndelag Folkemuseum"),
    "ROM": ("Romsdalsmuseet", "Q6516023", "Media from Romsdalsmuseet"),
    "ØFB": ("Østfoldmuseene", "Q14556610", "Media from Østfoldmuseene"),
    "FBIB": ("Finnmark fylkesbibliotek", "Q81181423", "Images from Finnmark fylkesbibliotek"),
    "JÄM": ("Järnvägsmuseet", "Q1787641", "Images from the Swedish Railway Museum"),
    "SKA": ("Skansen", "Q725108", "Images from Skansen"),
}
# DigitaltMuseum owner codes that are not the template code.
MUSEUM_ALIASES = {"NFA": "NF-A", "S-JVM": "JÄM", "S-SKA": "SKA", "S-SKN": "SKA"}


def museum_info(artifact):
    """(name, Wikidata item, Commons category) of the artifact's museum
    when the Commons templates know it, else None."""
    owner = _clean(artifact.get("owner")).upper()
    return MUSEUMS.get(MUSEUM_ALIASES.get(owner, owner))

# Wikidata items used in structured data
Q_COPYRIGHTED = "Q50423863"
Q_PUBLIC_DOMAIN = "Q19652"
Q_DEDICATED_TO_PD = "Q88088423"
Q_FILE_ON_INTERNET = "Q74228490"
Q_PHOTOGRAPH = "Q125191"
Q_PHOTOGRAPHER = "Q33231"
Q_DIGITALTMUSEUM = "Q11125708"  # operator of the source (P137)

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


def source_template(artifact, extended=False, license_info=None, image=None):
    """The source template call and whether it adds categories.

    By default the existing {{DigitaltMuseum}} / {{DigitaltMuseum Sweden}}
    templates (used on thousands of files, never changed by this tool), and
    only for owners their ``/normalize`` subpages know, with only the two
    parameters they read. With ``extended`` the new {{DigitaltMuseum data}}
    template (commons_templates/) for every owner.
    Returns (wikitext, adds_categories).
    """
    owner = _clean(artifact.get("owner")).upper()
    se = country_of(artifact) == "se"
    if extended:
        params = [f"id={artifact['unique_id']}", f"country={'se' if se else 'no'}"]
        for key, value in (
                ("identifier", artifact.get("identifier")),
                ("institution", owner_name(artifact)),
                ("collection", (artifact.get("partOfCollection") or {}).get("name")),
                ("title", artifact.get("title")),
                ("license", (license_info or {}).get("raw")),
                ("media", (image or {}).get("mediaId")),
                ("institution_qid", (museum_info(artifact) or (None, None))[1]),
                ("category", (museum_info(artifact) or (None, None, None))[2])):
            value = _wiki_escape(value)
            if value and not (key == "collection" and value.upper() in (
                    owner, _wiki_escape(owner_name(artifact)).upper())):
                params.append(f"{key}={value}")
        return "{{DigitaltMuseum data|" + "|".join(params) + "}}", True
    known = SE_TEMPLATE_OWNERS if se else NO_TEMPLATE_OWNERS
    if owner not in known:
        return "", False
    name = "DigitaltMuseum Sweden" if se else "DigitaltMuseum"
    return f"{{{{{name}|{known[owner]}|{_wiki_escape(artifact.get('identifier'))}}}}}", True


def owner_name(artifact):
    coll = artifact.get("partOfCollection") or {}
    museum = museum_info(artifact)
    return (_clean((coll.get("owner") or {}).get("name")) or (museum and museum[0])
            or _clean(artifact.get("owner")))


IMAGE_WORDS = {"sv": "bild", "nb": "bilde", "nn": "bilete", "da": "billede"}
NUMBER_SUFFIX = re.compile(r",\s*(bild|bilde|bilete|billede|image)\s+\d+$", re.I)


def make_filename(artifact, image_index=0, ext="jpg"):
    """A Commons file name in the style of earlier DigitaltMuseum uploads:
    "Døpefat fra 1643, Norsk Folkemuseum NF.1915-1118, bilde 1.jpg".
    Objects with one image get no number."""
    title = display_title(artifact).rstrip(" .,;:")
    ident = _clean(artifact.get("identifier")) or artifact.get("unique_id", "")
    owner = owner_name(artifact) or _clean(artifact.get("owner"))
    name = f"{title}, {owner} {ident}".strip()
    name = sanitize_filename(name, max_bytes=215)
    if len(get_images(artifact)) > 1:
        word = IMAGE_WORDS.get(language_of(artifact), "image")
        name += f", {word} {image_index + 1}"
    return name + "." + ext


def numbered_filename(filename, artifact, index):
    """The name of image ``index`` of the object, following the user's
    (possibly edited) name of another image of it."""
    stem, ext = os.path.splitext(filename)
    if len(get_images(artifact)) <= 1:
        return filename
    word = IMAGE_WORDS.get(language_of(artifact), "image")
    match = NUMBER_SUFFIX.search(stem)
    if match:
        stem, word = stem[:match.start()], match.group(1)
    return f"{stem}, {word} {index + 1}{ext or '.jpg'}"


def object_filenames(artifact, filename=None, index=0):
    """File names of all images of the object; ``filename`` (of image
    ``index``) sets the pattern, else the suggested names are used."""
    count = len(get_images(artifact))
    if filename is None:
        return [make_filename(artifact, k) for k in range(count)]
    return [numbered_filename(filename, artifact, k) for k in range(count)]


def other_versions(filenames, index):
    """A <gallery> of the object's other images, for |other versions=."""
    others = [f"File:{name}" for k, name in enumerate(filenames) if k != index]
    if not others:
        return ""
    return "\n<gallery>\n" + "\n".join(others) + "\n</gallery>"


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
        out = []
        for item in items:
            text = _clean(item.get(field))
            if not text:
                continue
            note = _clean(item.get("description"))  # e.g. Friblåst (fastblåst)
            out.append(_wiki_escape(f"{text} ({note})" if note else text))
        return out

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
            qualifier = _clean(i.get("code"))  # e.g. Signatur (Sekundär)
            if label and qualifier:
                label = f"{label} ({qualifier})"
            elif qualifier:
                label = qualifier
            inscriptions.append(_wiki_escape(f"{label}: {text}" if label else text))
    license_notes = [_clean(lic.get("comment")) for lic in full.get("licenses") or []
                     if _clean(lic.get("comment"))]
    return {
        "materials": listed("material", "materials", "material"),
        "techniques": listed("technique", "techniques", "technique"),
        "measures": measures,
        "inscriptions": inscriptions,
        "titles": [_clean(t.get("title")) for t in full.get("titles") or []
                   if isinstance(t, dict) and _clean(t.get("title"))],
        "license_note": license_notes[0] if license_notes else "",
        "acquisition": get_acquisition(artifact),
    }


ACQUISITION_EVENTS = {"accession", "förvärv", "ervervelse", "erverving", "aksesjon",
                      "innsamling", "insamling", "gave", "gåva", "kjøp", "köp"}


def _full_events(artifact):
    return ((artifact.get("details") or {}).get("eventWrap") or {}).get("events") or []


def _life_years(artifact):
    """uuid (lower case) -> "1943" or "1908–1999", from the full record."""
    years = {}
    for event in _full_events(artifact):
        for person in event.get("relatedPersons") or []:
            span = (person.get("info") or {}).get("timespan") or {}
            born, died = span.get("fromYear"), span.get("toYear")
            if person.get("uuid") and (born or died):
                years[person["uuid"].lower()] = f"{born or ''}–{died}" if died else str(born)
    return years


def _date_text(span):
    """"2024-02-16" from a DiMu timespan, else the year."""
    m = re.match(r"^(\d{4})(\d{2})(\d{2})", _clean(span.get("fromDate")))
    if m and (m.group(2), m.group(3)) != ("01", "01"):
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return str(span.get("fromYear") or "")


def get_acquisition(artifact):
    """How the museum got the object, e.g. "Gåva av konstnären, 2024-02-16
    (Givare till museet: Susanne Jöker Johnsen)"."""
    events = _full_events(artifact) or (artifact.get("history") or {}).get("events") or []
    out = []
    for event in events:
        if _clean(event.get("eventType")).lower() not in ACQUISITION_EVENTS:
            continue
        parts = [_clean(event.get("description"))] if _clean(event.get("description")) else []
        when = _date_text(event.get("timespan") or {})
        if when:
            parts.append(when)
        people = []
        for person in event.get("relatedPersons") or []:
            role = person.get("role")
            role = _clean(role.get("name") if isinstance(role, dict) else role)
            name = _plain_name(person.get("name")) or ""
            if name:
                people.append(f"{role}: {name}" if role else name)
        text = ", ".join(parts)
        if people:
            text = f"{text} ({'; '.join(people)})" if text else "; ".join(people)
        if text:
            out.append(_wiki_escape(text))
    return out


def object_title(artifact):
    """The object's own title ("Ripples"); the record's ``title`` is often only
    the designation ("Vas")."""
    if not artifact.get("details"):
        return ""
    designation = _clean(artifact.get("title"))
    for title in get_details(artifact)["titles"]:
        if title.lower() != designation.lower():
            return title
    return ""


def display_title(artifact):
    """'Ripples (Vas)' when the object has its own title, else 'Vas'."""
    designation = _clean(artifact.get("title")) or _clean(artifact.get("type")) or "Object"
    title = object_title(artifact)
    return f"{title} ({designation})" if title else designation


def makers(artifact):
    """[(name, role, life years, type)] of the people and firms that made the object."""
    years = _life_years(artifact)
    out = []
    for event in (artifact.get("history") or {}).get("events") or []:
        if _clean(event.get("eventType")).lower() in NON_PRODUCTION_EVENTS:
            continue
        for person in event.get("relatedPersons") or []:
            name = _clean(person.get("name"))
            role = _clean(person.get("role"))
            if not name or role.lower() in PHOTOGRAPHER_ROLES or "avbild" in role.lower():
                continue  # photographers and depicted people are not makers
            out.append((name, role, years.get(_clean(person.get("uuid")).lower(), ""),
                        person.get("type")))
    if not out and _clean(artifact.get("producer")):
        out.append((_clean(artifact.get("producer")), "", "", None))
    seen, unique = set(), []
    for item in out:
        if (item[0], item[1]) not in seen:
            seen.add((item[0], item[1]))
            unique.append(item)
    return unique


def depicted_people(artifact):
    people = []
    for event in (artifact.get("history") or {}).get("events") or []:
        for person in event.get("relatedPersons") or []:
            role = _clean(person.get("role")).lower()
            if "avbild" in role or "depicted" in role:
                people.append(_person(person.get("name")))
    return ", ".join(dict.fromkeys(p for p in people if p))


def production_places(artifact):
    found = []
    for event in (artifact.get("history") or {}).get("events") or []:
        if _clean(event.get("eventType")).lower() in NON_PRODUCTION_EVENTS:
            continue
        for place in event.get("relatedPlaces") or []:
            if isinstance(place, dict) and _clean(place.get("name")):
                found.append(_wiki_escape(place["name"]))
    if _clean(artifact.get("placeOfProduction")):
        found.append(_wiki_escape(artifact["placeOfProduction"]))
    found = list(dict.fromkeys(found))
    # "Sverige, Småland" says less than "Sverige, Småland, Transjö": keep the longer.
    return "; ".join(p for p in found
                     if not any(o != p and o.startswith(p + ",") for o in found))


# Object types whose photographs show someone else's work.
OBJECT_TYPES = {"Thing", "Artdesign", "Fineart", "Architecture", "Building", "Design"}


def copyright_warning(artifact):
    """A warning when the photographed object itself may still be protected by
    copyright (Commons:Derivative works), else ''."""
    if artifact.get("type") not in OBJECT_TYPES:
        return ""
    start, end = get_years(artifact)
    year = end or start
    this_year = datetime.date.today().year
    people = [m for m in makers(artifact)
              if m[3] == "Person" or "," in m[0] or "design" in m[1].lower()
              or "konstnär" in m[1].lower() or "kunstner" in m[1].lower()]
    note = get_details(artifact)["license_note"] if artifact.get("details") else ""
    image_only = bool(re.search(r"endast bild|bare bilde|kun bilde|only (the )?image|"
                                r"gäller endast|egen upphovsrätt|egen opphavsrett", note, re.I))
    recent = bool(year) and year > this_year - 140
    if not ((people and (recent or not year)) or (image_only and recent)):
        return ""
    names = ", ".join(_plain_name(m[0]) or m[0] for m in people) or "its maker"
    made = f"made in {year}" if year else "of unknown date"
    text = (f"The license on DigitaltMuseum covers the photograph. The object itself "
            f"({made}, by {names}) may still be protected by copyright as a work of art "
            f"or applied art. Commons keeps photos of copyrighted objects only with the "
            f"artist's permission (see Commons:Derivative works). Upload only if the object "
            f"is in the public domain, too simple to be protected, or the artist agreed.")
    if note:
        text += f' DigitaltMuseum notes: "{note}".'
    return text


def museum_text(artifact):
    """The museum's own description texts as wikitext lines, or ''."""
    texts = []
    title = _wiki_escape(artifact.get("title"))
    for text in (artifact.get("description"),
                 (artifact.get("motif") or {}).get("description"),
                 (artifact.get("history") or {}).get("description"),
                 artifact.get("otherInformation")):
        text = _wiki_lines(text)
        if text and text not in texts and text != title:
            texts.append(text)
    return "<br />\n".join(texts)


def clean_translation(text):
    """Machine translated wikitext lines, made safe for a template parameter."""
    lines = re.split(r"\s*<br\s*/?>\s*", text or "", flags=re.I)
    return "<br />\n".join(_wiki_escape(line) for line in lines if _clean(line))


def build_description(artifact, image=None, english=None, object_fields=False):
    """The museum's own text in its language (and in English when a
    translation is given), then labelled facts. With ``object_fields`` the
    makers and object details are left out: {{Artwork}} has fields for them."""
    lang = language_of(artifact)
    title = _wiki_escape(artifact.get("title"))
    body = museum_text(artifact)

    facts = []
    alt_names = [n for n in _names(n for n in artifact.get("names") or []
                                   if isinstance(n, dict) and n.get("type") != "name")
                 if n != title]
    if alt_names:
        facts.append("Also known as: " + ", ".join(alt_names))
    object_creator = "" if object_fields else get_object_creator(artifact)
    if object_creator:
        facts.append(f"Made by: {object_creator}")
    if artifact.get("type") != "Photograph" and not object_fields:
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
    if body:
        parts.append(f"{{{{{lang}|1={body}}}}}")
        english = clean_translation(english)
        if english and lang != "en":
            parts.append(f"{{{{en|1={english}}}}}")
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
        museum = museum_info(artifact)
        if museum and museum[2]:
            cats.append(museum[2])
    return cats


def build_wikitext(artifact, image=None, license_info=None, categories=None,
                   extended_templates=False, translations=None, image_index=None,
                   filenames=None, wikidata=None):
    """The file page: {{Photograph}} for photographs, {{Artwork}} for
    photographed objects (with only what Wikidata lacks when the object has
    a Wikidata item). ``translations`` may hold English "title" and
    "description"; ``filenames`` are the names of all the object's images,
    linked to each other with |other versions=."""
    translations = translations or {}
    images = get_images(artifact)
    if image_index is None:
        image_index = images.index(image) if image in images else 0
    image = image or (images[image_index] if images else None)
    license_info = license_info or get_license(artifact, image)
    is_photo = artifact.get("type") == "Photograph"
    details = get_details(artifact)
    lang = language_of(artifact)
    title = _wiki_escape(artifact.get("title"))
    template, _ = source_template(artifact, extended_templates, license_info, image)
    url = object_url(artifact)
    owner = _wiki_escape(owner_name(artifact))
    collection = _wiki_escape((artifact.get("partOfCollection") or {}).get("name"))
    department = collection if collection.upper() not in (
        _clean(artifact.get("owner")).upper(), owner.upper()) else ""
    if filenames is None:
        filenames = object_filenames(artifact)
    versions = other_versions(filenames, image_index)

    source_lines = [f"[{url} DigitaltMuseum – {owner}]"]
    if template:
        source_lines.append(template)
    if image and image.get("mediaId"):
        source_lines.append(f"Image: [https://mm.dimu.org/image/{image['mediaId']}"
                            f"?dimension=max&mediaType=image/jpeg {image['mediaId']}]")
    permission = f"License on DigitaltMuseum: {_wiki_escape(license_info['raw'])}"
    if details.get("license_note"):
        permission += f"<br />\n{_wiki_escape(details['license_note'])}"
    description = build_description(artifact, image, translations.get("description"),
                                    object_fields=not is_photo)
    history = "<br />\n".join(get_acquisition(artifact)) if artifact.get("details") else ""
    medium = ", ".join(details.get("materials", []) + details.get("techniques", []))

    if is_photo:
        name = "Photograph"
        fields = [
            ("photographer", get_creator(artifact, image)),
            ("title", _title_field(lang, title, translations.get("title"))),
            ("description", description),
            ("depicted people", depicted_people(artifact)),
            ("depicted place", places(artifact)),
            ("date", format_date(artifact)),
            ("medium", medium),
            ("dimensions", "; ".join(details.get("measures", []))),
            ("inscriptions", "<br />\n".join(details.get("inscriptions", []))),
            ("institution", owner),
            ("department", department),
            ("accession number", _wiki_escape(artifact.get("identifier"))),
            ("object history", history),
            ("source", "<br />\n".join(source_lines)),
            ("permission", permission),
            ("other versions", versions),
            ("wikidata", wikidata or ""),
        ]
        keep = {"photographer", "title", "description", "date", "source", "permission"}
    else:
        name = "Artwork"
        photographer = get_creator(artifact, image)
        author = owner if "{{unknown" in photographer else f"{photographer} / {owner}"
        own_title = _wiki_escape(object_title(artifact))
        fields = [
            ("artist", "" if wikidata else _artists(artifact)),
            ("author", author),
            ("title", "" if wikidata else (
                own_title or _title_field(lang, title, translations.get("title")))),
            ("object type", "" if wikidata or not own_title else
                _title_field(lang, title, translations.get("title"))),
            ("description", description),
            ("date", "" if wikidata else format_date(artifact)),
            ("medium", "" if wikidata else medium),
            ("dimensions", "; ".join(details.get("measures", []))),
            ("inscriptions", "<br />\n".join(details.get("inscriptions", []))),
            ("institution", "" if wikidata else owner),
            ("department", "" if wikidata else department),
            ("accession number", "" if wikidata else _wiki_escape(artifact.get("identifier"))),
            ("place of creation", "" if wikidata else production_places(artifact)),
            ("object history", history),
            ("source", "<br />\n".join(source_lines)),
            ("permission", permission),
            ("other versions", versions),
            ("wikidata", wikidata or ""),
        ]
        keep = {"author", "description", "source", "permission"}
    fields = [(k, v) for k, v in fields if v or k in keep]
    width = max(len(k) for k, _ in fields)
    lines = ["== {{int:filedesc}} ==", "{{" + name]
    lines += [f" |{k.ljust(width)} = {v}" for k, v in fields]
    lines.append("}}")
    lines += ["", "== {{int:license-header}} =="]
    if license_info.get("template"):
        lines.append(license_info["template"])
    if license_info["key"] == "pdm":
        reason = suggest_pd_reason(artifact)
        lines.append(reason or "<!-- {{PDMark-owner}} is not a license: "
                               "add a public domain template, e.g. {{PD-old-70-expired}} -->")
    # Asks a license reviewer to confirm the license on DigitaltMuseum.
    lines.append("{{LicenseReview}}")
    lines.append("")
    if categories is None:
        categories = build_categories(artifact, extended_templates)
    for cat in categories:
        lines.append(f"[[Category:{cat}]]")
    return "\n".join(lines).rstrip() + "\n"


def _artists(artifact):
    """Makers for {{Artwork}}'s |artist=, one per line:
    "Susanne Jöker Johnsen (Formgivare, born 1966)"."""
    out = []
    for name, role, years, _ in makers(artifact):
        extra = [_wiki_escape(role)] if role else []
        if years:
            extra.append(years if "–" in years else f"born {years}")
        person = _person(name)
        out.append(f"{person} ({', '.join(extra)})" if extra else person)
    return "<br />\n".join(out)


def adapt_wikitext(wikitext, artifact, from_index, to_index, filenames, old_filenames=None):
    """The user's description of image ``from_index``, made to fit image
    ``to_index`` of the same object: its image link, photographer and
    other versions gallery. Parts the user rewrote are left alone."""
    images = get_images(artifact)
    src, dst = images[from_index], images[to_index]
    text = wikitext
    if src.get("mediaId") and dst.get("mediaId"):
        text = text.replace(src["mediaId"], dst["mediaId"])
    if artifact.get("type") != "Photograph":
        old, new = get_creator(artifact, src), get_creator(artifact, dst)
        if old != new and "{{unknown" not in old:
            text = text.replace(old, new if "{{unknown" not in new else "", 1)
    old_gallery = other_versions(old_filenames or filenames, from_index)
    new_gallery = other_versions(filenames, to_index)
    if old_gallery and old_gallery in text:
        text = text.replace(old_gallery, new_gallery, 1)
    return text


ENGLISH_BLOCK = re.compile(r"(?:<br\s*/?>\s*\n?|[ \t]+)?\{\{en\|1=[^{}]*\}\}")


def strip_english(wikitext):
    """The description without its {{en|1=...}} parts."""
    return ENGLISH_BLOCK.sub("", wikitext)


def _title_field(lang, title, english=None):
    if not title:
        return ""
    field = f"{{{{{lang}|1={title}}}}}"
    english = _wiki_escape(english)
    if english and lang != "en" and english.lower() != title.lower():
        field += f" {{{{en|1={english}}}}}"
    return field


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


def default_caption(artifact, title=None):
    """Caption (file label) suggestion: the title plus where it comes from.
    ``title`` replaces the museum's title, e.g. with an English translation."""
    title = _clean(title) or _clean(artifact.get("title")) or _clean(artifact.get("type")) \
        or "Object"
    owner = owner_name(artifact)
    ident = _clean(artifact.get("identifier"))
    caption = f"{title} ({owner}, {ident})" if owner and ident else title
    return caption[:MAX_CAPTION_LENGTH]


def build_structured_data(artifact, license_info, image=None, caption=None,
                          caption_lang=None, caption_en=None, wikidata=None):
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
        snak("P137", Q_DIGITALTMUSEUM),
    ])]
    if wikidata:
        if is_photo:
            # A scan of a photograph is a faithful copy of it.
            claims.append(claim(snak("P6243", wikidata)))
        else:
            # A photo of an object: what it shows and what it is about.
            claims.append(claim(snak("P180", wikidata)))
            claims.append(claim(snak("P921", wikidata)))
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
    caption_en = _clean(caption_en)[:MAX_CAPTION_LENGTH]
    if caption_en and "en" not in data.get("labels", {}):
        data.setdefault("labels", {})["en"] = {"language": "en", "value": caption_en}
    return data
