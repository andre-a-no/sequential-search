"""Контракт четвёртого/пятого исхода (ADR-005 дыра D, ADR-006).

Спецификация, а не набор проверок «на всякий случай». Три утверждения, которые
нельзя нарушить без потери смысла WITHDRAW/RESUME:

1. StoppingRule физически не способен породить WITHDRAW/RESUME. Это граница
   ответственности: улики решают про гипотезу, стоимость решает про игру.
2. WITHDRAW — терминальный, RESUME — нет. Если RESUME станет терминальным,
   возобновление превратится в новый поиск с обнулёнными уликами.
3. Возврат α возможен ровно в пределах зарезервированного. Иначе бюджет
   печатает α из воздуха и global guarantee ложна.
"""
from __future__ import annotations

import math
from dataclasses import replace

import pytest

from sequential_search.core.edge import (
    TERMINAL_DECISIONS,
    Decision,
    Edge,
    EvidenceState,
    RuleContractError,
    threshold_rule,
)
from sequential_search.policy.base import Budgets


class _BadRule:
    """Правило-нарушитель: пытается решить про стоимость через улики."""

    def __init__(self, verdict: Decision) -> None:
        self._verdict = verdict

    def decide(self, evidence: EvidenceState) -> Decision:
        return self._verdict


def _edge(rule) -> Edge:
    return Edge(source="a", target="b", rule=rule)


@pytest.mark.parametrize("verdict", [Decision.WITHDRAW, Decision.RESUME])
def test_rule_cannot_produce_cost_side_decisions(verdict: Decision) -> None:
    e = _edge(_BadRule(verdict))
    with pytest.raises(RuleContractError):
        e.decide(EvidenceState(e=1.0))


def test_threshold_rule_never_emits_withdraw_or_resume() -> None:
    rule = threshold_rule(upper=10.0, lower=0.1)
    seen = {rule.decide(EvidenceState(e=x)) for x in (0.01, 0.5, 3.0, 99.0)}
    assert seen <= {Decision.ACCEPT, Decision.REJECT, Decision.PENDING}


def test_terminal_membership() -> None:
    assert Decision.WITHDRAW in TERMINAL_DECISIONS
    assert Decision.RESUME not in TERMINAL_DECISIONS
    assert Decision.PENDING not in TERMINAL_DECISIONS


def test_reserve_then_refund_is_conservative() -> None:
    b = Budgets(alpha_left=0.05, cost_left=100.0)
    b2 = b.reserve(alpha=0.01, cost=30.0)
    assert b2.alpha_total == pytest.approx(0.05)
    assert b2.cost_total == pytest.approx(100.0)
    b3 = b2.refund(alpha=0.01, cost=30.0)
    assert b3.alpha_left == pytest.approx(0.05)
    assert b3.cost_left == pytest.approx(100.0)
    assert b3.alpha_reserved == pytest.approx(0.0)


def test_overreserve_rejected_b1() -> None:
    b = Budgets(alpha_left=0.05, cost_left=100.0)
    with pytest.raises(ValueError, match="B1"):
        b.reserve(alpha=0.06, cost=1.0)
    with pytest.raises(ValueError, match="B1"):
        b.reserve(alpha=0.01, cost=101.0)


def test_overrefund_rejected_b2() -> None:
    """WITHDRAW не может напечатать α — ровно то, ради чего введено reserved."""
    b = Budgets(alpha_left=0.04, cost_left=70.0, alpha_reserved=0.01, cost_reserved=30.0)
    with pytest.raises(ValueError, match="B2"):
        b.refund(alpha=0.02, cost=0.0)
    with pytest.raises(ValueError, match="B2"):
        b.refund(alpha=0.0, cost=31.0)


@pytest.mark.parametrize("field", ["alpha_left", "cost_left", "alpha_reserved", "cost_reserved"])
@pytest.mark.parametrize("value", [-0.005, math.nan, math.inf, -math.inf, True])
def test_invalid_budget_field(field: str, value: float) -> None:
    with pytest.raises(ValueError, match=field):
        replace(Budgets(0.05, 100), **{field: value})


@pytest.mark.parametrize("operation", [Budgets.reserve, Budgets.refund])
@pytest.mark.parametrize("value", [-0.005, math.nan, math.inf, -math.inf, True])
def test_invalid_transfer_is_rejected_before_arithmetic(operation, value: float) -> None:
    # Both balances are positive. Negative transfers could otherwise reverse direction.
    b = Budgets(0.05, 100).reserve(0.01, 30)
    with pytest.raises(ValueError, match="alpha"):
        operation(b, alpha=value, cost=1)
    with pytest.raises(ValueError, match="cost"):
        operation(b, alpha=0.005, cost=value)


def test_affordability_matches_reservation_at_the_boundary() -> None:
    b = Budgets(0.05, 1)
    assert b.can_afford(1)
    reserved = b.reserve(0.05, 1)
    assert reserved.refund(0.05, 1) == b
    assert reserved.can_afford(0)
    assert reserved.reserve(0, 0) == reserved
    over = math.nextafter(1.0, math.inf)
    assert not b.can_afford(over)
    with pytest.raises(ValueError, match="B1"):
        b.reserve(0, over)
    with pytest.raises(ValueError, match="B2"):
        reserved.refund(0, over)
