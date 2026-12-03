from types import SimpleNamespace

import pytest

from betting_odds_scraper.scrapers.betano.scraper import BetanoScraper
from betting_odds_scraper.scrapers.exceptions import PageStructureChangedError


class FakeDriver:
    page_source = "<html><script>window['initial_state'] = data;</script></html>"

    def __init__(self, state, error=None):
        self.state = state
        self.error = error

    def get(self, url):
        self.url = url

    def execute_script(self, script):
        assert "initial_state" in script
        return {"error": self.error} if self.error else {"state": self.state}


def make_scraper(driver):
    browser = SimpleNamespace(
        wait_after_load_min_seconds=0,
        wait_after_load_max_seconds=0,
        wait_after_overlay_dismiss_min_seconds=0,
        wait_after_overlay_dismiss_max_seconds=0,
    )
    config = SimpleNamespace(
        site="betano", browser=browser, datetime=SimpleNamespace(timezone="UTC")
    )
    return BetanoScraper(driver, config)


def test_scrape_reads_state_loaded_by_javascript(monkeypatch):
    event = {
        "name": "Home - Away",
        "startTime": 1772974800000,
        "markets": [
            {
                "type": "MRES",
                "selections": [
                    {"name": "1", "price": 1.44},
                    {"name": "X", "price": 4.55},
                    {"name": "2", "price": 6.2},
                ],
            }
        ],
    }
    scraper = make_scraper(FakeDriver({"data": {"blocks": [{"events": [event]}]}}))
    monkeypatch.setattr(scraper, "_dismiss_overlays", lambda: None)
    target = SimpleNamespace(
        name="league",
        target_id="league",
        sport_id="football",
        country_id="portugal",
        league_id="league",
        sport_slug="futebol",
        country_slug="portugal",
        league_slug="league",
        source_league_id=1,
    )

    rows = scraper.scrape_target_url(target, "https://example.com/league")

    assert len(rows) == 1
    assert (rows[0]["home_team"], rows[0]["away_team"]) == ("Home", "Away")
    assert (rows[0]["odd_1"], rows[0]["odd_x"], rows[0]["odd_2"]) == (1.44, 4.55, 6.2)


def test_initial_state_preload_error_is_not_treated_as_empty_success():
    scraper = make_scraper(FakeDriver({"data": {"blocks": []}}, "fetch failed"))

    with pytest.raises(PageStructureChangedError, match="fetch failed"):
        scraper._wait_for_page_ready("league", timeout=0)


def test_initial_state_with_invalid_structure_is_rejected():
    scraper = make_scraper(FakeDriver({"data": {}}))

    with pytest.raises(PageStructureChangedError, match="initial_state"):
        scraper._wait_for_page_ready("league", timeout=0)
