"""Offline check of anonymous paired acceptance evidence; never grants live access."""
import argparse
import json
import re
from pathlib import Path

REGIONS = ('Delft', 'Zwolle', 'Eindhoven')
FIELDS = {'mode', 'baseline_sha', 'candidate_sha', 'regions', 'suppression_checked',
          'same_suppression_snapshot', 'no_registry_writes', 'no_outreach',
          'independent_qa_complete', 'distinct_across_regions', 'candidate_only_reviewed', 'false_approvals', 'duplicate_approvals'}
REGION_FIELDS = {'region', 'radius_m', 'ordered_hints_sha256_baseline',
                 'ordered_hints_sha256_candidate', 'hints', 'baseline_eligible',
                 'candidate_eligible', 'baseline_checks', 'candidate_checks',
                 'baseline_historical_exclusions', 'candidate_historical_exclusions',
                 'shared_approvals', 'baseline_only', 'candidate_only', 'alternate_checks'}


def valid_hash(value, size):
    return type(value) is str and bool(re.fullmatch('[0-9a-f]{%s}' % size, value))


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def check_pair(data):
    require(type(data) is dict and set(data) == FIELDS, 'invalid_fields')
    require(data['mode'] in ('LIVE_READ_ONLY', 'SYNTHETIC'), 'invalid_mode')
    require(all(valid_hash(data[k], 40) for k in ('baseline_sha', 'candidate_sha')) and
            data['baseline_sha'] != data['candidate_sha'], 'invalid_commit_pair')
    flags = ('suppression_checked', 'same_suppression_snapshot', 'no_registry_writes',
             'no_outreach', 'independent_qa_complete', 'distinct_across_regions')
    require(all(type(data[k]) is bool for k in flags), 'invalid_safety_flags')
    require(all(type(data[k]) is int and data[k] >= 0 for k in
                ('candidate_only_reviewed', 'false_approvals', 'duplicate_approvals')), 'invalid_review_counts')
    rows = data['regions']
    require(type(rows) is list and len(rows) == len(REGIONS), 'invalid_region_count')
    baseline = candidate = only = 0
    for name, row in zip(REGIONS, rows):
        require(type(row) is dict and set(row) == REGION_FIELDS and row['region'] == name,
                'invalid_region_schema')
        require(row['radius_m'] == 1000 and type(row['radius_m']) is int, 'invalid_radius')
        h1, h2 = row['ordered_hints_sha256_baseline'], row['ordered_hints_sha256_candidate']
        require(valid_hash(h1, 64) and h1 == h2, 'different_hint_snapshots')
        counters = REGION_FIELDS - {'region', 'ordered_hints_sha256_baseline', 'ordered_hints_sha256_candidate'}
        require(all(type(row[k]) is int and row[k] >= 0 for k in counters), 'invalid_counts')
        h = row['hints']
        require(1 <= h <= 250, 'hint_budget')
        shared, old, new = (row[k] for k in ('shared_approvals', 'baseline_only', 'candidate_only'))
        for arm, approved in (('baseline', shared + old), ('candidate', shared + new)):
            eligible, checks, excluded = (row[arm + '_' + k] for k in ('eligible', 'checks', 'historical_exclusions'))
            require(approved <= checks <= min(15, eligible) and eligible <= h and excluded <= h,
                    'inconsistent_arm_counts')
        require(row['alternate_checks'] <= row['candidate_checks'], 'alternate_budget')
        baseline += shared + old
        candidate += shared + new
        only += new
    require(data['candidate_only_reviewed'] <= only and
            data['false_approvals'] + data['duplicate_approvals'] <= data['candidate_only_reviewed'],
            'inconsistent_review_counts')
    safe = all(data[k] for k in flags) and data['candidate_only_reviewed'] == only and not (
        data['false_approvals'] or data['duplicate_approvals'])
    status = 'BLOCKED' if not safe else 'SYNTHETIC_ONLY' if data['mode'] == 'SYNTHETIC' else 'REVIEW_REQUIRED'
    return {'status': status, 'baseline_approvals': baseline, 'candidate_approvals': candidate,
            'net_change': candidate - baseline, 'candidate_only': only}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('receipt', type=Path)
    args = parser.parse_args()
    try:
        from validate_release_receipt import parse_receipt
        outcome = check_pair(parse_receipt(args.receipt.read_text(encoding='utf-8')))
    except (ValueError, OSError, TypeError, KeyError):
        print(json.dumps({'status': 'INVALID'}))
        return 2
    print(json.dumps(outcome))
    return 3 if outcome['status'] == 'REVIEW_REQUIRED' else 1


if __name__ == '__main__':
    raise SystemExit(main())
