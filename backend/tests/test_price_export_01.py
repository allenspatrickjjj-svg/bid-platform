"""PRICE_EXPORT_VISUAL_01 — 曲线与引擎一致性。"""
from __future__ import annotations

import price_evaluation as pe
import price_export as px

PAYLOAD = {"max_price": "939860", "our_price": "900000", "cost": "720000",
           "competitors": ["920000"],
           "rule": {"method": "deduction", "base_method": "average",
                    "base_score": "22.5", "up_per_pct": "1", "down_per_pct": "0.5",
                    "confirmed": True}}


def test_every_sample_matches_engine():
    curve = px.compute_curve(PAYLOAD, points=9)
    assert len(curve["samples"]) == 9
    for s in curve["samples"]:
        if s["score"] is None:
            continue
        ref = pe.simulate({**PAYLOAD, "our_price": f"{s['price']:.2f}"})
        assert float(ref["score"]) == s["score"]
        assert float(ref["base_price"]) == s["base"]


def test_base_price_recomputed_per_sample():
    curve = px.compute_curve(PAYLOAD, points=9)
    bases = {round(s["base"], 2) for s in curve["samples"] if s["base"] is not None}
    assert len(bases) > 1, "平均价法下基准价应随我方报价变化"


def test_samples_above_cap_are_skipped():
    curve = px.compute_curve(PAYLOAD, points=11, low=900000, high=1000000)
    above = [s for s in curve["samples"] if s["price"] > 939860]
    assert above and all(s["score"] is None for s in above)


def test_current_point_matches_direct_engine():
    curve = px.compute_curve(PAYLOAD, points=5)
    ref = pe.simulate(PAYLOAD)
    assert curve["current"]["score"] == float(ref["score"])
    assert curve["current"]["base"] == float(ref["base_price"])


def test_bad_range_rejected():
    try:
        px.compute_curve(PAYLOAD, low=1000000, high=900000)
    except ValueError as exc:
        assert "上界" in str(exc)
    else:
        raise AssertionError("应拒绝非法区间")
