"""Demonstration scenarios — INPUTS ONLY.

Results are never stored here; the app always runs these inputs through the engine.
`intended` documents the business story each scenario should demonstrate and is
verified by tests/test_scenarios.py against actual engine output.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Scenario:
    key: str
    title: str
    story: str
    inputs: dict
    intended: str


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        key="sweden",
        title="Profitable Swedish expansion",
        story="A customer needs 100 hours of local operational support in Sweden at EUR 100/h.",
        inputs={"customer_id": "C001", "country_code": "SE", "service_id": "S01",
                "monthly_hours": 100, "customer_price_per_hour_eur": "100.00"},
        intended="Quotable; top-quality partner meets the target margin; sales review only.",
    ),
    Scenario(
        key="austria",
        title="Austrian quality vs profitability",
        story="Local operational support in Austria at EUR 110/h — the best partner is also the most expensive.",
        inputs={"customer_id": "C003", "country_code": "AT", "service_id": "S01",
                "monthly_hours": 100, "customer_price_per_hour_eur": "110.00"},
        intended="Quotable; quality-first default needs finance review while a lower-quality "
                 "eligible alternative earns a far higher margin with sales review.",
    ),
    Scenario(
        key="finland",
        title="Finnish blocked opportunity",
        story="Local operational support in Finland — the partner network cannot serve it under current policy.",
        inputs={"customer_id": "C002", "country_code": "FI", "service_id": "S01",
                "monthly_hours": 40, "customer_price_per_hour_eur": "100.00"},
        intended="Blocked: no eligible partner (one below the quality minimum, one with an expired rate).",
    ),
)

SCENARIOS_BY_KEY = {s.key: s for s in SCENARIOS}
