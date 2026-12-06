"""Tests for the reversible live patch verifier (docker + HTTP are mocked)."""
from __future__ import annotations

import sys
import types

from adapt.sandbox import live_patch_verify as lpv


class _Patch:
    diff = "--- a\n+++ b\n@@ -1 +1 @@\n-ORIGINAL\n+PATCHED"


def _mock_http(monkeypatch, baseline_rows, attack_rows):
    import adapt.sandbox.web_attack as wa

    monkeypatch.setattr(wa, "login", lambda s, b: None)
    monkeypatch.setattr(wa, "set_security", lambda s, b, lvl: None)
    seq = iter(
        [
            {"status": 200, "rows": baseline_rows, "body_len": 10},
            {"status": 200, "rows": attack_rows, "body_len": 10},
        ]
    )
    monkeypatch.setattr(wa, "sqli", lambda s, b, p: next(seq))
    monkeypatch.setitem(sys.modules, "requests", types.SimpleNamespace(Session=lambda: object()))


def test_skips_when_container_not_running(monkeypatch):
    monkeypatch.setattr(lpv, "_container_running", lambda c: False)
    res = lpv.verify_patch_live(_Patch())
    assert res["closed"] is None
    assert res["applied"] is False
    assert "skipped" in res["detail"]


def test_closed_patch_restores_original(monkeypatch):
    import adapt.orchestrator as orch

    state = {"file": b"ORIGINAL"}
    monkeypatch.setattr(lpv, "_container_running", lambda c: True)
    monkeypatch.setattr(lpv, "_read_file", lambda c, p: state["file"])

    def _write(c, p, content):
        state["file"] = content
        return True

    monkeypatch.setattr(lpv, "_write_file", _write)
    monkeypatch.setattr(orch, "_apply_unified_diff", lambda src, diff: "PATCHED")
    # After a good patch the injection leaks no more than the baseline row.
    _mock_http(monkeypatch, baseline_rows=1, attack_rows=1)

    res = lpv.verify_patch_live(_Patch())
    assert res["applicable"] is True
    assert res["applied"] is True
    assert res["closed"] is True
    assert res["restored"] is True
    assert state["file"] == b"ORIGINAL"  # original was put back


def test_open_patch_still_restores(monkeypatch):
    import adapt.orchestrator as orch

    state = {"file": b"ORIGINAL"}
    monkeypatch.setattr(lpv, "_container_running", lambda c: True)
    monkeypatch.setattr(lpv, "_read_file", lambda c, p: state["file"])
    monkeypatch.setattr(lpv, "_write_file", lambda c, p, content: state.__setitem__("file", content) or True)
    monkeypatch.setattr(orch, "_apply_unified_diff", lambda src, diff: "PATCHED")
    # A weak patch: the injection still leaks extra rows.
    _mock_http(monkeypatch, baseline_rows=1, attack_rows=5)

    res = lpv.verify_patch_live(_Patch())
    assert res["closed"] is False
    assert res["restored"] is True
    assert state["file"] == b"ORIGINAL"


def test_non_applying_patch_touches_nothing(monkeypatch):
    import adapt.orchestrator as orch

    writes = []
    monkeypatch.setattr(lpv, "_container_running", lambda c: True)
    monkeypatch.setattr(lpv, "_read_file", lambda c, p: b"ORIGINAL")
    monkeypatch.setattr(lpv, "_write_file", lambda c, p, content: writes.append(content) or True)
    monkeypatch.setattr(orch, "_apply_unified_diff", lambda src, diff: None)  # does not apply

    res = lpv.verify_patch_live(_Patch())
    assert res["applicable"] is False
    assert res["applied"] is False
    assert writes == []  # nothing was written to the container
