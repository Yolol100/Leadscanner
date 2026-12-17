"""No-network tests for signed reviewer identity and append-only review ledger."""
import base64
import hashlib
import hmac
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from commercial_fit_review import build_human_review_packet
from commercial_fit_review_ledger import (
    record_human_review,
    verify_reviewer_assertion,
    verify_review_ledger,
)

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
SECRET = b"test-only-gateway-secret-32-bytes-minimum"
ISSUER = "https://auth.webactueel.test/"
AUDIENCE = "leadscanner-commercial-review"
RESULT = {"status":"SCORED","services":[{
    "service":"SEO","fit_score":50,"evidence_count":2,
    "signal_codes":["indexability_blocker","metadata_missing"],
    "evidence_refs":["ev-a","ev-b"],"status":"POTENTIAL_FIT",
    "evidence_assessment":"MINIMUM_CRITERIA_MET",
}]}


def b64(value):
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def assertion(*, subject="reviewer-opaque", role="commercial_fit_reviewer",
              issuer=ISSUER, audience=AUDIENCE, iat=NOW.timestamp(),
              exp=NOW.timestamp()+300, jti="token-unique-1", secret=SECRET):
    claims={"iss":issuer,"aud":audience,"sub":subject,"role":role,
            "iat":int(iat),"exp":int(exp),"jti":jti}
    payload=b64(json.dumps(claims,separators=(",",":")).encode())
    signature=hmac.new(secret,payload.encode("ascii"),hashlib.sha256).digest()
    return payload+"."+b64(signature)


class CommercialFitReviewLedgerTests(unittest.TestCase):
    def test_signed_reviewer_assertion_is_verified(self):
        result=verify_reviewer_assertion(assertion(),secret=SECRET,issuer=ISSUER,
                                         audience=AUDIENCE,now=NOW)
        self.assertEqual(result,{"issuer":ISSUER,"subject":"reviewer-opaque",
                                 "token_id":"token-unique-1"})

    def test_bad_signature_wrong_audience_role_and_expiry_block(self):
        with self.assertRaisesRegex(ValueError,"review_assertion_signature_invalid"):
            verify_reviewer_assertion(assertion()+"x",secret=SECRET,issuer=ISSUER,
                                      audience=AUDIENCE,now=NOW)
        for token in (
            assertion(audience="other"),
            assertion(role="admin"),
            assertion(exp=NOW.timestamp()-1),
            assertion(exp=NOW.timestamp()+3600),
            assertion(iat=NOW.timestamp()+120),
        ):
            with self.subTest(token=token[:10]):
                with self.assertRaises(ValueError):
                    verify_reviewer_assertion(token,secret=SECRET,issuer=ISSUER,
                                              audience=AUDIENCE,now=NOW)

    def test_noncanonical_base64_duplicate_claims_and_extra_claims_block(self):
        token=assertion()
        payload, signature=token.split(".")
        padded=payload+"="
        padded_signature=signature
        with self.assertRaises(ValueError):
            verify_reviewer_assertion(padded+"."+padded_signature,secret=SECRET,
                                      issuer=ISSUER,audience=AUDIENCE,now=NOW)

        duplicate_payload=b64(
            ('{"iss":"'+ISSUER+'","iss":"'+ISSUER+'","aud":"'+AUDIENCE+
             '","sub":"reviewer","role":"commercial_fit_reviewer",'
             '"iat":'+str(int(NOW.timestamp()))+',"exp":'+str(int(NOW.timestamp()+300))+
             ',"jti":"duplicate"}').encode()
        )
        duplicate_sig=b64(hmac.new(SECRET,duplicate_payload.encode("ascii"),hashlib.sha256).digest())
        with self.assertRaisesRegex(ValueError,"review_assertion_payload_invalid"):
            verify_reviewer_assertion(duplicate_payload+"."+duplicate_sig,secret=SECRET,
                                      issuer=ISSUER,audience=AUDIENCE,now=NOW)

        claims={"iss":ISSUER,"aud":AUDIENCE,"sub":"reviewer",
                "role":"commercial_fit_reviewer","iat":int(NOW.timestamp()),
                "exp":int(NOW.timestamp()+300),"jti":"extra","admin":True}
        raw=b64(json.dumps(claims,separators=(",",":")).encode())
        sig=b64(hmac.new(SECRET,raw.encode("ascii"),hashlib.sha256).digest())
        with self.assertRaisesRegex(ValueError,"review_assertion_claims_missing_or_unexpected"):
            verify_reviewer_assertion(raw+"."+sig,secret=SECRET,
                                      issuer=ISSUER,audience=AUDIENCE,now=NOW)

    def test_review_is_persisted_and_chain_verifies(self):
        packet=build_human_review_packet(RESULT)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"review-ledger.sqlite3"
            result=record_human_review(
                packet,decision="APPROVE_POTENTIAL_FIT",
                reviewed_evidence_refs=["ev-a","ev-b"],
                score_fingerprint_value=packet["score_fingerprint"],
                reviewed_at="2026-12-17T11:00:00Z",
                reviewer_assertion=assertion(),database_path=path,
                gateway_secret=SECRET,trusted_issuer=ISSUER,
                expected_audience=AUDIENCE,now=NOW,
            )
            self.assertTrue(result["audit_persisted"])
            self.assertFalse(result["outreach_authorized"])
            self.assertEqual(result["crm_writes"],0)
            self.assertEqual(result["emails_sent"],0)
            self.assertEqual(verify_review_ledger(path)["events"],1)
            self.assertTrue(verify_review_ledger(path)["valid"])

    def test_duplicate_packet_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"ledger.sqlite3"
            packet=build_human_review_packet(RESULT)
            args=dict(
                packet=packet,decision="REJECT_POTENTIAL_FIT",
                reviewed_evidence_refs=["ev-a","ev-b"],
                score_fingerprint_value=packet["score_fingerprint"],
                reviewed_at="2026-12-17T11:00:00Z",
                database_path=path,gateway_secret=SECRET,
                trusted_issuer=ISSUER,expected_audience=AUDIENCE,now=NOW,
            )
            record_human_review(reviewer_assertion=assertion(jti="first"),**args)
            with self.assertRaises(sqlite3.IntegrityError):
                record_human_review(reviewer_assertion=assertion(jti="second"),**args)
            self.assertEqual(verify_review_ledger(path)["events"],1)

    def test_replayed_reviewer_token_is_rejected_for_a_different_packet(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"ledger.sqlite3"
            first=build_human_review_packet(RESULT)
            record_human_review(
                first,decision="REJECT_POTENTIAL_FIT",
                reviewed_evidence_refs=["ev-a","ev-b"],
                score_fingerprint_value=first["score_fingerprint"],
                reviewed_at="2026-12-17T11:00:00Z",
                reviewer_assertion=assertion(jti="replay-token"),
                database_path=path,gateway_secret=SECRET,
                trusted_issuer=ISSUER,expected_audience=AUDIENCE,now=NOW,
            )
            other_result={**RESULT,"services":[{**RESULT["services"][0],"fit_score":65}]}
            second=build_human_review_packet(other_result)
            with self.assertRaises(sqlite3.IntegrityError):
                record_human_review(
                    second,decision="APPROVE_POTENTIAL_FIT",
                    reviewed_evidence_refs=["ev-a","ev-b"],
                    score_fingerprint_value=second["score_fingerprint"],
                    reviewed_at="2026-12-17T11:00:00Z",
                    reviewer_assertion=assertion(jti="replay-token"),
                    database_path=path,gateway_secret=SECRET,
                    trusted_issuer=ISSUER,expected_audience=AUDIENCE,now=NOW,
                )
            self.assertEqual(verify_review_ledger(path)["events"],1)

    def test_update_and_delete_are_blocked(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"ledger.sqlite3"
            packet=build_human_review_packet(RESULT)
            record_human_review(
                packet,decision="REJECT_POTENTIAL_FIT",
                reviewed_evidence_refs=["ev-a","ev-b"],
                score_fingerprint_value=packet["score_fingerprint"],
                reviewed_at="2026-12-17T11:00:00Z",
                reviewer_assertion=assertion(),database_path=path,
                gateway_secret=SECRET,trusted_issuer=ISSUER,
                expected_audience=AUDIENCE,now=NOW,
            )
            connection=sqlite3.connect(path)
            with self.assertRaisesRegex(sqlite3.DatabaseError,"review_ledger_append_only"):
                connection.execute("UPDATE review_events SET decision='APPROVE_POTENTIAL_FIT'")
            with self.assertRaisesRegex(sqlite3.DatabaseError,"review_ledger_append_only"):
                connection.execute("DELETE FROM review_events")
            connection.close()

    def test_modified_ledger_fails_hash_verification(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"ledger.sqlite3"
            packet=build_human_review_packet(RESULT)
            record_human_review(
                packet,decision="REJECT_POTENTIAL_FIT",
                reviewed_evidence_refs=["ev-a","ev-b"],
                score_fingerprint_value=packet["score_fingerprint"],
                reviewed_at="2026-12-17T11:00:00Z",
                reviewer_assertion=assertion(),database_path=path,
                gateway_secret=SECRET,trusted_issuer=ISSUER,
                expected_audience=AUDIENCE,now=NOW,
            )
            connection=sqlite3.connect(path)
            connection.execute("DROP TRIGGER review_events_no_update")
            connection.execute("UPDATE review_events SET decision='APPROVE_POTENTIAL_FIT'")
            connection.commit()
            connection.close()
            self.assertFalse(verify_review_ledger(path)["valid"])


if __name__ == "__main__":
    unittest.main()
