"""Wine region and country for a Bonhams lot, read from names the catalogue already prints.

Bonhams catalogues name the appellation in the lot title or in the italic line under it
("Chateau Pichon Baron 1989" / "Pauillac, 2eme Cru Classe", "Griotte-Chambertin 1995"), and
whisky lots name the distillery ("Springbank-32 year old"). Only a few catalogues print a
"Region:" line, so the names below are looked up when that line is missing.
"""
from __future__ import annotations

import re
import unicodedata

from wine_spider.helpers.continent_parser import country_name, region_to_country

# region -> (country, names that place a wine there). Names are matched as whole words,
# accent- and case-insensitive, with hyphens treated as spaces.
_PLACES: dict[str, tuple[str, list[str]]] = {
    "Bordeaux": ("France", [
        "Bordeaux", "Pauillac", "Margaux", "St Julien", "Saint Julien", "St Estephe", "Saint Estephe",
        "St Emilion", "Saint Emilion", "Pomerol", "Lalande de Pomerol", "Pessac Leognan", "Graves",
        "Sauternes", "Barsac", "Haut Medoc", "Medoc", "Listrac", "Moulis", "Fronsac", "Canon Fronsac",
        "Entre Deux Mers", "Cotes de Bourg", "Blaye", "Castillon",
        "Petrus", "Lafite", "Mouton Rothschild", "Haut Brion", "Yquem", "Cheval Blanc", "Ausone",
        "Le Pin", "Lafleur", "Palmer", "Leoville", "Pichon", "Cos d Estournel", "Lynch Bages",
        "Ducru Beaucaillou", "Gruaud Larose", "Calon Segur", "Montrose", "La Mission Haut Brion",
        "Figeac", "Trotanoy", "Vieux Chateau Certan", "L Evangile", "La Conseillante",
        "Talbot", "Beychevelle", "Giscours", "Rauzan", "Brane Cantenac", "Pontet Canet",
        "Grand Puy Lacoste", "Clinet", "Haut Bailly", "Langoa Barton", "Coutet", "Croizet Bages",
        "Grand Corbin", "Smith Haut Lafitte", "Malescot", "Kirwan", "Lagrange", "Batailley", "Duhart Milon",
        "Clerc Milon", "Haut Bages", "Gazin", "Latour a Pomerol", "Canon", "Magdelaine", "Troplong Mondot", "Angelus", "Pavie", "Climens", "Suduiraut", "Rieussec",
    ]),
    "Burgundy": ("France", [
        "Burgundy", "Bourgogne", "Cote de Nuits", "Cote de Beaune", "Chablis", "Macon", "Pouilly Fuisse",
        "Gevrey Chambertin", "Chambertin", "Clos de Beze", "Charmes Chambertin", "Mazis Chambertin",
        "Griotte Chambertin", "Latricieres Chambertin", "Chapelle Chambertin", "Ruchottes Chambertin",
        "Mazoyeres Chambertin", "Morey St Denis", "Morey Saint Denis", "Clos St Denis", "Clos Saint Denis",
        "Clos de la Roche", "Clos des Lambrays", "Clos de Tart", "Chambolle Musigny", "Musigny",
        "Bonnes Mares", "Vougeot", "Clos de Vougeot", "Vosne Romanee", "Romanee Conti", "La Tache",
        "Richebourg", "Romanee St Vivant", "Romanee Saint Vivant", "La Romanee", "La Grande Rue",
        "Echezeaux", "Grands Echezeaux", "Nuits St Georges", "Nuits Saint Georges", "Fixin",
        "Marsannay", "Aloxe Corton", "Corton", "Corton Charlemagne", "Charlemagne", "Savigny les Beaune",
        "Beaune", "Pommard", "Volnay", "Meursault", "Puligny Montrachet", "Chassagne Montrachet",
        "Montrachet", "Batard Montrachet", "Chevalier Montrachet", "Bienvenues Batard Montrachet",
        "Criots Batard Montrachet", "St Aubin", "Saint Aubin", "Santenay", "Auxey Duresses",
        "Monthelie", "Pernand Vergelesses", "Ladoix", "Chorey les Beaune", "Mercurey", "Givry",
        "Rully", "Montagny", "Marsannay", "Irancy", "Saint Romain", "St Romain",
        "Domaine de la Romanee Conti", "Leroy", "d Auvenay", "Coche Dury", "Roulot", "Leflaive",
        "Rousseau", "Dujac", "Ponsot", "Mugnier", "Roumier", "Comte de Vogue", "Comtes Lafon",
        "Jadot", "Drouhin", "Faiveley", "Bouchard Pere", "Louis Latour", "Meo Camuzet",
    ]),
    "Champagne": ("France", [
        "Champagne", "Dom Perignon", "Krug", "Cristal", "Louis Roederer", "Bollinger", "Salon",
        "Taittinger", "Pol Roger", "Veuve Clicquot", "La Grande Dame", "Moet", "Ruinart",
        "Billecart Salmon", "Jacques Selosse", "Perrier Jouet", "Belle Epoque", "Laurent Perrier",
        "Philipponnat", "Clos des Goisses", "Charles Heidsieck", "Piper Heidsieck", "Deutz",
        "Gosset", "Jacquesson", "Egly Ouriet", "Cedric Bouchard", "Ulysse Collin",
    ]),
    "Rhône": ("France", [
        "Rhone", "Northern Rhone", "Southern Rhone", "Cote Rotie", "Hermitage", "Crozes Hermitage",
        "Cornas", "St Joseph", "Saint Joseph", "Condrieu", "Chateau Grillet", "Chateauneuf du Pape",
        "Gigondas", "Vacqueyras", "Cotes du Rhone", "Tavel", "Lirac", "Rayas", "Beaucastel",
        "Guigal", "La Mouline", "La Landonne", "La Turque", "Jaboulet", "La Chapelle", "Chave",
        "Clape", "Vieux Donjon", "Henri Bonneau", "Vieux Telegraphe", "Pegau",
    ]),
    "Loire": ("France", [
        "Loire", "Sancerre", "Pouilly Fume", "Vouvray", "Savennieres", "Saumur", "Saumur Champigny",
        "Chinon", "Bourgueil", "Muscadet", "Coteaux du Layon", "Quarts de Chaume", "Bonnezeaux",
        "Clos Rougeard", "Didier Dagueneau", "Huet",
    ]),
    "Alsace": ("France", ["Alsace", "Trimbach", "Zind Humbrecht", "Hugel", "Weinbach"]),
    "Jura": ("France", ["Jura", "Vin Jaune", "Chateau Chalon", "Arbois"]),
    "Beaujolais": ("France", ["Beaujolais", "Moulin a Vent", "Morgon", "Fleurie", "Brouilly"]),
    "Provence": ("France", ["Provence", "Bandol", "Domaine Tempier"]),
    "Languedoc": ("France", ["Languedoc", "Roussillon", "Mas de Daumas Gassac", "Banyuls", "Maury"]),
    "Cognac": ("France", ["Cognac", "Hennessy", "Remy Martin", "Martell", "Courvoisier", "Hine",
                          "Delamain", "Frapin", "Grande Champagne", "Fine Champagne", "Petite Champagne"]),
    "Armagnac": ("France", ["Armagnac", "Bas Armagnac"]),
    "Calvados": ("France", ["Calvados"]),
    "Piedmont": ("Italy", [
        "Piedmont", "Piemonte", "Barolo", "Barbaresco", "Barbera d Alba", "Barbera d Asti",
        "Nebbiolo d Alba", "Langhe", "Roero", "Gattinara", "Ghemme", "Dolcetto",
        "Gaja", "Giacomo Conterno", "Monfortino", "Bruno Giacosa", "Bartolo Mascarello",
        "Giuseppe Mascarello", "Vietti", "Sori Tildin", "Sori San Lorenzo", "Costa Russi",
    ]),
    "Tuscany": ("Italy", [
        "Tuscany", "Toscana", "Brunello di Montalcino", "Montalcino", "Rosso di Montalcino",
        "Chianti", "Vino Nobile di Montepulciano", "Bolgheri", "Sassicaia", "Ornellaia", "Masseto",
        "Tignanello", "Solaia", "Flaccianello", "Le Pergole Torte", "Biondi Santi", "Soldera",
        "Case Basse", "Poggio di Sotto", "Guado al Tasso", "Redigaffi", "Messorio", "Montevertine",
    ]),
    "Veneto": ("Italy", ["Veneto", "Amarone", "Valpolicella", "Soave", "Quintarelli", "Dal Forno"]),
    "Sicily": ("Italy", ["Sicily", "Sicilia", "Marsala", "Etna"]),
    "Rioja": ("Spain", ["Rioja", "Lopez de Heredia", "La Rioja Alta", "Marques de Murrieta", "CVNE",
                        "Contino", "Muga", "Remirez de Ganuza", "Artadi"]),
    "Ribera del Duero": ("Spain", ["Ribera del Duero", "Vega Sicilia", "Pingus", "Pesquera",
                                   "Aalto", "Alion", "Valbuena"]),
    "Priorat": ("Spain", ["Priorat", "Priorato", "Clos Mogador", "Alvaro Palacios", "L Ermita"]),
    "Jerez": ("Spain", ["Sherry", "Jerez", "Amontillado", "Oloroso", "Fino", "Manzanilla", "Pedro Ximenez"]),
    "Douro": ("Portugal", ["Port", "Vintage Port", "Tawny", "Colheita", "Douro", "Taylor s", "Taylor",
                           "Fonseca", "Graham s", "Graham", "Dow s", "Warre s", "Quinta do Noval", "Noval",
                           "Cockburn s", "Croft", "Offley", "Sandeman", "Niepoort", "Ramos Pinto", "Quinta do Vesuvio"]),
    "Madeira": ("Portugal", ["Madeira", "Malmsey", "Bual", "Boal", "Sercial", "Verdelho", "Terrantez"]),
    "Mosel": ("Germany", ["Mosel", "Saar", "Ruwer", "Egon Muller", "Scharzhofberger", "J J Prum",
                          "Wehlener Sonnenuhr", "Bernkasteler", "Graacher", "Erdener", "Piesporter"]),
    "Rheingau": ("Germany", ["Rheingau", "Schloss Johannisberg", "Robert Weil", "Kiedricher"]),
    "Germany": ("Germany", ["Rheinhessen", "Pfalz", "Nahe", "Riesling Eiswein", "Trockenbeerenauslese",
                            "Beerenauslese", "Spatlese", "Auslese", "Keller", "Donnhoff"]),
    "Austria": ("Austria", ["Wachau", "Burgenland", "Kracher", "F X Pichler"]),
    "Tokaj": ("Hungary", ["Tokaji", "Tokaj", "Aszu", "Essencia", "Royal Tokaji", "Oremus"]),
    "Napa Valley": ("United States", [
        "Napa", "Napa Valley", "Oakville", "Rutherford", "Stags Leap", "Howell Mountain", "Howell Mnt", "Dunn Vineyards",
        "Spring Mountain", "Mount Veeder", "Diamond Mountain", "St Helena", "Calistoga",
        "Screaming Eagle", "Harlan", "Bond", "Colgin", "Araujo", "Dalla Valle", "Bryant Family",
        "Opus One", "Dominus", "Shafer", "Hillside Select", "Heitz", "Martha s Vineyard", "Caymus",
        "Robert Mondavi", "Mondavi", "Joseph Phelps", "Insignia", "Abreu", "Scarecrow", "Sloan",
        "Schrader", "Maybach", "Spottswoode", "Corison", "Grace Family", "Diamond Creek",
        "Chateau Montelena", "Beaulieu", "Georges de Latour", "Stag s Leap", "Pahlmeyer",
        "Kongsgaard", "Promontory", "Vine Hill Ranch", "Eisele", "Tychson Hill",
    ]),
    "Sonoma": ("United States", ["Sonoma", "Russian River", "Kistler", "Marcassin", "Peter Michael",
                                 "Williams Selyem", "Aubert", "Kosta Browne", "Ridge", "Monte Bello"]),
    "California": ("United States", ["California", "Central Coast", "Santa Barbara", "Paso Robles",
                                     "Santa Cruz Mountains", "Sine Qua Non", "Saxum", "Au Bon Climat",
                                     "Sea Smoke", "Calera", "Turley", "DuMOL"]),
    "Washington State": ("United States", ["Washington State", "Columbia Valley", "Walla Walla",
                                           "Quilceda Creek", "Leonetti", "Cayuse"]),
    "Oregon": ("United States", ["Oregon", "Willamette Valley", "Domaine Drouhin Oregon"]),
    "Kentucky": ("United States", ["Kentucky", "Bourbon", "Pappy Van Winkle", "Van Winkle", "Buffalo Trace",
                                   "Eagle Rare", "George T Stagg", "William Larue Weller", "Weller",
                                   "Sazerac", "Thomas H Handy", "Old Rip Van Winkle", "Michter s",
                                   "Blanton s", "Four Roses", "Wild Turkey", "Maker s Mark",
                                   "Woodford Reserve", "Heaven Hill", "Old Fitzgerald", "Stitzel Weller"]),
    "Tennessee": ("United States", ["Tennessee", "Jack Daniel s"]),
    "South Australia": ("Australia", ["Barossa", "Barossa Valley", "Eden Valley", "Coonawarra",
                                      "McLaren Vale", "Clare Valley", "Adelaide Hills", "Penfolds", "Penfold s", "Wynns", "Padthaway",
                                      "Henschke", "Hill of Grace", "Torbreck", "Chris Ringland",
                                      "Two Hands", "Wendouree", "Mount Edelstone"]),
    "Australia": ("Australia", ["Australia", "Hunter Valley", "Margaret River", "Yarra Valley",
                                "Rutherglen", "Leeuwin", "Cullen", "Moss Wood", "Bass Phillip"]),
    "New Zealand": ("New Zealand", ["New Zealand", "Marlborough", "Central Otago", "Martinborough",
                                    "Felton Road", "Cloudy Bay", "Ata Rangi"]),
    "South Africa": ("South Africa", ["South Africa", "Stellenbosch", "Constantia", "Swartland",
                                      "Kanonkop", "Klein Constantia", "Vin de Constance"]),
    "Mendoza": ("Argentina", ["Mendoza", "Argentina", "Catena", "Achaval Ferrer", "Cheval des Andes"]),
    "Chile": ("Chile", ["Chile", "Maipo", "Colchagua", "Almaviva", "Sena", "Vinedo Chadwick",
                        "Don Melchor", "Clos Apalta"]),
    "Lebanon": ("Lebanon", ["Lebanon", "Bekaa", "Chateau Musar", "Musar"]),
    "Speyside": ("Scotland", [
        "Speyside", "Macallan", "Glenfarclas", "Glenlivet", "Glenfiddich", "Balvenie", "Mortlach",
        "Glen Grant", "Aberlour", "Cragganmore", "Benriach", "Longmorn", "Strathisla", "Glenrothes",
        "Dailuaine", "Linkwood", "Glen Elgin", "Benromach", "Tamdhu", "Knockando", "Cardhu",
        "Glenallachie", "Tomintoul", "Craigellachie", "Aultmore", "Speyburn", "Inchgower",
        "Dufftown", "Kininvie", "Caperdonich", "Coleburn", "Convalmore", "Glenlossie", "Mannochmore",
        "Miltonduff", "Glen Keith", "Glen Moray", "Imperial", "Allt a Bhainne", "Braeval", "Benrinnes",
    ]),
    "Islay": ("Scotland", ["Islay", "Ardbeg", "Lagavulin", "Laphroaig", "Bowmore", "Bruichladdich",
                           "Port Ellen", "Caol Ila", "Bunnahabhain", "Kilchoman", "Octomore",
                           "Port Charlotte"]),
    "Campbeltown": ("Scotland", ["Campbeltown", "Springbank", "Hazelburn", "Longrow", "Glen Scotia",
                                 "Glengyle", "Kilkerran"]),
    "Highland": ("Scotland", ["Highland", "Highlands", "Dalmore", "Glenmorangie", "Clynelish", "Brora",
                              "Oban", "Old Pulteney", "Pulteney",
                              "Dalwhinnie", "Glendronach", "Aberfeldy", "Edradour", "Glenturret",
                              "Ben Nevis", "Royal Lochnagar", "Glen Garioch", "Glenury", "Glen Mhor",
                              "Glen Albyn", "Millburn", "Banff", "Glenugie", "Ardmore", "Tomatin",
                              "Balblair", "Teaninich", "Royal Brackla", "Blair Athol", "Deanston",
                              "Tullibardine", "Glencadam", "Lochside", "North Port", "Glenesk",
                              ]),
    "Islands": ("Scotland", ["Talisker", "Highland Park", "Scapa", "Arran", "Isle of Jura", "Tobermory",
                             "Ledaig", "Isle of Skye", "Orkney"]),
    "Lowland": ("Scotland", ["Lowland", "Lowlands", "Rosebank", "Auchentoshan", "Glenkinchie",
                             "St Magdalene", "Littlemill", "Ladyburn", "Bladnoch", "Inverleven"]),
    "Scotland": ("Scotland", ["Scotch", "Scotland", "Johnnie Walker", "Chivas", "Royal Salute",
                              "Dewar s", "Ballantine s", "Compass Box", "Single Malt Scotch",
                              "Blended Scotch", "Invergordon", "North British", "Cambus", "Carsebridge",
                              "Port Dundas", "Girvan", "Dumbarton", "Caledonian"]),
    "Ireland": ("Ireland", ["Ireland", "Irish Whiskey", "Midleton", "Redbreast", "Bushmills",
                            "Jameson", "Teeling", "Green Spot", "Yellow Spot"]),
    "Japan": ("Japan", ["Japan", "Japanese", "Karuizawa", "Hanyu", "Chichibu", "Yamazaki", "Hakushu",
                        "Hibiki", "Yoichi", "Miyagikyo", "Nikka", "Suntory", "Taketsuru", "Kawasaki",
                        "Shirakawa", "Mars Shinshu", "Akashi", "Eigashima", "Ichiro s Malt"]),
    "Taiwan": ("Taiwan", ["Kavalan", "Taiwan"]),
    "India": ("India", ["Amrut", "Paul John"]),
}

# A Château name alone does not say where it is, nor do these, so a match on them is ignored.
_AMBIGUOUS = {"Port", "Imperial", "Bond", "Graham", "Taylor", "Fino", "Jura", "Keller", "Hine",
              "Salon", "Cristal", "Palmer", "Sena", "Ridge", "Krug", "Grange"}


def _key(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return " " + " ".join(re.sub(r"[^a-z0-9]+", " ", ascii_text.lower()).split()) + " "


# longest names first, so "Napa Valley" wins over "Napa" and "Corton Charlemagne" over "Corton"
_NAMES = sorted(
    (
        (_key(name), region, country)
        for region, (country, names) in _PLACES.items()
        for name in names
        if name not in _AMBIGUOUS
    ),
    key=lambda entry: -len(entry[0]),
)
# Unambiguous only with their own context: "Graham's 1977 Vintage Port", "Krug 1990 Champagne"
_CONTEXT_NAMES = {
    "Port": ("Douro", "Portugal", r" (?:vintage|tawny|colheita|late bottled|lbv|ruby|white) port |\bport \d{4} | \d{4} port "),
    "Krug": ("Champagne", "France", r"(?<!charles) krug "),
    "Cristal": ("Champagne", "France", r" louis roederer cristal | cristal \d{4} "),
    "Salon": ("Champagne", "France", r" salon le mesnil | salon blanc de blancs "),
}


_CASK_RE = re.compile(r" (?:sherry |wine |port )?(?:cask|casks|finish|finished|wood|barrel|barrels|butt|butts|hogshead|matured)\b")
# whisky bottler lines name the bottler's town, not the distillery's: "Bottled 2014, by ..., Linkwood"
_BOTTLER_RE = re.compile(r"\b(?:bottled|distilled)\b", re.IGNORECASE)


def place_in_text(text: str | None) -> tuple[str, str] | None:
    """(region, country) of the first place name in the text, or None."""
    if not text:
        return None
    key = _key(text)
    for name, region, country in _NAMES:
        start = key.find(name)
        while start != -1:
            # "Marsala Cask", "Amontillado Finish", "Chateau Margaux Cask": the cask, not the origin
            if not _CASK_RE.match(key, start + len(name) - 1):
                return region, country
            start = key.find(name, start + 1)
    for region, country, pattern in _CONTEXT_NAMES.values():
        if re.search(pattern, key):
            return region, country
    return None


def lot_geography(
    stated_region: str | None, texts: list[str | None]
) -> tuple[str | None, str | None]:
    """Region and country of a lot.

    The catalogue's own "Region:" line wins. A region that names a country ("Japan") is the
    country. Otherwise the first text that names a known place gives both.
    """
    if stated_region:
        country = country_name(stated_region)
        if country:
            return stated_region, country
        place = region_to_country(stated_region)
        if place:
            return stated_region, place
        found = place_in_text(stated_region)
        if found:
            return stated_region, found[1]
    for text in texts:
        if text and _BOTTLER_RE.search(text):
            continue
        found = place_in_text(text)
        if found:
            region, country = found
            return stated_region or region, country
    return stated_region, None
