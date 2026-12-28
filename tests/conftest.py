from datetime import date

import pytest

from app import hotel


@pytest.fixture(autouse=True)
def date_fixe(monkeypatch):
    """Les tests restent valables quelle que soit la date du jour."""
    monkeypatch.setattr(hotel, "aujourd_hui", lambda: date(2027, 1, 4))
