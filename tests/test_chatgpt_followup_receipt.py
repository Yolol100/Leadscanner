"""Offline, synthetic only; no live dispatch or private data."""
import json
import unittest

from chatgpt_followup_receipt import build_receipt, summary_output_fields


def event(goal=10, with_audits=None):
    if with_audits is None:
        with_audits = goal in (100, 200, 300)
    suffix = "_WITH_AUDITS" if with_audits else ""
    return {"action": "created", "repository": {"full_name": "Yolol100/Leadscanner"},
            "issue": {"number": 1720},
            "comment": {"user": {"login": "Yolol100"},
                        "body": f"LEADS_CHAT_V2:VERIFIED_GOAL_{goal}{suffix}:r-" + "a"*32}}


def environment(goal=10, **overrides):
    eligible = goal in (100, 200, 300)
    return {"GITHUB_EVENT_NAME": "issue_comment", "GITHUB_RUN_ID": "123",
            "GITHUB_SHA": "b"*40, "GITHUB_RUN_ATTEMPT": "1",
            "VERIFIED_BATCH_READY": "true", "VERIFIED_BATCH_GOAL": str(goal),
            "RESULT_EXECUTE": "success", "RESULT_NO_WEBSITE_HINTS": "success",
            "RESULT_TECHNICAL_SEO": "success" if eligible else "skipped",
            "RESULT_UX_BOOKING": "success" if eligible else "skipped",
            "RESULT_PRIVATE_READBACK": "success",
            "PRIVATE_READBACK_STATE": "READY" if eligible else "PARTIAL",
            "PRIVATE_REVIEW_EVIDENCE_GAP": str(0 if eligible else goal),
            "PRIVATE_REVIEW_TECHNICAL_REVIEW": str(goal if eligible else 0),
            "PRIVATE_REVIEW_CONTEXT_REVIEW": "0",
            "PRIVATE_REVIEW_NO_TECHNICAL_NEED_PROVEN": "0",
            "PRIVATE_HINT_STATE": "READY", "PRIVATE_HINT_HINTS": "0",
            "PRIVATE_HINT_SUPPRESSED": "0", "PRIVATE_HINT_READY": "0",
            **overrides}


class NativeHandoffTests(unittest.TestCase):
    def test_small_and_full_goals_report_verified_separately_from_audits(self):
        for goal in (1, 10, 90, 100, 200, 300, 500, 1000):
            receipt = build_receipt(event(goal), environment(goal))
            eligible = goal in (100, 200, 300)
            self.assertEqual(receipt["handoff_state"], "READY" if eligible else "PARTIAL")
            self.assertEqual(receipt["verified_lead_batch"], "COMPLETE")
            self.assertEqual(receipt["seo_applicable"], eligible)
            if not eligible:
                self.assertEqual(receipt["preparation"]["technical_evidence_source"], "NOT_RUN")
                self.assertEqual(receipt["preparation"]["review_workload"]["evidence_gap"], goal)
            self.assertEqual(receipt["next_action"], "READBACK_AND_CONTINUE")
            self.assertEqual(receipt["ux_applicable"], goal in (100,200,300))
            self.assertEqual(receipt["return_to"], "webactueel-workflow")
            self.assertTrue(receipt["private_readback_required"])
            self.assertTrue(receipt["fresh_suppression_required"])
            self.assertFalse(receipt["automatic_chatgpt_wakeup"])
            self.assertFalse(receipt["production_acceptance"])
            for key in ("website_search","google_profile","chatgpt_profile","service_review"):
                self.assertEqual(receipt[key], "NOT_RUN")

    def test_plain_eligible_goals_complete_leads_without_audits(self):
        for goal in (15, 100, 200, 300):
            env = environment(goal, RESULT_TECHNICAL_SEO="skipped", RESULT_UX_BOOKING="skipped",
                              PRIVATE_READBACK_STATE="PARTIAL", PRIVATE_REVIEW_EVIDENCE_GAP=str(goal),
                              PRIVATE_REVIEW_TECHNICAL_REVIEW="0")
            receipt = build_receipt(event(goal, with_audits=False), env)
            self.assertEqual(receipt["verified_lead_batch"], "COMPLETE")
            self.assertFalse(receipt["seo_applicable"])
            self.assertFalse(receipt["ux_applicable"])
            self.assertEqual(receipt["preparation"]["technical_evidence_source"], "NOT_RUN")
            if goal == 15:
                plain = build_receipt(event(goal, with_audits=False), environment(goal))
                self.assertEqual(plain["handoff_state"], "PARTIAL")
                self.assertEqual(plain["preparation"]["technical_evidence_source"], "NOT_RUN")
            else:
                with self.assertRaises(ValueError):
                    build_receipt(event(goal, with_audits=False), environment(goal))

    def test_failed_execute_partial_goal_or_rerun_never_start_research(self):
        for changes in ({"RESULT_EXECUTE":"failure"}, {"RESULT_EXECUTE":"cancelled"},
                        {"RESULT_EXECUTE":"skipped"}, {"VERIFIED_BATCH_READY":"false"},
                        {"VERIFIED_BATCH_READY":""}, {"VERIFIED_BATCH_GOAL":"9"},
                        {"GITHUB_RUN_ATTEMPT":"2"}):
            result = build_receipt(event(), environment(**changes))
            self.assertEqual(result["handoff_state"], "BLOCKED")
            self.assertEqual(result["next_action"], "RECONCILE_EXISTING_RUN")

    def test_partial_no_website_hints_is_valid_but_never_ready(self):
        env = environment(100, RESULT_NO_WEBSITE_HINTS="partial",
                          RESULT_TECHNICAL_SEO="skipped", RESULT_UX_BOOKING="skipped",
                          PRIVATE_READBACK_STATE="PARTIAL",
                          PRIVATE_REVIEW_EVIDENCE_GAP="100",
                          PRIVATE_REVIEW_TECHNICAL_REVIEW="0",
                          PRIVATE_HINT_STATE="PARTIAL", PRIVATE_HINT_HINTS="25",
                          PRIVATE_HINT_SUPPRESSED="0", PRIVATE_HINT_READY="25")
        receipt = build_receipt(event(100, with_audits=False), env)
        self.assertEqual(receipt["verified_lead_batch"], "COMPLETE")
        self.assertEqual(receipt["job_results"]["no_website_hints"], "partial")
        self.assertEqual(receipt["handoff_state"], "PARTIAL")
        self.assertFalse(receipt["production_acceptance"])
        with self.assertRaises(ValueError):
            build_receipt(event(100, with_audits=False),
                          {**env, "RESULT_TECHNICAL_SEO": "partial"})

    def test_optional_specialist_failure_retains_verified_cohort_but_partial(self):
        for changes in ({"RESULT_NO_WEBSITE_HINTS":"failure"},
                        {"RESULT_TECHNICAL_SEO":"cancelled"},
                        {"RESULT_UX_BOOKING":"skipped"}):
            result = build_receipt(event(100), environment(100, **changes))
            self.assertEqual(result["handoff_state"], "PARTIAL")
            self.assertEqual(result["next_action"], "READBACK_AND_CONTINUE")
            self.assertFalse(result["production_acceptance"])

    def test_readback_gate_and_partial_coverage(self):
        for changes in ({"RESULT_PRIVATE_READBACK": "failure"},
                        {"RESULT_PRIVATE_READBACK": "skipped"},
                        {"PRIVATE_READBACK_STATE": ""}):
            self.assertEqual(build_receipt(event(), environment(**changes))["handoff_state"], "BLOCKED")
        self.assertEqual(build_receipt(event(), environment(PRIVATE_READBACK_STATE="PARTIAL"))["handoff_state"], "PARTIAL")

    def test_preparation_summary_is_anonymous_exact_and_bounded(self):
        result = build_receipt(event(100), environment(100))
        self.assertEqual(result["preparation"]["review_workload"]["technical_review"], 100)
        self.assertEqual(result["preparation"]["website_hint_review"]["ready"], 0)
        for changes in (
            {"PRIVATE_REVIEW_EVIDENCE_GAP": ""},
            {"PRIVATE_REVIEW_TECHNICAL_REVIEW": "101"},
            {"PRIVATE_REVIEW_CONTEXT_REVIEW": False},
            {"PRIVATE_REVIEW_CONTEXT_REVIEW": "false"},
            {"PRIVATE_REVIEW_CONTEXT_REVIEW": "0\nsecret=value"},
            {"PRIVATE_REVIEW_CONTEXT_REVIEW": "00"},
            {"PRIVATE_HINT_HINTS": "2", "PRIVATE_HINT_SUPPRESSED": "1", "PRIVATE_HINT_READY": "2"},
            {"PRIVATE_HINT_HINTS": "26", "PRIVATE_HINT_READY": "26"},
            {"PRIVATE_HINT_STATE": "fixture.invalid"},
            {"PRIVATE_HINT_STATE": "BLOCKED"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                build_receipt(event(100), environment(100, **changes))
        partial = build_receipt(event(100), environment(100, PRIVATE_READBACK_STATE="PARTIAL",
                                  PRIVATE_HINT_STATE="BLOCKED", PRIVATE_HINT_HINTS="",
                                  PRIVATE_HINT_SUPPRESSED="", PRIVATE_HINT_READY=""))
        self.assertEqual(partial["handoff_state"], "PARTIAL")
        self.assertEqual(partial["preparation"]["website_hint_review"], {"state":"BLOCKED"})

    def test_scalar_output_roundtrip_and_missing_output_fails_closed(self):
        workload = {"evidence_gap":90, "technical_review":0, "context_review":0,
                    "no_technical_need_proven":0}
        hints = {"state":"READY", "hints":25, "suppressed":0, "ready":25}
        fields = summary_output_fields(workload, hints, 90, "PARTIAL")
        self.assertEqual(len(fields), 9)
        self.assertTrue(all(value.isdecimal() or value in {"PARTIAL", "READY"}
                            for value in fields.values()))
        env = environment(90, **{"PRIVATE_" + k.upper():v for k,v in fields.items()
                                  if k != "state"})
        result = build_receipt(event(90), env)
        self.assertEqual(result["verified_lead_batch"], "COMPLETE")
        self.assertEqual(result["preparation"]["review_workload"], workload)
        self.assertEqual(result["preparation"]["website_hint_review"], hints)
        for key in fields:
            if key == "state":
                continue
            missing = dict(env)
            missing["PRIVATE_" + key.upper()] = ""
            with self.subTest(key=key), self.assertRaises(ValueError):
                build_receipt(event(90), missing)
        for bad in (dict(workload, unexpected="private data"),
                    dict(workload, evidence_gap=True), dict(workload, evidence_gap=91)):
            with self.assertRaises(ValueError):
                summary_output_fields(bad, hints, 90, "PARTIAL")
        with self.assertRaises(ValueError):
            summary_output_fields(workload, dict(hints, name="private data"), 90, "PARTIAL")

    def test_research_only_90_and_eligible_size_without_source_release(self):
        for goal in (90, 100, 200, 300):
            env = environment(goal, RESULT_TECHNICAL_SEO="skipped", RESULT_UX_BOOKING="skipped",
                              PRIVATE_READBACK_STATE="PARTIAL",
                              PRIVATE_REVIEW_EVIDENCE_GAP=str(goal),
                              PRIVATE_REVIEW_TECHNICAL_REVIEW="0")
            result = build_receipt(event(goal), env)
            self.assertEqual(result["verified_lead_batch"], "COMPLETE")
            self.assertEqual(result["handoff_state"], "PARTIAL")
            self.assertEqual(result["preparation"]["technical_evidence_source"], "NOT_RUN")
            env["PRIVATE_REVIEW_EVIDENCE_GAP"] = "0"
            env["PRIVATE_REVIEW_NO_TECHNICAL_NEED_PROVEN"] = str(goal)
            with self.assertRaisesRegex(ValueError, "unperformed_audit_claim"):
                build_receipt(event(goal), env)
        with self.assertRaises(ValueError):
            build_receipt(event(90), environment(90, RESULT_TECHNICAL_SEO="success"))

    def test_bad_source_wrong_owner_and_non_goal_commands_rejected(self):
        for key, value in (("GITHUB_SHA","unsafe"), ("GITHUB_RUN_ID","0"),
                           ("GITHUB_RUN_ATTEMPT","0"), ("RESULT_EXECUTE","unknown"),
                           ("GITHUB_EVENT_NAME","workflow_dispatch")):
            with self.assertRaises(ValueError):
                build_receipt(event(), environment(**{key:value}))
        for e in ({"action":"created"}, event(1001)):
            with self.assertRaises(ValueError):
                build_receipt(e, environment())
        e = event()
        e["comment"]["user"]["login"] = "other"
        with self.assertRaises(ValueError):
            build_receipt(e, environment())
        e = event()
        e["comment"]["body"] = "LEADS_CHAT_V1:CHECK"
        with self.assertRaises(ValueError):
            build_receipt(e, environment())

    def test_opaque_output_no_event_body_or_private_data(self):
        e = event()
        e["irrelevant"] = "fictional secret contact@example.invalid"
        result = build_receipt(e, environment())
        raw = json.dumps(result)
        self.assertNotIn(e["comment"]["body"], raw)
        self.assertNotIn(e["irrelevant"], raw)
        self.assertEqual(result["external_provider_calls"], 0)
