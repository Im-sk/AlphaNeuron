import math

from app.services.numeric import clamp, safe_div, safe_float


def test_safe_float_default_rejects_nan_and_inf():
    assert safe_float("1.5") == 1.5
    assert safe_float(None) is None
    assert safe_float("x") is None
    assert safe_float(float("nan")) is None
    assert safe_float(math.inf) is None


def test_safe_float_flags_keep_legacy_behaviour():
    assert safe_float(math.inf, reject_inf=False) == math.inf
    assert safe_float(float("nan"), reject_inf=False) is None
    assert math.isnan(safe_float(float("nan"), reject_nan=False, reject_inf=False))


def test_clamp_and_safe_div():
    assert clamp(12, 0, 10) == 10 and clamp(-1, 0, 10) == 0 and clamp(5, 0, 10) == 5
    assert safe_div(6, 3) == 2.0
    assert safe_div(1, 0) is None and safe_div(None, 2) is None and safe_div(1, None) is None
