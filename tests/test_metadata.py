from app import metadata
from tests.conftest import NC_THING, PD_PHOTO


def test_license_mapping():
    norm = metadata.normalize_license_code
    assert norm({"system": "CC", "code": "by-sa"}) == "by-sa"
    assert norm({"system": "CC", "code": "CC BY-ND"}) == "by-nd"
    assert norm({"system": "CC", "code": "CC0 1.0"}) == "cc0"
    assert norm({"system": "CC", "code": "PDM"}) == "pdm"
    assert norm({"system": "AC", "code": "1"}) == "copyright"
    assert norm({"system": None, "code": "©"}) == "copyright"


def test_image_license_wins():
    artifact = dict(NC_THING, images=[{"mediaId": "a", "licenses": [
        {"system": "CC", "code": "by"}]}])
    lic = metadata.get_license(artifact, artifact["images"][0])
    assert lic["key"] == "by" and lic["free"]


def test_nonfree_license():
    lic = metadata.get_license(NC_THING, NC_THING["images"][0])
    assert not lic["free"] and lic["template"] is None


def test_swedish_pd_photo_wikitext():
    text = metadata.build_wikitext(PD_PHOTO)
    # The existing template, with only the parameters it reads.
    assert "{{DigitaltMuseum Sweden|JÄM|JvmKDAM00787}}" in text
    assert "{{PDMark-owner}}\n{{PD-Sweden-photo}}" in text
    assert "{{sv|1=Bogserbåten" in text
    assert "|date             = 1966" in text
    assert "[[Category:" not in text  # the template categorizes


def test_unknown_owner_falls_back_to_plain_link():
    text = metadata.build_wikitext(NC_THING)
    assert "{{DigitaltMuseum" not in text
    assert "[https://digitaltmuseum.no/011023290718 DigitaltMuseum – Some Museum]" in text
    assert "[[Category:Images from Digitalt Museum, Norway]]" in text
    assert "{{Artwork\n" in text
    assert " |author           = Haakon Michael Harriss / Some Museum" in text
    assert " |artist           = Ola Hansen" in text
    assert "Limklemme &#124; test" in text  # pipes escaped


def test_extended_templates_cover_unknown_owner():
    text = metadata.build_wikitext(NC_THING, extended_templates=True)
    assert "{{DigitaltMuseum data|id=011023290718|country=no|identifier=NFL.25695|" \
           "institution=Some Museum|title=Limklemme &#124; test|license=CC by-nc}}" in text
    assert "{{DigitaltMuseum|" not in text and "[[Category:Images from" not in text
    text = metadata.build_wikitext(PD_PHOTO, extended_templates=True)
    assert "{{DigitaltMuseum data|id=021018179726|country=se|" in text
    assert "collection=Järnvägsmuseets foton" in text


def test_filename():
    assert metadata.make_filename(NC_THING) == "Limklemme - test, Some Museum NFL.25695, bilde 1.jpg"
    assert metadata.make_filename(NC_THING, 1).endswith(", bilde 2.jpg")
    assert metadata.make_filename(PD_PHOTO) == 'Bogserbåten "Simson", Järnvägsmuseet JvmKDAM00787.jpg'
    # Names of the other images follow the user's edited name.
    assert metadata.object_filenames(NC_THING, "My clamp, bilde 2.jpg", 1) == \
        ["My clamp, bilde 1.jpg", "My clamp, bilde 2.jpg"]
    assert metadata.object_filenames(NC_THING, "My clamp.jpg", 0) == \
        ["My clamp, bilde 1.jpg", "My clamp, bilde 2.jpg"]
    assert metadata.sanitize_filename("a/b:c#d[e]") == "a-b-c-d-e"
    assert len(metadata.sanitize_filename("ø" * 300).encode()) <= 230


def test_structured_data():
    lic = metadata.get_license(PD_PHOTO, PD_PHOTO["images"][0])
    claims = metadata.build_structured_data(PD_PHOTO, lic)["claims"]
    props = [c["mainsnak"]["property"] for c in claims]
    assert props == ["P7482", "P6216", "P1163", "P31", "P571"]
    assert claims[4]["mainsnak"]["datavalue"]["value"]["time"] == "+1966-00-00T00:00:00Z"
    assert claims[0]["qualifiers"]["P973"][0]["datavalue"]["value"] == \
        "https://digitaltmuseum.se/021018179726"


def test_cc_license_version():
    art = {**NC_THING, "licenses": [{"code": "by-sa", "system": "CC"}]}
    lic = metadata.get_license(art, {"licenses": []})
    assert lic["label"] == "CC BY-SA 4.0" and lic["template"] == "{{Cc-by-sa-4.0}}"
    assert lic["license_qid"] == "Q18199165"
    lic = metadata.get_license(art, {"licenses": [{"code": "by-3.0", "system": "CC"}]})
    assert lic["template"] == "{{Cc-by-3.0}}" and lic["license_qid"] == "Q14947546"
    assert metadata.get_license(art, {}, cc_version="3.0")["template"] == "{{Cc-by-sa-3.0}}"


GLASS_DETAILS = {
    "measures": [{"measure": 300.0, "sort": 2, "type": "Höjd", "unit": "mm"},
                 {"measure": 155.0, "sort": 1, "type": "Diameter", "unit": "mm"}],
    "material": {"materials": [{"sort": 1, "material": "Glas"},
                               {"sort": 2, "material": "Halvkristall"}]},
    "technique": {"techniques": [{"sort": 1, "technique": "Friblåst"}]},
    "inscriptions": [{"sort": 1, "type": "Signering", "text": 'Kosta Boda "Boogie"'}],
}


def test_object_details_go_in_description():
    art = {**NC_THING, "licenses": [{"code": "by", "system": "CC"}],
           "details": GLASS_DETAILS}
    text = metadata.build_wikitext(art)
    assert " |medium           = Glas, Halvkristall, Friblåst" in text
    assert " |dimensions       = Diameter: 155 mm; Höjd: 300 mm" in text
    assert ' |inscriptions     = Signering: Kosta Boda "Boogie"' in text
    assert "Material:" not in text and "{{Cc-by-4.0}}\n{{LicenseReview}}" in text


def test_multiple_images_link_each_other():
    art = {**NC_THING, "licenses": [{"code": "by", "system": "CC"}]}
    names = metadata.object_filenames(art)
    first = metadata.build_wikitext(art, image_index=0)
    second = metadata.build_wikitext(art, image_index=1)
    assert f"<gallery>\nFile:{names[1]}\n</gallery>" in first
    assert f"<gallery>\nFile:{names[0]}\n</gallery>" in second
    assert "Haakon Michael Harriss" in first and "Haakon Michael Harriss" not in second
    # The user's text for image 1, made to fit image 2.
    edited = first.replace("|description      = ", "|description      = Checked by me")
    adapted = metadata.adapt_wikitext(edited, art, 0, 1, names)
    assert "Checked by me" in adapted
    assert f"File:{names[0]}" in adapted and f"File:{names[1]}" not in adapted
    assert "Haakon Michael Harriss" not in adapted
    assert " |author           = Some Museum\n" in adapted  # no stray " / "


def test_wikidata_item_leaves_object_facts_to_wikidata():
    art = {**NC_THING, "licenses": [{"code": "by", "system": "CC"}], "details": GLASS_DETAILS}
    text = metadata.build_wikitext(art, wikidata="Q63753224")
    assert " |wikidata       = Q63753224" in text
    assert "|artist" not in text and "|institution" not in text
    assert "|dimensions" in text  # rarely on Wikidata
    lic = metadata.get_license(art)
    props = [c["mainsnak"]["property"] for c in
             metadata.build_structured_data(art, lic, wikidata="Q63753224")["claims"]]
    assert "P180" in props and "P921" in props and "P6243" not in props
    props = [c["mainsnak"]["property"] for c in
             metadata.build_structured_data(PD_PHOTO, lic, wikidata="Q1")["claims"]]
    assert "P6243" in props and "P180" not in props


def test_photo_details_use_photograph_fields():
    art = {**PD_PHOTO, "details": GLASS_DETAILS}
    text = metadata.build_wikitext(art)
    assert "|medium           = Glas, Halvkristall, Friblåst" in text
    assert "Dimensions:" not in text


def test_caption_and_creator():
    art = {**NC_THING, "licenses": [{"code": "by", "system": "CC"}]}
    image = {"mediaId": "x", "photographer": "Larsen, Kari", "licenses": []}
    sd = metadata.build_structured_data(art, metadata.get_license(art, image), image,
                                        caption="A glue clamp", caption_lang="en")
    assert sd["labels"] == {"en": {"language": "en", "value": "A glue clamp"}}
    creator = [c for c in sd["claims"] if c["mainsnak"]["property"] == "P170"][0]
    assert creator["mainsnak"]["snaktype"] == "somevalue"
    assert creator["qualifiers"]["P2093"][0]["datavalue"]["value"] == "Kari Larsen"
    assert "labels" not in metadata.build_structured_data(art, metadata.get_license(art))
    assert metadata.default_caption(PD_PHOTO) == \
        'Bogserbåten "Simson". (Järnvägsmuseet, JvmKDAM00787)'


def test_glass_object_description():
    """Shapes from the live record 021026704191 (Kosta Boda glass sculpture)."""
    art = {**NC_THING, "type": "Thing", "producer": None, "title": "Glasskulptur",
           "owner": "S-KPS", "licenses": [{"code": "by", "system": "CC"}],
           "description": ('Glasskulptur "Boogie".\nKonstnär: Gunnel Sahlin.\n\n'
                           "Funktion: Glasskulptur"),
           "subjects": [{"name": "Skulpturer"}, {"name": "Konst"}],
           "names": [{"name": "Glasskulptur", "type": "name"}],
           "history": {"events": [
               {"eventType": "Produktion", "relatedPersons": [
                   {"role": "Tillverkare", "name": "Kosta Boda AB"},
                   {"role": "Designer/Formgivare", "name": "Sahlin, Gunnel"}],
                "timespan": {"fromYear": 1989, "toYear": 1989}},
               {"eventType": "Accession", "relatedPersons": [
                   {"role": "Förvärvat från", "name": "Sahlin, Gunnel"}]}]}}
    desc = metadata.build_description(art)
    assert desc.startswith('{{sv|1=Glasskulptur "Boogie".<br />\nKonstnär: Gunnel Sahlin.'
                           '<br />\nFunktion: Glasskulptur}}')
    assert "Made by: Kosta Boda AB (Tillverkare), Gunnel Sahlin (Designer/Formgivare)" in desc
    assert "Förvärvat" not in desc
    assert "Subjects: Skulpturer, Konst" in desc and "{'name'" not in desc


def test_production_places_keep_most_specific():
    art = {"history": {"events": [{"eventType": "Produktion", "relatedPlaces": [
        {"name": "Sverige, Småland, Transjö, Transjö glasbruk"},
        {"name": "Sverige, Småland, Transjö"}, {"name": "Norge, Oslo"}]}]}}
    assert metadata.production_places(art) == \
        "Sverige, Småland, Transjö, Transjö glasbruk; Norge, Oslo"


def test_museum_known_to_commons_but_not_to_the_template():
    # SKMS has a label and category in {{DigitaltMuseum}} but
    # Template:Oslobilder/normalize refuses it ("Unknown source").
    art = dict(NC_THING, owner="SKMS", partOfCollection=None)
    text = metadata.build_wikitext(art)
    assert "{{DigitaltMuseum|" not in text
    assert "DigitaltMuseum – Stavanger kunstmuseum]" in text  # name, not "SKMS"
    assert "[[Category:Images from Digitalt Museum, Norway]]" in text
    assert "[[Category:Media from the collection of Museum Stavanger]]" in text
    assert metadata.make_filename(art).endswith(", Stavanger kunstmuseum NFL.25695, bilde 1.jpg")


def test_template_museum_gets_no_extra_category():
    art = dict(NC_THING, owner="LAR", partOfCollection=None)
    text = metadata.build_wikitext(art)
    assert "{{DigitaltMuseum|LAR|NFL.25695}}" in text
    assert "[[Category:" not in text  # the template adds both categories
    assert "DigitaltMuseum – Larvik museum]" in text


def test_extended_template_gets_wikidata_and_category():
    art = dict(NC_THING, owner="NVIM")
    text = metadata.build_wikitext(art, extended_templates=True)
    assert "|institution_qid=Q6976969|" \
           "category=Media from the Norsk Vasskraft- og Industristadmuseum}}" in text
    text = metadata.build_wikitext(PD_PHOTO, extended_templates=True)
    assert "|institution_qid=Q1787641|category=Images from the Swedish Railway Museum}}" in text


def test_no_image_server_link_on_commons():
    # The image server address is not in the API documentation: never link it.
    art = {**NC_THING, "licenses": [{"code": "by", "system": "CC"}]}
    for extended in (False, True):
        text = metadata.build_wikitext(art, image_index=1, extended_templates=extended)
        assert "dimu.org/image" not in text and "dimension=" not in text
