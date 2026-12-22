"""Read-only five-lead comparison; no workflow, writer, sender or CLI command."""
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from os import environ
from time import monotonic
from types import MappingProxyType

from target_scope import validate_requested_keywords
from verified_fill import EXTRA_REGION_SETS, NATIONAL_NAMES, fill_verified


class TrialBlocked(RuntimeError):
    """A fixed reason safe for reporting without lead or credential data."""


@dataclass(frozen=True)
class MailboxProof:
    provider_id: str
    address: str
    method: str
    status: str
    valid_until: datetime


@dataclass(frozen=True)
class TrialSnapshot:
    """Ordered source hints and a complete, access-authorized suppression index."""

    candidates: tuple
    suppressions: tuple


@dataclass(frozen=True)
class _ApprovedBinding:
    # A future, explicitly reviewed binding must read from already authorized
    # sources only. No delivery, probing, updates or raw-data logging.
    load_snapshot: Callable[[str, list[str], float], TrialSnapshot]
    lookup_mailbox_proof: Callable[[str], MailboxProof | None]


# Reviewed, code-level bindings only; never populated from ENV/URLs/CLI/input.
# Intentionally empty: no approved live mailbox-level verifier is configured.
_APPROVED_BINDINGS = MappingProxyType({})
_POSITIVE_METHODS = frozenset({"recipient_confirmed", "authoritative_exact_mailbox"})
_FALSE_VALUES = {"", "0", "false", "no", "off"}


def _require_sending_off():
    if environ.get("SEND_ENABLED", "").strip().lower() not in _FALSE_VALUES:
        raise TrialBlocked("TRIAL_SEND_NOT_OFF")


def compare_trial(provider_id, region, keywords, radius_km):
    """Refuse before loading candidates or touching a network without a binding."""
    _require_sending_off()
    if type(provider_id) is not str or provider_id not in _APPROVED_BINDINGS:
        raise TrialBlocked("TRIAL_NO_APPROVED_MAILBOX_VERIFIER")
    binding = _APPROVED_BINDINGS[provider_id]
    # Only one frozen cohort; both worker counts see the same candidate hints
    # and complete suppression evidence. No writer credential is needed.
    _single_region(region)
    if (type(binding) is not _ApprovedBinding or type(keywords) is not list
            or not 1 <= len(keywords) <= 8 or type(radius_km) not in (int, float)
            or not 0.5 <= radius_km <= 30):
        raise TrialBlocked("TRIAL_INVALID_CONFIG")
    validate_requested_keywords(keywords)
    try:
        snapshot = binding.load_snapshot(region, keywords, radius_km)
    except Exception:
        raise TrialBlocked("TRIAL_SNAPSHOT_UNAVAILABLE") from None
    from mail_domain_route import mail_domain_route
    return _compare(snapshot, region, keywords, radius_km, provider_id,
                    binding.lookup_mailbox_proof, mail_domain_route)


def _single_region(region):
    if type(region) is not str or not 2 <= len(region.strip()) <= 100:
        raise TrialBlocked("TRIAL_REQUIRES_ONE_REGION")
    key = region.strip().casefold()
    if key == "auto" or key in NATIONAL_NAMES or key in EXTRA_REGION_SETS:
        raise TrialBlocked("TRIAL_REQUIRES_ONE_REGION")


def _compare(snapshot, region, keywords, radius_km, provider_id, lookup, dns_check):
    """Dependency seam for offline fixtures; not a live provider registration."""
    _require_sending_off()
    _single_region(region)
    if (type(snapshot) is not TrialSnapshot
            or type(snapshot.candidates) is not tuple
            or type(snapshot.suppressions) is not tuple):
        raise TrialBlocked("TRIAL_SNAPSHOT_UNAVAILABLE")
    cohort = deepcopy(snapshot.candidates)
    suppressions = deepcopy(snapshot.suppressions)
    identities, measurements = [], []

    for workers in (1, 4):
        looked_up = refused = 0

        def mailbox_gate(candidate):
            nonlocal looked_up, refused
            looked_up += 1
            address = candidate["email"].casefold()
            try:
                proof = lookup(address)
                accepted = (type(proof) is MailboxProof
                            and proof.provider_id == provider_id
                            and type(proof.address) is str
                            and proof.address.casefold() == address
                            and proof.status == "VERIFIED"
                            and proof.method in _POSITIVE_METHODS
                            and isinstance(proof.valid_until, datetime)
                            and datetime.now(timezone.utc) < proof.valid_until)
            except Exception:
                accepted = False
            refused += not accepted
            return accepted

        start = monotonic()
        # Reuse official-site, location, contact, DNS/MX and dedupe validation.
        # Keep all returned lead data local to this process; report counts only.
        result = fill_verified(
            region, keywords, radius_km, target=5, workers=workers,
            discoverer=lambda **_: {"candidates": list(deepcopy(cohort))},
            load_registry=lambda: deepcopy(suppressions),
            collect_evidence=True, mail_domain_check=dns_check,
            accept_candidate=mailbox_gate,
        )
        identities.append(tuple(
            (row["company"], row["website"], row["email"].casefold())
            for row in result["approved"]
        ))
        measurements.append({
            "workers": workers,
            "verified": len(identities[-1]),
            "sites_checked": result["counts"]["sites_checked"],
            "site_http_403": result["counts"]["access_reason_homepage_http_access_denied"],
            "site_http_429": result["counts"]["access_reason_homepage_http_rate_limited"],
            "mailbox_lookups": looked_up,
            "mailbox_refused": refused,
            "elapsed_ms": round((monotonic() - start) * 1000),
        })

    same = identities[0] == identities[1]
    return {
        "status": "PASS" if same and len(identities[0]) == 5 else "FAIL",
        "same_ordered_results": same,
        "measurements": measurements,
        "send_enabled": False,
    }
