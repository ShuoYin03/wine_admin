import pytest

from wine_spider.helpers.wineauctioneer.size_parser import parse_size


@pytest.mark.parametrize(
    "size, expected",
    [
        ("75cl", (1, 750, "750ml")),
        ("12 x 75cl", (12, 750, "750ml")),
        ("2 x 1.5 Litres", (2, 1500, "1500ml")),
        ("6 x 37.5cl", (6, 375, "375ml")),
        ("1 x 150cl", (1, 1500, "1500ml")),
        ("72cl", (1, 720, "720ml")),
        ("6 x Full Size", (6, 750, "750ml")),
        ("Magnum", (1, 1500, "1500ml")),
        ("3 X 70cl", (3, 700, "700ml")),
    ],
)
def test_parse_size(size, expected):
    assert parse_size(size) == expected


def test_parse_size_empty_and_unknown():
    assert parse_size("N/A") is None
    assert parse_size(None) is None
    assert parse_size("4 x odd size") == (4, None, "odd size")


from wine_spider.spiders.wineauctioneer import producer_from_title, vintage_from_title


@pytest.mark.parametrize(
    "title, producer, vintage",
    [
        ("Louis Latour 1991 Montrachet Grand-Cru", "Louis Latour", "1991"),
        ("Mascarello Monprivato 1991 Barolo Riserva", "Mascarello Monprivato", "1991"),
        ("Château Haut-Brion 2009 x 2", "Château Haut-Brion", "2009"),
        ("Ferraton Pere\xa0&\xa0Fils\xa0\xa0\"La Cuvee Des Miaux\"\xa01988 Hermitage", 'Ferraton Pere & Fils "La Cuvee Des Miaux"', "1988"),
        ("Calem Reserva Tawny Port", None, None),
    ],
)
def test_producer_and_vintage_from_title(title, producer, vintage):
    assert producer_from_title(title) == producer
    assert vintage_from_title(title) == vintage


def test_solera_year_is_not_a_vintage():
    title = 'J. Candido Da Silva "Solera\xa01916" Boal Madeira'
    assert vintage_from_title(title.replace("\xa0", " ")) is None
    assert producer_from_title(title.replace("\xa0", " ")) is None


def test_solera_with_non_breaking_space():
    assert vintage_from_title('Borges\xa0"Solera\xa01915"\xa0Verdelho Madeira') is None
