import pytest

from graphmem.temporal import TemporalError, normalize_timestamp


def test_normalizes_utc_variants_to_one_format():
    assert normalize_timestamp("2026-03-03") == "2026-03-03T00:00:00+00:00"
    assert normalize_timestamp("2026-03-03T11:30:00Z") == "2026-03-03T11:30:00+00:00"
    assert normalize_timestamp("2026-03-03T13:30:00+02:00") == "2026-03-03T11:30:00+00:00"
    assert normalize_timestamp(" 2026-03-03T11:30:00 ") == "2026-03-03T11:30:00+00:00"


def test_rejects_garbage_and_out_of_range_years():
    with pytest.raises(TemporalError, match="ISO-8601"):
        normalize_timestamp("next tuesday")
    with pytest.raises(TemporalError, match="outside"):
        normalize_timestamp("1969-12-31T23:59:59Z")
    with pytest.raises(TemporalError, match="outside"):
        normalize_timestamp("2101-01-01T00:00:00Z")
    with pytest.raises(TemporalError, match="non-empty"):
        normalize_timestamp("")
    with pytest.raises(TemporalError, match="non-empty"):
        normalize_timestamp(42)  # type: ignore[arg-type]
