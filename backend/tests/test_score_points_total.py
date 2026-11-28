"""ACC-04 收尾：分值换算与确认校验的补充用例。

单独成文件的原因：旧的 test_productization_03.py 在本会话里被进程句柄占用，
无法追加；这些用例与它同族，后续可合并。
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from routers.scorestrategy import _points_to_weight, check_card_total


class _Card:
    def __init__(self, total=100.0):
        self.total_score = total


class _Item:
    _seq = 0

    def __init__(self, weight: float, max_score: float, name: str = "项"):
        _Item._seq += 1
        self.id = _Item._seq
        self.name = name
        self.weight = weight
        self.max_score = max_score


def test_points_falls_back_to_max_score_when_blank():
    """满分留空时按分值兜底：填 12 分就该是 12 分，不能变成 weight=0.12/max=0。"""
    w, m = _points_to_weight({"points": "12", "max_score": 0})
    assert abs(w - 0.12) < 1e-12 and m == 12.0


def test_points_respects_explicit_max_score():
    w, m = _points_to_weight({"points": "12", "max_score": 10})
    assert abs(w - 0.12) < 1e-12 and m == 10.0


def test_confirm_total_exact_100_passes():
    items = [_Item(0.6, 60), _Item(0.15, 15), _Item(0.25, 25)]
    assert check_card_total(_Card(100), items) == 100.0


def test_confirm_rejects_mismatch():
    with pytest.raises(HTTPException) as ei:
        check_card_total(_Card(100), [_Item(0.12, 12)])
    assert ei.value.detail["code"] == "SCORE_TOTAL_MISMATCH"
    assert ei.value.detail["actual"] == 12.0


def test_confirm_rejects_weight_drift():
    with pytest.raises(HTTPException) as ei:
        check_card_total(_Card(12), [_Item(0.5, 12)])
    assert ei.value.detail["code"] == "SCORE_WEIGHT_DRIFT"


def test_confirm_rejects_empty():
    with pytest.raises(HTTPException) as ei:
        check_card_total(_Card(100), [])
    assert ei.value.status_code == 400
