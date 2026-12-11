"""Backlog 1: InvIT/REIT books are recognised from NSE's own category labels."""

import json
from datetime import datetime

from ipo.core.constants import IST
from ipo.core.types import RawResponse
from ipo.data.sources.nse import is_trust_issue_name, parse_subscription


def _raw(categories: list[tuple[str, str]]) -> RawResponse:
    rows = [{"category": c, "noOfTotalMeant": v} for c, v in categories]
    return RawResponse(
        source="nse",
        url="x",
        fetched_at=datetime(2026, 1, 1, tzinfo=IST),
        content=json.dumps({"dataList": rows}),
        content_hash="x",
    )


def test_invit_categories_flag_trust() -> None:
    sub = parse_subscription(
        _raw([("Institutional Investors", "13.2"), ("Other Investors", "4.74"), ("Total", "9.35")])
    )
    assert sub.trust_categories is True
    assert sub.qib is None and sub.total == 9.35


def test_equity_book_is_not_trust() -> None:
    sub = parse_subscription(
        _raw([("Qualified Institutional Buyers(QIBs)", "3.4"), ("Total", "7.2")])
    )
    assert sub.trust_categories is False


def test_trust_name_backstop_is_narrow() -> None:
    assert is_trust_issue_name("Cube Highways Trust InvIT")
    assert is_trust_issue_name("Bagmane Prime Office REIT")
    assert not is_trust_issue_name("Knack Packaging Limited")
    assert not is_trust_issue_name("Trustline Securities Limited")
