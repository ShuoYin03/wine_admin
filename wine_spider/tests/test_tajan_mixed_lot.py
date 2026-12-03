import pytest

from wine_spider.helpers.tajan.mixed_lot import (
    component_producer,
    component_vintage,
    is_mixed_lot,
    split_components,
)


def test_split_components_drops_header_and_splits_each_wine():
    name = (
        "Ensemble de 8 bouteilles 6 bouteilles Château LES GRAVIERES, Grand cru Saint-Emilion 2009 "
        "2 bouteilles VOLNAY, 1° cru Les Angles, Lucien Boillot 2006"
    )
    assert split_components(name) == [
        "Château LES GRAVIERES, Grand cru Saint-Emilion 2009",
        "VOLNAY, 1° cru Les Angles, Lucien Boillot 2006",
    ]


def test_split_components_header_with_two_formats_and_half_bottles():
    name = (
        "Ensemble de 2 bouteiles et 1 magnum 1 magnum Château PICHON-LONGUEVILLE, 2° cru Pauillac 1990 "
        "1 demi-bouteille Château COUTET, Barsac 1997 et 1 bouteille Château TALBOT, Saint-Julien 1971"
    )
    assert split_components(name) == [
        "Château PICHON-LONGUEVILLE, 2° cru Pauillac 1990",
        "Château COUTET, Barsac 1997",
        "Château TALBOT, Saint-Julien 1971",
    ]


def test_header_only_lot_has_no_components():
    assert split_components("Ensemble de 10 bouteilles") == []
    assert is_mixed_lot("Ensemble de 10 bouteilles")


def test_single_wine_lot_is_not_mixed():
    assert split_components("8 bouteilles VOLNAY, 1° cru Les Angles, Lucien Boillot 2006") == []


@pytest.mark.parametrize(
    "component, producer",
    [
        ("Château CLERC-MILON, 5° cru Pauillac 2000 ES", "Château Clerc-Milon"),
        ("Château ARNAULD Haut-Médoc 2005", "Château Arnauld"),
        ("CH. LEOVILLE BARTON, 2° cru Saint-Julien 1998", "Ch. Leoville Barton"),
        ("VOLNAY, 1° cru Les Angles, Lucien Boillot 2006", "Lucien Boillot"),
        ("CHAMPAGNE, Paris, Duval-Leroy 2001", "Duval-Leroy"),
        ("NUITS-SAINT-GEORGES E. Delaunay 1989", "E. Delaunay"),
        ("CÔTE-RÔTIE, Château d’Ampuis, E. Guigal 2012", "E. Guigal"),
        ("MOREY-SAINT-DENIS, Louis Fournier 1 de 1988 et 2 de 1989 ELS", "Louis Fournier"),
        ("BAS-ARMAGNAC, Hors d’Âge Château de Laubade", "Château De Laubade"),
        ("WHISKY, 10 ans, Aberlour, Glenlivet TLB", "Glenlivet"),
        ("BRANDY, Présentation, Lepanto Carafe et coffret", "Lepanto"),
        ("ARMAGNAC, Clos des Ducs", "Clos Des Ducs"),
        ("CÔTE-RÔTIE, Chapoutier 200?", "Chapoutier"),
        ("(37,5 cL) Château D'ARCHE, Sauternes 2002 Millésime Manuscrit", "Château D'Arche"),
    ],
)
def test_component_producer(component, producer):
    assert component_producer(component) == producer


@pytest.mark.parametrize(
    "component",
    [
        "CHARMES-CHAMBERTIN, 1990",
        "LA TÂCHE",
        "LA ROSERAIE DE GRUAUD-LAROSE, Saint-Julien 1994",
        "UN AMOUR DE MONDOT, St-Emilion 2006",
        "CHABLIS, 1° cru Testu 1995",
    ],
)
def test_component_without_named_producer(component):
    assert component_producer(component) is None


def test_component_vintage():
    assert component_vintage("Château COUTET, Barsac 1997") == "1997"
    assert component_vintage("LA TÂCHE") is None


def test_spider_yields_one_detail_per_wine():
    from wine_spider.spiders.tajan import TajanSpider

    spider = TajanSpider.__new__(TajanSpider)
    lot = {
        "external_id": "tajan_x_1",
        "lot_name": "Ensemble de 3 bouteilles 2 bouteilles Château TALBOT, Saint-Julien 1971 "
        "1 bouteille POMMARD, Lahaye Père et Fils 1983",
    }
    items = list(spider.yield_lot_with_detail_items(lot, [], []))[1:]
    assert [(i["lot_producer"], i["vintage"]) for i in items] == [
        ("Château Talbot", "1971"),
        ("Lahaye Père Et Fils", "1983"),
    ]
    assert all(i["lot_id"] == "tajan_x_1" for i in items)


def test_truncated_or_mixed_listing_titles_go_to_detail_page(monkeypatch):
    from wine_spider.spiders import tajan

    monkeypatch.setattr(tajan, "match_lot_info", lambda *a, **k: ("Château Talbot", "Bordeaux", "Saint-Julien", "France"))
    spider = tajan.TajanSpider.__new__(tajan.TajanSpider)
    spider.lwin_df = None
    assert spider.parse_lot_from_listing_when_confident({"lot_name": "12 bouteilles Château TALBOT, Saint-Julien 1971"})
    assert spider.parse_lot_from_listing_when_confident({"lot_name": "12 bouteilles Château TALBOT, Saint-Ju..."}) is None
    assert spider.parse_lot_from_listing_when_confident(
        {"lot_name": "Ensemble de 2 bouteilles 1 bouteille Château TALBOT, Saint-Julien 1971"}
    ) is None


def test_sold_lot_gets_sale_date_unsold_does_not():
    from scrapy.http import HtmlResponse
    from wine_spider.spiders.tajan import TajanSpider

    spider = TajanSpider.__new__(TajanSpider)
    spider.discovered_auctions()["tajan_a"] = ({"start_date": "2024-05-14"}, "u")
    spider.apply_volume_from_lot_name = lambda *a: None

    def lot(price):
        realized = f'<div class="realized mb-2"><span>€{price}</span></div>' if price else ""
        html = (f'<div><h2 class="lot-title-block"><a href="/lot/1">1 : 6 bouteilles Château TALBOT 1990</a></h2>'
                f'<p class="lot-estimate">Estimation : €100 - 200</p>{realized}</div>')
        response = HtmlResponse(url="https://www.tajan.com/x", body=html.encode(), encoding="utf-8")
        return spider.build_lot_item_from_listing(response.css("div")[0], "tajan_a", response)

    assert lot("150")["sold_date"] == "2024-05-14"
    assert lot(None)["sold_date"] is None
