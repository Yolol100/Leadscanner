"""Explicitly read-only, fail-closed, anonymous HMAC cohort audit.

No search, Sheets writes, provider calls or prospect data in output.
"""
from __future__ import annotations

import json
import re
from registry_readonly import (authorized_session, read_history_approved,
                               anonymous_hmac_audit)
from dedupe_preflight import candidate_identity

EXPECTED_RUN = '50084874460'
EXPECTED_COUNT = 31


def execute(session=None):
    session = session if session is not None else authorized_session()
    history, approved = read_history_approved(session)
    if len(approved) != EXPECTED_COUNT + 1 or any(
            len(row) < 4 or row[0] != EXPECTED_RUN for row in approved[1:]):
        raise RuntimeError('anonymous_hmac_cohort_mismatch')
    identities = []
    for row in approved[1:]:
        website = str(row[2]).strip().lower()
        email = str(row[3]).strip().lower()
        if not re.fullmatch(r'[^@\s]+@[^@\s]+', email) or not website:
            raise RuntimeError('anonymous_hmac_identity_invalid')
        from dedupe_preflight import normalize_domain
        domain = normalize_domain(website)
        if not domain:
            raise RuntimeError('anonymous_hmac_identity_invalid')
        identities.append({'emails': {email}, 'domains': {domain}})
    result = anonymous_hmac_audit(identities, session=session)
    if result['compared'] != EXPECTED_COUNT or result['register_records'] != 1128:
        raise RuntimeError('anonymous_hmac_count_mismatch')
    return result


if __name__ == '__main__':
    try:
        print('ANONYMOUS_HMAC_AUDIT=' + json.dumps(execute(), sort_keys=True))
    except Exception as exc:
        reason = str(exc)
        allowed = ('audit_stage_v2_blocked', 'audit_stage_v1_',
                   'registry_credentials_missing', 'anonymous_hmac_cohort_mismatch',
                   'anonymous_hmac_identity_invalid', 'anonymous_hmac_count_mismatch')
        safe = reason if reason.startswith(allowed) and len(reason) < 110 else 'audit_stage_unclassified'
        print('ANONYMOUS_HMAC_AUDIT=BLOCKED reason=' + safe)
        raise SystemExit(1)
