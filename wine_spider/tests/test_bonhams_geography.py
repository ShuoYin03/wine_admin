import pytest

from wine_spider.helpers.bonhams.geography import lot_geography, place_in_text


@pytest.mark.parametrize(
    "text, place",
    [
        ("Pauillac, 2eme Cru Classe", ("Bordeaux", "France")),
        ("Griotte-Chambertin 1995 (6)", ("Burgundy", "France")),
        ("Corton-Charlemagne 2013, Domaine des Héritiers Louis Jadot (6)", ("Burgundy", "France")),
        ("Henschke Shiraz 1994, Hill of Grace (1)", ("South Australia", "Australia")),
        ("Felton Road Calvert Pinot Noir 2007 (12)", ("New Zealand", "New Zealand")),
        ("Hanyu x Chichibu-Double Distilleries", ("Japan", "Japan")),
        ("FONSECA VINTAGE PORT 1970", ("Douro", "Portugal")),
        ("Hennessy Grande Champagne Cognac", ("Cognac", "France")),
        ("Talisker 20 Years Old", ("Islands", "Scotland")),
        ("Napa Valley Reserve Cabernet Sauvignon", ("Napa Valley", "United States")),
    ],
)
def test_place_in_text(text, place):
    assert place_in_text(text) == place


@pytest.mark.parametrize("text", ["Paleo Rosso 1998 (12)", "Graham 1977", "Bénédictine D.O.M Liqueur", None])
def test_no_place(text):
    assert place_in_text(text) is None


def test_stated_region_wins_over_names():
    assert lot_geography("Côte de Nuits", ["Pauillac"]) == ("Côte de Nuits", "France")
    assert lot_geography("Speyside", []) == ("Speyside", "Scotland")


@pytest.mark.parametrize(
    "text, place",
    [
        ("Arran Marsala Cask-2005 (1)", ("Islands", "Scotland")),
        ("Kavalan Solist Cask Strength Amontillado Cask", ("Taiwan", "Taiwan")),
        ("Charles Krug Cabernet Sauvignon 1966 (6)", None),
        ("Krug 1990 (6)", ("Champagne", "France")),
    ],
)
def test_cask_names_and_charles_krug(text, place):
    assert place_in_text(text) == place


def test_bottler_line_is_not_the_origin():
    details = "Bottled 2014, by The House of MacDuff, Linkwood, Scotland."
    assert lot_geography(None, [details, "Caol Ila 1984-Cask #CM197"]) == ("Islay", "Scotland")
