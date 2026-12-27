from app.services.whats_changed import compute_changes, make_headline


def test_no_before_returns_empty():
    assert compute_changes({}, {"mps": 90}) == {}


def test_numeric_threshold():
    ch = compute_changes({"mps": 84, "growth_visibility": 70}, {"mps": 91, "growth_visibility": 72})
    assert "mps" in ch and ch["mps"]["delta"] == 7
    assert "growth_visibility" not in ch


def test_phase_flip_and_headline():
    ch = compute_changes({"phase_label": "Momentum", "nms": 60}, {"phase_label": "Euphoric", "nms": 61})
    assert ch["phase_label"]["after"] == "Euphoric"
    assert "Phase Momentum→Euphoric" in make_headline(ch)


def test_none_values_ignored():
    assert compute_changes({"mps": None}, {"mps": 80}) == {}
