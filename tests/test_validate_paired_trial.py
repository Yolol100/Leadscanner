import copy
import unittest
from validate_paired_trial import REGIONS, check_pair


def receipt():
    return dict(mode='LIVE_READ_ONLY', baseline_sha='a'*40, candidate_sha='b'*40,
        regions=[dict(region=name, radius_m=1000, ordered_hints_sha256_baseline='c'*64,
            ordered_hints_sha256_candidate='c'*64, hints=250, baseline_eligible=80,
            candidate_eligible=190, baseline_checks=15, candidate_checks=15,
            baseline_historical_exclusions=5, candidate_historical_exclusions=6,
            shared_approvals=1, baseline_only=0, candidate_only=1, alternate_checks=0)
            for name in REGIONS], suppression_checked=True, same_suppression_snapshot=True,
        no_registry_writes=True, no_outreach=True, independent_qa_complete=True, distinct_across_regions=True,
        candidate_only_reviewed=3, false_approvals=0, duplicate_approvals=0)


class PairTests(unittest.TestCase):
    def test_review_only(self):
        r=check_pair(receipt())
        self.assertEqual(r, dict(status='REVIEW_REQUIRED', baseline_approvals=3,
                                 candidate_approvals=6, net_change=3, candidate_only=3))

    def test_synthetic_cannot_approve(self):
        d=receipt(); d['mode']='SYNTHETIC'
        self.assertEqual(check_pair(d)['status'],'SYNTHETIC_ONLY')

    def test_missing_safety_or_review_blocks(self):
        for key,value in [('suppression_checked',False), ('same_suppression_snapshot',False),
                          ('no_registry_writes',False), ('no_outreach',False),
                          ('independent_qa_complete',False), ('distinct_across_regions',False), ('candidate_only_reviewed',2),
                          ('false_approvals',1), ('duplicate_approvals',1)]:
            d=receipt();d[key]=value
            self.assertEqual(check_pair(d)['status'],'BLOCKED',key)

    def test_invalid_snapshot_budget_or_schema(self):
        for key,value in [('ordered_hints_sha256_candidate','d'*64),('radius_m',2000),
                          ('candidate_checks',16),('hints',251),('shared_approvals',16),
                          ('alternate_checks',16),('candidate_only',True),('company','example')]:
            d=receipt();d['regions'][0][key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):check_pair(d)

    def test_wrong_region_and_extra_fields(self):
        d=receipt();d['regions'].reverse()
        with self.assertRaises(ValueError):check_pair(d)
        d=receipt();d['email']='example@example.invalid'
        with self.assertRaises(ValueError):check_pair(d)

    def test_no_improvement_not_raised_to_positive(self):
        d=receipt()
        for row in d['regions']:row['candidate_only']=0;row['baseline_only']=1
        d['candidate_only_reviewed']=0
        self.assertEqual(check_pair(d)['net_change'],-3)


if __name__=='__main__':unittest.main()
