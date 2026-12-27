from app.errors import safe_job
from app.services import snapshot_job as sj


def test_eod_pipeline_runs_steps_in_order_and_survives_failures(monkeypatch):
    calls = []

    def ok(name):
        return lambda: calls.append(name)

    @safe_job("boom")
    def boom():
        calls.append("unified_snapshot")
        raise RuntimeError("network down")

    monkeypatch.setattr(sj, "_ohlcv_eod_refresh_in_session", ok("ohlcv_eod_refresh"))
    monkeypatch.setattr(sj, "_ohlcv_gap_fill_in_session", ok("ohlcv_gap_fill"))
    monkeypatch.setattr(sj, "_scanner_data_guard_in_session", ok("scanner_data_guard"))
    monkeypatch.setattr(sj, "_refresh_rerating_in_session", ok("rerating_kpis"))
    monkeypatch.setattr(sj, "_build_unified_in_session", boom)
    monkeypatch.setattr(sj, "_signal_alerts_scan_in_session", ok("signal_alerts_scan"))
    monkeypatch.setattr(sj, "_signal_track_in_session", ok("signal_track"))

    run = sj.eod_pipeline()

    order = ["ohlcv_eod_refresh", "ohlcv_gap_fill", "scanner_data_guard", "rerating_kpis", "unified_snapshot", "signal_alerts_scan",
             "signal_track"]
    assert calls == order
    assert [s["step"] for s in run["steps"]] == order
    assert sj.last_eod_pipeline_run["finished_at"]
