import datetime

import pytest

from gnps2mhd.v1_0.builder import derive_massive_dates

CREATED_MS = 1757689304000
EXPECTED = datetime.datetime(2025, 9, 12, 15, 1, 44, tzinfo=datetime.UTC)


def test_public_summary():
    submission, release = derive_massive_dates(
        {"createdMillis": CREATED_MS, "privacy": "Public"}
    )
    assert submission == EXPECTED
    assert submission.isoformat() == "2025-09-12T15:01:44+00:00"
    assert submission.utcoffset() == datetime.timedelta(0)
    assert release == submission


def test_public_case_insensitive_and_string_millis():
    submission, release = derive_massive_dates(
        {"createdMillis": str(CREATED_MS), "privacy": "public"}
    )
    assert submission == EXPECTED
    assert release == EXPECTED


@pytest.mark.parametrize("privacy", ["Private", "", None])
def test_non_public_summary(privacy):
    summary = {"createdMillis": CREATED_MS}
    if privacy is not None:
        summary["privacy"] = privacy
    submission, release = derive_massive_dates(summary)
    assert submission == EXPECTED
    assert release is None


@pytest.mark.parametrize("value", [None, "", "abc", [], {}])
def test_invalid_created_millis(value):
    assert derive_massive_dates({"createdMillis": value, "privacy": "Public"}) == (
        None,
        None,
    )


def test_missing_created_millis():
    assert derive_massive_dates({"privacy": "Public"}) == (None, None)
    assert derive_massive_dates({}) == (None, None)


def test_independent_of_local_timezone(monkeypatch):
    import time

    monkeypatch.setenv("TZ", "Pacific/Auckland")
    time.tzset()
    try:
        submission, _ = derive_massive_dates({"createdMillis": CREATED_MS})
        assert submission == EXPECTED
    finally:
        monkeypatch.undo()
        time.tzset()
