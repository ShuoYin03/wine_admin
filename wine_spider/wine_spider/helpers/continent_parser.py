import re
import unicodedata

from wine_spider.exceptions import (
    CityNotFoundException,
)

def find_continent(country):
    country_to_continent = {
        "China": "Asia",
        "Cannes": "Asia",
        "Singapore": "Asia",
        "Hong Kong": "Asia",
        "Napa": "US",
        "Oregon": "US",
        "Boston": "US",
        "Delaware": "US",
        "New York": "US",
        "America": "US",
        "Marlborough": "US",
        "Los Angeles": "US",
        "Beverly Hills": "US",
        "New Castle, DE": "US",
        "Zurich": "Europe",
        "Beaune": "Europe",
        "London": "Europe",
        "Geneva": "Europe",
        "Paris": "Europe",
        "Bordeaux": "Europe",
        "Abergavenny": "Europe",
        "Dijon": "Europe",
        "Amsterdam": "Europe",
        "Shanghai": "Asia",
        "Shanghai Auction": "Asia",
        "London": "Europe",
        "Europe": "Europe",
        "Asia": "Asia",
        "United States": "US",
        "United Kingdom": "Europe",
    }

    continent = country_to_continent.get(country)

    for key, value in country_to_continent.items():
        if key in country:
            continent = value
            break

    if continent:
        return continent
    else:
        raise CityNotFoundException(country)

_REGION_COUNTRIES = {
    "France": [
        "Burgundy", "Champagne", "Bordeaux", "Rhone", "Rhone Valley", "Vallee du Rhone", "Loire",
        "Loire Valley", "Other France", "Languedoc", "Languedoc Roussillon", "Jura", "Alsace",
        "Provence", "French Alps", "Savoie", "Savoy", "Vin de Savoie", "Beaujolais", "Cognac",
        "Armagnac", "Bas-Armagnac", "Calvados", "Corsica", "Bandol", "Madiran", "Jurancon",
        "Gascony", "Herault", "Pays d'Herault", "Vaucluse", "South-West", "Saint-Emilion",
        "Cotes du Roussillon Villages", "Hautes-Pyrenees", "Martinique", "Vin de France", "Voiron",
    ],
    "Italy": [
        "Tuscany", "Toscany", "Piedmont", "Piedmonte", "Piemont", "Piemond", "Veneto", "Sicily",
        "Sardinia", "Cannonau di Sardegna", "Marche", "Umbria", "Campania",
    ],
    "Spain": [
        "Ribera del Duero", "Rioja", "Catalonia", "Castilla y Leon", "Priorat", "Toro", "Bierzo",
        "Sierra de Gredos", "Tarragona", "Tarragone", "Andalucia", "Jumilla", "Montilla Moriles",
    ],
    "Portugal": ["Douro", "Port", "Porto", "Madeira", "Tras-os-Montes"],
    "Germany": ["Mosel", "Mosel-Saar-Ruwer", "Rheinhessen", "Rheingau", "Pfalz", "Nahe", "Ahr", "Baden"],
    "Austria": ["Burgenland"],
    "Hungary": ["Tokaj", "Tokaji"],
    "Switzerland": ["Valais", "Neuchatel", "Grisons", "Grissons", "Ticino", "Malanser"],
    "United States": [
        "California", "Napa", "Napa Valley", "Sonoma", "Central Coast", "Santa Cruz Mountains",
        "Washington State", "Columbia Valley", "Kentucky", "Philadelphia", "Baltimore",
    ],
    "Australia": [
        "South Australia", "Barossa Valley", "Coonawarra", "Eden Valley", "Clare Valley",
        "Gippsland", "Margaret River",
    ],
    "New Zealand": ["Martinborough"],
    "South Africa": ["Constantia", "Stellenbosch", "Swartland"],
    "Argentina": ["Mendoza", "Agrelo", "Patagonia"],
    "Chile": ["Maipo Valley", "Puente Alto", "Casablanca Valley"],
    "Lebanon": ["Bekaa Valley", "Bekka Valley"],
    "Canada": ["Niagara"],
    "Japan": ["Honshu"],
    "China": ["Kweichow"],
    "Scotland": ["Speyside", "Islay", "Campbeltown", "Orkney", "Isle of Skye", "Isle of Jura", "Lowland"],
    "United Kingdom": ["Highland", "Highlands"],
    "Russia": ["Saint Pettersburg"],
}


def _region_key(text):
    """Accent-, case- and punctuation-insensitive key, e.g. "Vallée Du Rhône" -> "vallee du rhone"."""
    ascii_text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z]+", " ", ascii_text.lower()).split())


_REGION_TO_COUNTRY = {
    _region_key(region): country for country, regions in _REGION_COUNTRIES.items() for region in regions
}


def region_to_country(region):
    return _REGION_TO_COUNTRY.get(_region_key(region))


_COUNTRY_ALIASES = {"usa": "United States", "us": "United States", "england": "United Kingdom", "uk": "United Kingdom"}
_COUNTRY_NAMES = {_region_key(country): country for country in _REGION_COUNTRIES} | _COUNTRY_ALIASES


def country_name(text):
    """The country this text names ("France", "USA"), or None when it is not a country."""
    return _COUNTRY_NAMES.get(_region_key(text))

def producer_to_country(producer):
    producer_to_country = {
        "Chateau Lafite Rothschild": "France",
        "Chateau Latour": "France",
        "Chateau Margaux": "France",
        "Chateau Mouton Rothschild": "France",
        "Chateau Haut-Brion": "France",
        "Domaine de la Romanee-Conti": "France",
        "Screaming Eagle": "United States",
        "Harlan Estate": "United States",
        "Penfolds Grange": "Australia",
        "Yquem": "France",
        "Massandra": "Ukraine",
    }

    country = producer_to_country.get(producer)

    if country:
        return country
    else:
        return None