from pathlib import Path
from types import SimpleNamespace

import pytest
from selenium.common.exceptions import TimeoutException

from betting_odds_scraper.scrapers.betano.scraper import BetanoScraper
from betting_odds_scraper.scrapers.exceptions import (
    PageStructureChangedError,
    TransientNavigationError,
)


class FakeDriver:
    page_source = "<html><script>window['initial_state'] = data;</script></html>"

    def __init__(self, state, error=None, pending_polls=0):
        self.state = state
        self.error = error
        self.pending_polls = pending_polls
        self.state_reads = 0

    def get(self, url):
        self.url = url

    def execute_script(self, script):
        assert "initial_state" in script
        self.state_reads += 1
        if self.error:
            return {"error": self.error}
        if self.pending_polls > 0:
            self.pending_polls -= 1
            return None
        return None if self.state is None else {"state": self.state}

    def save_screenshot(self, path):
        Path(path).write_bytes(b"screenshot")
        return True


def make_scraper(driver, timeout=1):
    browser = SimpleNamespace(
        page_load_timeout_seconds=timeout,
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

    assert scraper.driver.state_reads == 1
    assert len(rows) == 1
    assert (rows[0]["home_team"], rows[0]["away_team"]) == ("Home", "Away")
    assert (rows[0]["odd_1"], rows[0]["odd_x"], rows[0]["odd_2"]) == (1.44, 4.55, 6.2)


def test_initial_state_preload_error_is_not_treated_as_empty_success():
    scraper = make_scraper(FakeDriver({"data": {"blocks": []}}, "fetch failed"))

    with pytest.raises(TransientNavigationError, match="fetch failed"):
        scraper._wait_for_page_ready("league")


def test_initial_state_with_invalid_structure_is_rejected():
    scraper = make_scraper(FakeDriver({"data": {}}))

    with pytest.raises(PageStructureChangedError, match="initial_state"):
        scraper._wait_for_page_ready("league")


def test_initial_state_can_become_available_after_polling():
    state = {"data": {"blocks": []}}
    driver = FakeDriver(state, pending_polls=1)
    scraper = make_scraper(driver, timeout=2)

    assert scraper._wait_for_page_ready("league") == state
    assert driver.state_reads == 2


@pytest.mark.parametrize(
    ("state", "error", "expected_error"),
    [
        (None, None, TransientNavigationError),
        (None, "fetch failed", TransientNavigationError),
        ({"data": {}}, None, PageStructureChangedError),
    ],
)
def test_readiness_failure_saves_debug_artifacts(
    monkeypatch, tmp_path, state, error, expected_error
):
    scraper = make_scraper(FakeDriver(state, error), timeout=0)
    scraper.debug_dir = tmp_path / "debug"
    monkeypatch.setattr(scraper, "_dismiss_overlays", lambda: None)

    with pytest.raises(expected_error):
        scraper.scrape_target_url(SimpleNamespace(name="league"), "https://example.com")

    assert (scraper.debug_dir / "betano_league.png").is_file()
    assert (scraper.debug_dir / "betano_league.html").read_text() == (
        scraper.driver.page_source
    )


def test_navigation_timeout_is_retryable(monkeypatch, tmp_path):
    def fail_navigation(url):
        raise TimeoutException("page load timed out")

    driver = FakeDriver(None)
    scraper = make_scraper(driver)
    scraper.debug_dir = tmp_path / "debug"
    monkeypatch.setattr(driver, "get", fail_navigation)

    with pytest.raises(TransientNavigationError, match="page did not load"):
        scraper.scrape_target_url(SimpleNamespace(name="league"), "https://example.com")

    assert (scraper.debug_dir / "betano_league.png").is_file()
    assert driver.state_reads == 0
