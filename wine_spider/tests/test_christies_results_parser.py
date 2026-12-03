from pathlib import Path

from wine_spider.helpers.christies.results_parser import parse_results_cards

SAMPLE = (Path(__file__).parent / "christies_results_sample.html").read_text(encoding="utf-8")


def test_cards_from_streamed_payload_split_across_chunks():
    live, online = parse_results_cards(SAMPLE)
    assert live == {
        "sale_id": "23591",
        "sale_number": "2619",
        "title": 'Fine & Rare Wines "Two"',
        "location": "Hong Kong",
        "start_date": "2012-12-15",
        "end_date": "2012-12-15",
        "url": "https://www.christies.com/en/auction/auction-23591",
    }
    assert online["url"] == "https://onlineonly.christies.com/sso?SaleID=30830&SaleNumber=23823"
    assert online["end_date"] == "2025-11-28"


def test_page_without_calendar_payload():
    assert parse_results_cards("<html><body>blocked</body></html>") is None
