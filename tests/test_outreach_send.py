"""No-network tests for the owner-gated SEND policy engine."""
import unittest
from datetime import datetime, timedelta, timezone

import outreach_send as send

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)


def ready_row(index, variant="A"):
    return {
        "draft_id": f"draft-{index:032x}",
        "email": f"company{index}@example.test",
        "variant": variant,
        "legal_basis": "published_commercial_address",
        "legal_basis_evidence": "https://example.test/contact",
        "address_purpose": "commercial_messages",
        "purpose_evidence": "https://example.test/acquisitie",
        "optout_mechanism_ready": True,
    }


class SendSwitchTests(unittest.TestCase):
    def test_switch_defaults_off_and_requires_literal_true(self):
        self.assertFalse(send.send_switch_enabled(None))
        self.assertFalse(send.send_switch_enabled("yes"))
        self.assertFalse(send.send_switch_enabled("1"))
        self.assertTrue(send.send_switch_enabled("true"))
        self.assertTrue(send.send_switch_enabled(" TRUE "))

    def test_owner_command_never_sends_without_transport_even_if_switch_on(self):
        event = {
            "action": "created",
            "repository": {"full_name": "Yolol100/Leadscanner"},
            "issue": {"number": 1720},
            "comment": {
                "user": {"login": "Yolol100"},
                "body": "LEADS_CHAT_V2:SEND:r-" + "a" * 32,
            },
        }
        self.assertEqual(
            send.run_for_owner(event, send_enabled="false"),
            {"state": "blocked", "reason": "send_disabled", "sent": 0},
        )
        self.assertEqual(
            send.run_for_owner(event, send_enabled="true"),
            {"state": "blocked", "reason": "transport_unconfigured", "sent": 0},
        )

    def test_owner_command_rejects_wrong_actor_issue_or_command(self):
        event = {
            "action": "created",
            "repository": {"full_name": "Yolol100/Leadscanner"},
            "issue": {"number": 1720},
            "comment": {
                "user": {"login": "Yolol100"},
                "body": "LEADS_CHAT_V2:SEND:r-" + "a" * 32,
            },
        }
        for key, field, value in (
            ("comment", "user", {"login": "other"}),
            ("issue", "number", 1659),
            ("comment", "body", "LEADS_CHAT_V2:SEND"),
        ):
            candidate = {
                "action": event["action"],
                "repository": dict(event["repository"]),
                "issue": dict(event["issue"]),
                "comment": {
                    "user": dict(event["comment"]["user"]),
                    "body": event["comment"]["body"],
                },
            }
            candidate[key][field] = value
            with self.assertRaisesRegex(RuntimeError, "send_command_unauthorized"):
                send.run_for_owner(candidate, send_enabled="true")


class BatchLimitTests(unittest.TestCase):
    def test_initial_batch_never_exceeds_450_per_day(self):
        drafts = [ready_row(i, "A" if i % 2 else "B") for i in range(500)]
        prior = [
            {"status": "sent", "sent_at": NOW.isoformat(), "draft_id": f"old-{i}"}
            for i in range(25)
        ]
        planned = send.plan_initial_batch(drafts, prior, NOW)
        self.assertEqual(len(planned), 425)
        self.assertLessEqual(len(planned) + 25, 450)

    def test_daily_cap_counts_initial_and_followup_sends_together(self):
        drafts = [ready_row(i) for i in range(500)]
        prior = [
            {"status": "sent", "sent_at": NOW.isoformat(),
             "draft_id": f"old-{i}", "step": "followup"}
            for i in range(450)
        ]
        self.assertEqual(send.plan_initial_batch(drafts, prior, NOW), [])

    def test_unknown_variant_or_missing_legal_basis_fails_closed(self):
        rows = [
            ready_row(1),
            {**ready_row(2), "variant": ""},
            {**ready_row(3), "legal_basis": ""},
        ]
        self.assertEqual(
            [row["draft_id"] for row in send.plan_initial_batch(rows, [], NOW)],
            [ready_row(1)["draft_id"]],
        )


class FollowupTests(unittest.TestCase):
    def _initial(self, sent_at=None, **overrides):
        row = {
            **ready_row(1, "B"),
            "status": "sent",
            "step": "initial",
            "sent_at": (sent_at or NOW - timedelta(days=4)).isoformat(),
            "thread_id": "thread-123",
            "message_id": "<message-123@example.test>",
        }
        row.update(overrides)
        return row

    def test_followup_is_not_due_before_96_hours_and_due_on_day_four(self):
        initial = self._initial()
        templates = {"A": "Follow-up A", "B": "Follow-up B"}
        self.assertEqual(send.plan_followups(
            [initial], [], [], NOW - timedelta(seconds=1), templates), [])
        due = send.plan_followups([initial], [], [], NOW, templates)
        self.assertEqual(len(due), 1)
        self.assertEqual(due[0]["body"], "Follow-up B")
        self.assertEqual(due[0]["thread_id"], "thread-123")
        self.assertEqual(due[0]["in_reply_to"], "<message-123@example.test>")

    def test_any_reply_stops_followup_and_no_or_stop_adds_stoplist(self):
        initial = self._initial()
        templates = {"A": "Follow-up A", "B": "Follow-up B"}
        replies = [{"email": initial["email"], "body": "Dank je, ontvangen."}]
        self.assertEqual(send.plan_followups(
            [initial], [], replies, NOW, templates), [])
        stoplist = send.build_stoplist([
            {"email": initial["email"], "body": "Nee, bedankt."},
            {"email": "stop@example.test", "body": "Stop alstublieft."},
        ])
        self.assertEqual(stoplist, {initial["email"], "stop@example.test"})
        self.assertEqual(send.plan_followups(
            [initial], [], [], NOW, templates, stoplist=stoplist), [])

    def test_bounce_also_blocks_followup(self):
        initial = self._initial()
        templates = {"A": "Follow-up A", "B": "Follow-up B"}
        self.assertEqual(send.plan_followups(
            [initial], [], [], NOW, templates,
            bounces=[{"email": initial["email"]}]), [])

    def test_followup_requires_variant_specific_template_text(self):
        with self.assertRaisesRegex(RuntimeError, "followup_templates_missing"):
            send.plan_followups([self._initial()], [], [], NOW, {"A": "A"})


class ReportingTests(unittest.TestCase):
    def test_variant_counters_count_provider_sends_and_replies(self):
        events = [
            {"variant": "A", "kind": "initial_sent", "status": "sent"},
            {"variant": "A", "kind": "reply_received", "status": "received"},
            {"variant": "B", "kind": "initial_sent", "status": "sent"},
            {"variant": "B", "kind": "followup_sent", "status": "sent"},
            {"variant": "B", "kind": "reply", "status": "received"},
        ]
        self.assertEqual(send.variant_counters(events), {
            "A": {"sent": 1, "replies": 1},
            "B": {"sent": 2, "replies": 1},
        })

    def test_real_template_does_not_claim_missing_ab_followup_copy(self):
        from pathlib import Path
        template = Path(__file__).resolve().parents[1] / "templates" / "definitief-sjabloon.md"
        with self.assertRaisesRegex(RuntimeError, "followup_templates_missing"):
            send.load_followup_templates(template)


if __name__ == "__main__":
    unittest.main()
