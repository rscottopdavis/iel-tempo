"""Load and validate the commercial policy (policies/commercial_policy.json).

The policy file governs all thresholds. It has no explicit version field, so the
policy version recorded in decisions is its as-of date plus a content hash.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from .config import POLICY_PATH

SUPPORTED_RANKING = ["quality_score_desc", "cost_per_hour_asc", "partner_id_asc"]


class PolicyError(Exception):
    pass


@dataclass(frozen=True)
class Policy:
    as_of: date
    currency: str
    min_quality: int
    margin_target_pct: Decimal
    finance_below_pct: Decimal
    executive_below_pct: Decimal
    require_verified: bool
    require_active: bool
    require_human_review: bool
    ranking: tuple[str, ...]
    duplicate_active_rates: str
    external_sending: bool
    version: str
    source_path: str


def load_policy(path: str | Path = POLICY_PATH) -> Policy:
    path = Path(path)
    raw_bytes = path.read_bytes()
    try:
        data = json.loads(raw_bytes.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise PolicyError(f"Policy file is not valid JSON: {exc}") from exc

    required = ["as_of", "currency", "min_quality", "margin_target_pct", "finance_below_pct",
                "executive_below_pct", "require_verified", "require_active", "require_human_review",
                "ranking", "duplicate_active_rates", "external_sending"]
    missing = [k for k in required if k not in data]
    if missing:
        raise PolicyError(f"Policy is missing keys: {missing}")

    try:
        as_of = date.fromisoformat(data["as_of"])
    except (TypeError, ValueError) as exc:
        raise PolicyError(f"Policy as_of is not an ISO date: {data['as_of']!r}") from exc

    def pct(key):
        v = data[key]
        if isinstance(v, bool) or not isinstance(v, (int, float, str)):
            raise PolicyError(f"Policy {key} must be numeric")
        return Decimal(str(v))

    executive, finance, target = pct("executive_below_pct"), pct("finance_below_pct"), pct("margin_target_pct")
    if not executive < finance <= target:
        raise PolicyError("Policy thresholds must satisfy executive_below < finance_below <= margin_target")
    if list(data["ranking"]) != SUPPORTED_RANKING:
        raise PolicyError(f"Unsupported ranking {data['ranking']}; engine implements {SUPPORTED_RANKING}")
    if data["duplicate_active_rates"] != "block_affected_partner":
        raise PolicyError("Unsupported duplicate_active_rates rule")
    if data["currency"] != "EUR":
        raise PolicyError("Only EUR is supported in the MVP")
    for flag in ("require_verified", "require_active", "require_human_review", "external_sending"):
        if not isinstance(data[flag], bool):
            raise PolicyError(f"Policy {flag} must be true/false")
    if isinstance(data["min_quality"], bool) or not isinstance(data["min_quality"], int):
        raise PolicyError("Policy min_quality must be an integer")

    digest = hashlib.sha256(raw_bytes).hexdigest()[:12]
    return Policy(
        as_of=as_of,
        currency=data["currency"],
        min_quality=data["min_quality"],
        margin_target_pct=target,
        finance_below_pct=finance,
        executive_below_pct=executive,
        require_verified=data["require_verified"],
        require_active=data["require_active"],
        require_human_review=data["require_human_review"],
        ranking=tuple(data["ranking"]),
        duplicate_active_rates=data["duplicate_active_rates"],
        external_sending=data["external_sending"],
        version=f"commercial_policy@{as_of.isoformat()}+sha256:{digest}",
        source_path=str(path),
    )
