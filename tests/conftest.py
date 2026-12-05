import os
from datetime import timedelta

import pytest

os.environ.setdefault("TA_NEWS_LIVE", "0")  # never poll real sites in tests

from ta_advisor.data import demo


@pytest.fixture
def sol_candles():
    return demo.sol_candles()


@pytest.fixture
def now(sol_candles):
    # Just after the last 4h candle closed.
    return sol_candles[-1].open_time + timedelta(hours=4, minutes=1)
