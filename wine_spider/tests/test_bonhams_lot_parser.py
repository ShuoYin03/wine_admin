import pytest
from wine_spider.services.bonhams_client import BonhamsClient
from wine_spider.helpers.bonhams.lot_parser import BonhamsLotParser


def test_client_parses_auction_api_response_without_regex_name_error():
    client = BonhamsClient()
    response = {
        "results": [
            {
                "hits": [
                    {
                        "document": {
                            "id": "32584",
                            "auctionTitle": "Pacific Provenance: Refined Wines",
                            "dates": {
                                "start": {
                                    "timezone": {"iana": "Europe/London"},
                                    "datetime": "2026-06-01T10:00:00+00:00",
                                },
                                "end": {"datetime": "2026-06-02T10:00:00+00:00"},
                            },
                            "year": "2026",
                            "month": "June",
                            "auctionType": "ONLINE",
                        }
                    }
                ]
            }
        ]
    }

    auctions = client.parse_auction_api_response(response)

    assert len(auctions) == 1
    assert auctions[0]["external_id"] == "32584"
    assert auctions[0]["auction_house"] == "Bonhams"
    assert auctions[0]["city"] == "London"


def test_parser_uses_catalog_desc_bold_entries_as_lot_components():
    parser = BonhamsLotParser()
    catalog_desc = """
    <div class="LotHeading">Port</div><div class="LotName"></div>
    <div class="LotDesc">
      <B>Cockburn's, 1950 (1 x 750ml)</B><I><br />Region: Portugal</I><br />
      <B>Taylor's, Vargellas Vinha Velha, 2011 (3 x 750ml)</B><I><br />Region: Portugal</I>
    </div>
    """

    components = parser.parse_components(
        "Cockburn's, 1950 (1 x 750ml) Taylor's, Vargellas Vinha Velha, 2011 (3 x 750ml)",
        catalog_desc,
    )

    assert [component.title for component in components] == [
        "Cockburn's, 1950 (1 x 750ml)",
        "Taylor's, Vargellas Vinha Velha, 2011 (3 x 750ml)",
    ]
    assert [component.producer for component in components] == ["Cockburn's", "Taylor's"]
    assert [component.vintage for component in components] == ["1950", "2011"]
    assert [component.unit_format for component in components] == ["750 ml", "750 ml"]
    assert [component.region for component in components] == ["Portugal", "Portugal"]


def test_parser_does_not_use_lwin_fuzzy_guess_for_producer():
    parser = BonhamsLotParser()
    catalog_desc = """
    <div class="LotDesc">
      <B>Produttori del Barbaresco, Riserva Cru Assortment, 2020 (9 x 750ml)</B><I><br />Region: Piedmont</I><br />
      <B>Canalicchio di Sopra, Brunello di Montalcino, 2019 (6 x 750ml)</B><I><br />Region: Tuscany</I>
    </div>
    """

    components = parser.parse_components(
        "Produttori del Barbaresco, Riserva Cru Assortment, 2020 (9 x 750ml) "
        "Canalicchio di Sopra, Brunello di Montalcino, 2019 (6 x 750ml)",
        catalog_desc,
    )

    assert [component.producer for component in components] == [
        "Produttori del Barbaresco",
        "Canalicchio di Sopra",
    ]


def test_parser_falls_back_to_title_bracket_split_when_catalog_desc_is_missing():
    parser = BonhamsLotParser()

    components = parser.parse_components(
        "Dom Pérignon, 1999 (12 x 750ml) Opus One, 2015 (6 x 750ml)",
        None,
    )

    assert [component.title for component in components] == [
        "Dom Pérignon, 1999 (12 x 750ml)",
        "Opus One, 2015 (6 x 750ml)",
    ]
    assert [component.producer for component in components] == ["Dom Pérignon", "Opus One"]


def test_client_maps_catalog_components_to_lot_detail_items():
    client = BonhamsClient()
    response = {
        "results": [
            {
                "hits": [
                    {
                        "document": {
                            "id": "32214-362",
                            "auctionId": "32214",
                            "title": (
                                "Produttori del Barbaresco, Riserva Cru Assortment, 2020 (9 x 750ml) "
                                "Canalicchio di Sopra, Brunello di Montalcino, 2019 (6 x 750ml)"
                            ),
                            "catalogDesc": (
                                "<div class='LotDesc'>"
                                "<B>Produttori del Barbaresco, Riserva Cru Assortment, 2020 (9 x 750ml)</B>"
                                "<I><br />Region: Piedmont</I><br />"
                                "<B>Canalicchio di Sopra, Brunello di Montalcino, 2019 (6 x 750ml)</B>"
                                "<I><br />Region: Tuscany</I>"
                                "</div>"
                            ),
                            "department": {"name": "Wine"},
                            "currency": {"iso_code": "GBP"},
                            "price": {"hammerPrice": 0, "estimateLow": 100, "estimateHigh": 200},
                            "status": "UNSOLD",
                            "hammerTime": {"datetime": "2026-01-01T00:00:00+00:00"},
                            "region": {"name": "United Kingdom"},
                            "country": {"name": "United Kingdom"},
                        }
                    }
                ]
            }
        ]
    }

    [(lot_item, lot_detail_items)] = client.parse_lot_api_response(response)

    assert lot_item["region"] == "Piedmont"
    assert lot_item["country"] == "Italy"
    assert [item["lot_producer"] for item in lot_detail_items] == [
        "Produttori del Barbaresco",
        "Canalicchio di Sopra",
    ]
    assert [item["vintage"] for item in lot_detail_items] == [2020, 2019]
    assert [item["unit_format"] for item in lot_detail_items] == ["750 ml", "750 ml"]


def test_lot_search_payload_keeps_catalog_desc_for_component_parsing():
    client = BonhamsClient()

    payload = client.get_lot_search_payload("32214")
    excluded_fields = payload["searches"][0].get("exclude_fields", "")

    assert "catalogDesc" not in excluded_fields
    assert "footnotes" in excluded_fields


def _lot_response(**document):
    base = {
        "id": "24604-1",
        "auctionId": "24604",
        "lotId": "1",
        "slug": "krug-private-cuvee-1953-1",
        "title": "Krug, Private Cuvée 1953 (1)",
        "catalogDesc": "<div class=\"LotDesc\"><B>Krug, Private Cuvée 1953 </B><I></I><br />(u. 1.5cms)<br />1 bottle</div>",
        "department": {"name": "Wine"},
        "currency": {"iso_code": "GBP"},
        "price": {"hammerPrice": 900.0, "estimateLow": 600.0, "estimateHigh": 800.0},
        "status": "SOLD",
        "hammerTime": {"datetime": "2018-07-12T10:00:00+01:00"},
        "region": {"code": "UNITED_KINGDOM", "name": "United Kingdom"},
        "country": {"code": "GB", "name": "United Kingdom"},
    }
    base.update(document)
    return {"results": [{"hits": [{"document": base}]}]}


def test_sale_location_is_not_used_as_wine_region_or_country():
    [(lot_item, _)] = BonhamsClient().parse_lot_api_response(_lot_response())
    # the sale is in the United Kingdom; the wine is a Champagne
    assert (lot_item["region"], lot_item["country"]) == ("Champagne", "France")


def test_lot_url_is_built_from_auction_lot_and_slug():
    [(lot_item, _)] = BonhamsClient().parse_lot_api_response(_lot_response())
    assert lot_item["url"] == "https://www.bonhams.com/auction/24604/lot/1/krug-private-cuvee-1953-1/"


def test_volume_comes_from_catalogue_quantity_line_when_title_only_has_a_count():
    [(lot_item, details)] = BonhamsClient().parse_lot_api_response(_lot_response())
    assert (lot_item["volume"], lot_item["unit"]) == (750, 1)
    assert details[0]["unit_format"] == "bottle"


def test_catalogue_total_beats_a_truncated_title():
    response = _lot_response(
        title="Château Pavie-Decesse 1997, St Emilion Grand Cru Classé (1 magnum & 3",
        catalogDesc="<div class=\"LotDesc\"><B>Château Pavie-Decesse 1997 </B>(1 magnum)<br />1 magnum & 21 bottles</div>",
    )
    [(lot_item, _)] = BonhamsClient().parse_lot_api_response(response)
    assert (lot_item["volume"], lot_item["unit"]) == (17250, 22)


def test_volume_falls_back_to_title_formats():
    response = _lot_response(
        title="Domaine de la Romanée-Conti, La Tâche, 2000 (3x 750ml)",
        catalogDesc="<div class=\"LotDesc\"><B>Domaine de la Romanée-Conti, La Tâche, 2000 (3x 750ml)</B><I><br />Region: Burgundy</I></div>",
    )
    [(lot_item, _)] = BonhamsClient().parse_lot_api_response(response)
    assert (lot_item["volume"], lot_item["unit"]) == (2250, 3)
    assert (lot_item["region"], lot_item["country"]) == ("Burgundy", "France")


def test_unknown_volume_is_stored_as_null_not_zero():
    response = _lot_response(title="Glenrothes 2016 9 Year Old Bourbon Barrel (1x Cask)", catalogDesc="<div>Notes: Cask #4072.</div>")
    [(lot_item, _)] = BonhamsClient().parse_lot_api_response(response)
    assert lot_item["volume"] is None and lot_item["unit"] is None


@pytest.mark.parametrize("line, expected", [
    ("1 dozen bottles owc", [(12, "bottles")]),
    ("1 dozen & 6 bottles oc", [(18, "bottles")]),
    ("4 bottles and 1 magnum", [(4, "bottles"), (1, "magnum")]),
    ("The above 24 bottles", [(24, "bottles")]),
    ("2 dozen half-bottles", [(24, "half-bottles")]),
    ("6 magnums owc (damp-affected)", [(6, "magnums")]),
    ("Region: Burgundy", []),
])
def test_parse_quantity_line(line, expected):
    from wine_spider.helpers.bonhams.quantity_line import parse_quantity_line
    assert parse_quantity_line(f"<div class=\"LotDesc\"><B>X</B><br />{line}</div>") == expected


@pytest.mark.parametrize(
    "title, catalog_desc, expected",
    [
        (
            "Sine Qua Non White 2004 (2) Sine Qua Non Sweet Wine 2003 (3)",
            '<div class="LotDesc"><B>2004 Sine Qua Non White, The Rejuvenators,  (2 Bottles);'
            '2003 Sine Qua Non Sweet Wine, The Noble Man,  (3 Half-Bottles)</b><i></i></div>',
            [(2, "bottles"), (3, "half-bottles")],
        ),
        (
            "Chateau Clinet 1989 - 2 bottles",
            "<DIV class=LotName>Chateau Clinet 1989 - 2 bottles</DIV>\n<DIV class=LotDesc>Pomerol</DIV>",
            [(2, "bottles")],
        ),
        (
            "Charmes Chambertin Cuvee Vieilles Vignes 1990 - 2",
            "<DIV class=LotName>Charmes Chambertin Cuvee Vieilles Vignes 1990 - 2 bottles</DIV>\n<DIV class=LotDesc></DIV>",
            [(2, "bottles")],
        ),
        ("Chateau Latour 1970, Pauillac (1)", "<B>Chateau Latour 1970 </B>(1)<I>Pauillac</I>", []),
    ],
)
def test_parse_lot_quantities_older_catalogue_conventions(title, catalog_desc, expected):
    from wine_spider.helpers.bonhams.quantity_line import parse_lot_quantities

    assert parse_lot_quantities(title, catalog_desc) == expected


def test_json_looking_catalogue_text_is_parsed_as_html():
    # parsel takes a bare "<b>1994</b>" vintage heading as JSON and refuses css(); the whole page was lost.
    components = BonhamsLotParser().parse_components(
        "Mixed Chateau Palmer (2 bottles)",
        "<B>Mixed Chateau Palmer</B><I></I><br /><b>1994</b> 1 bottle<br /><b>1992</b> 1 bottle<br /><br />2 bottles",
    )
    assert components


def test_wine_list_in_one_bold_line_gives_one_detail_per_wine():
    components = BonhamsLotParser().parse_components(
        "Nuits St. Georges 2002 (4) Nuits St. Georges 2000 (2)",
        '<div class="LotDesc"><B>2002 Nuits St. Georges, Les St. Georges, H. Gouges (4 Bottles);'
        "2000 Nuits St. Georges, Les St. Georges, H. Gouges (2 Bottles)</b><i></i></div>",
    )
    assert [c.vintage for c in components] == ["2002", "2000"]


def test_catalogue_printed_twice_is_counted_once():
    block = (
        '<div class="LotDesc"><B>Chateau Calon-Segur 2008 </B><I><br />St Estephe</I>'
        "<br />1 dozen bottles owc</div>"
    )
    response = _lot_response(title="Chateau Calon-Segur 2008 (12)", catalogDesc=block + "\n" + block)
    lot, details = BonhamsClient().parse_lot_api_response(response)[0]
    assert len(details) == 1
    assert (lot["volume"], lot["unit"]) == (9000, 12)


def test_aside_in_quantity_line_does_not_end_it():
    from wine_spider.helpers.bonhams.quantity_line import parse_quantity_line

    assert parse_quantity_line("1 jeroboam (5 litres) & 15 bottles 1owc/1iwc") == [
        (1, "jeroboam"),
        (15, "bottles"),
    ]


def test_stated_bottle_size_beats_750ml_default():
    response = _lot_response(
        title="The Macallan-Blue Label- 30 year old",
        catalogDesc='<div class="LotDesc"><B> The Macallan 30 year old</B><I></I>Level: into neck. 700ml. '
        "Single Malt, 43% volume<br />1 bottle</div>",
    )
    lot, _ = BonhamsClient().parse_lot_api_response(response)[0]
    assert (lot["volume"], lot["unit"]) == (700, 1)


@pytest.mark.parametrize(
    "catalog_desc, expected_ml",
    [
        ("<B>Chateau Siran 1988 </B>(1 jeroboam)<I><br />Margaux</I><br />1 jeroboam (5 litres)", 5000),
        ("<B>Chateau Mouton Rothschild 1998</B><I><br />Pauillac 1er Grand Cru Classe</I><br />1 jeroboam iwc", 4500),
        ("<B>Chateau Angelus 2000</B><I><br />St Emilion 1er Grand Cru Classe</I><br />1 jeroboam", 4500),
        ("<B>Dom Perignon 1996</B><I><br />Champagne</I><br />1 jeroboam", 3000),
        ("<B>Corton-Charlemagne 2005</B><I><br />Burgundy</I><br />1 jeroboam", 3000),
        ("<B>Ridge Monte Bello 1995</B><I><br />Santa Cruz Mountains</I><br />1 jeroboam", 3000),
        ("<B>Pauillac X</B> & <B>Meursault Y</B><br />2 jeroboams", 3000),
    ],
)
def test_jeroboam_size_from_stated_size_then_region(catalog_desc, expected_ml):
    from wine_spider.helpers.bonhams.quantity_line import jeroboam_size_ml

    assert jeroboam_size_ml(catalog_desc) == expected_ml


def test_bordeaux_jeroboam_lot_volume():
    response = _lot_response(
        title="Chateau Mouton Rothschild 1998 (1 jeroboam)",
        catalogDesc='<div class="LotDesc"><B>Chateau Mouton Rothschild 1998</B><I><br />'
        "Pauillac 1er Grand Cru Classe</I><br />1 jeroboam iwc</div>",
    )
    lot, _ = BonhamsClient().parse_lot_api_response(response)[0]
    assert (lot["volume"], lot["unit"]) == (4500, 1)


def test_count_between_bold_and_italic_still_splits_wines():
    components = BonhamsLotParser().parse_components(
        "Bruichladdich Single Islay Malt (1)Glen Ord Single Malt 12 YO (1)",
        '<div class="LotDesc"><B>Bruichladdich Single Islay Malt</B>(1)<I><br />70 proof</I><br />(low mid shoulder)'
        "<br /><B>Glen Ord Single Malt 12 YO</B>(1)<I><br />John Dewar &amp; Sons Ltd 70cl  40</I><br /></div>",
    )
    assert [c.producer for c in components] == ["Bruichladdich Single Islay Malt", "Glen Ord Single Malt 12 YO"]


@pytest.mark.parametrize(
    "department, kept",
    [({"name": "Wine"}, True), ({"name": "Whisky"}, True), ({"name": "Wine & Spirits"}, True),
     (None, True), ({"name": "Furniture (English & European)"}, False), ({"name": "Asian Art"}, False)],
)
def test_only_drink_departments_are_kept(department, kept):
    lots = BonhamsClient().parse_lot_api_response(_lot_response(department=department))
    assert bool(lots) is kept


def test_bottle_size_line_is_not_a_quantity():
    from wine_spider.helpers.bonhams.quantity_line import parse_quantity_line

    assert parse_quantity_line('<div class="LotDesc"><B>Ord</B><I></I><br />70 cl. 40% volume</div>') == []


def test_miniature_does_not_hide_the_bottle_size():
    from wine_spider.helpers.bonhams.quantity_line import stated_bottle_size_ml

    assert stated_bottle_size_ml(
        "Accompanied by a 50ml miniture and crystal tumbler. Level: into neck. 700ml. Single Malt<br />1 bottle"
    ) == 700


def test_italic_appellation_line_gives_region_and_country():
    response = _lot_response(
        title="Chateau Pichon Baron 1989 (10 bottles)",
        catalogDesc='<div class="LotDesc"><B>Chateau Pichon Baron 1989</B><I></I><br /><i>Pauillac, 2eme Cru Classe<br />u: into neck</i><br />10 bottles</div>',
    )
    [(lot_item, _)] = BonhamsClient().parse_lot_api_response(response)
    assert (lot_item["region"], lot_item["country"]) == ("Bordeaux", "France")


def test_region_line_naming_a_country_sets_the_country():
    response = _lot_response(
        title="Karuizawa 1984 (1)",
        catalogDesc='<div class="LotDesc"><B>Karuizawa 1984</B><I><br />Region: Japan</I></div>',
    )
    [(lot_item, _)] = BonhamsClient().parse_lot_api_response(response)
    assert (lot_item["region"], lot_item["country"]) == ("Japan", "Japan")


def test_title_without_catalogue_place_uses_title_names():
    response = _lot_response(
        title="Springbank-32 year old",
        catalogDesc='<div class="LotDesc"><B> Springbank-32 year old</B><I><br />Distilled and bottled by J &amp; A Mitchell</I><br />1 bottle</div>',
    )
    [(lot_item, _)] = BonhamsClient().parse_lot_api_response(response)
    assert (lot_item["region"], lot_item["country"]) == ("Campbeltown", "Scotland")


def test_unknown_wine_keeps_region_and_country_empty():
    response = _lot_response(
        title="Paleo Rosso 1998 (12)",
        catalogDesc='<div class="LotDesc"><B>Paleo Rosso 1998</B><I></I><br />12 bottles</div>',
    )
    [(lot_item, _)] = BonhamsClient().parse_lot_api_response(response)
    assert (lot_item["region"], lot_item["country"]) == (None, None)
