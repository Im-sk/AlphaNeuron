from app.services.kite_sync import _clean_order_id


def test_missing_order_id_is_none_not_the_string_none():
    assert _clean_order_id(None) is None
    assert _clean_order_id("") is None
    assert _clean_order_id("  ") is None
    assert _clean_order_id("None") is None


def test_real_order_id_is_kept_as_text():
    assert _clean_order_id("240101000123456") == "240101000123456"
    assert _clean_order_id(240101000123456) == "240101000123456"
