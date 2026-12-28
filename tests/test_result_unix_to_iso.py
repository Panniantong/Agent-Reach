import math

from agent_reach.runtime.result import unix_to_iso


def test_unix_to_iso_out_of_range_returns_none():
    assert unix_to_iso(99999999999999999) is None
    assert unix_to_iso(-99999999999999999) is None
    assert unix_to_iso(math.inf) is None


def test_unix_to_iso_normal_value_still_works():
    assert unix_to_iso(0) is None
    assert unix_to_iso(1700000000) == "2023-11-14T22:13:20Z"
