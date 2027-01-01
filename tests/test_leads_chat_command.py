"""No-network regression tests for ChatGPT on-demand Leadscanner commands."""
import copy
import json
import unittest
from unittest.mock import patch

import leads_chat_command as command


def event(mode="CHECK"):
    return {
        "action": "created",
        "repository": {"full_name": "Yolol100/Leadscanner"},
        "issue": {"number": 1720},
        "comment": {"user": {"login": "Yolol100"},
                    "body": "LEADS_CHAT_V1:" + mode},
    }


REQUEST_ID = "r-" + "a" * 32
ALT_ID = "r-" + "b" * 32


def versioned_event(mode="HINTS_10", request_id=REQUEST_ID, *, comment_id=500):
    result = event(mode)
    result["comment"]["id"] = comment_id
    result["comment"]["body"] = f"LEADS_CHAT_V2:{mode}:{request_id}"
    return result


def history_row(event):
    return copy.deepcopy(event["comment"])


class ChatCommandTests(unittest.TestCase):
    def test_distinct_owner_evidence_requests_are_not_discarded_by_queue(self):
        from pathlib import Path
        workflow = (Path(__file__).resolve().parents[1]
                    / ".github/workflows/leads-chat-command.yml").read_text()
        self.assertIn("'leads-chat-command' || format('lead-ignored-{0}', github.run_id)", workflow)
        self.assertIn("cancel-in-progress: false", workflow)
        self.assertIn("queue: max", workflow)
        self.assertIn("github.event.comment.user.login == 'Yolol100'", workflow)

    def test_exact_read_only_checks_use_light_dependencies(self):
        from pathlib import Path
        workflow = (Path(__file__).resolve().parents[1]
                    / ".github/workflows/leads-chat-command.yml").read_text()
        # A V2 request, suffix, or malformed body must get all research deps.
        self.assertEqual(workflow.count(
            "CHECK_ONLY: ${{ github.event.comment.body == 'LEADS_CHAT_V1:CHECK' }}"), 1)
        self.assertIn('CANARY_ONLY: ${{ github.event.comment.body == \'LEADS_CHAT_V1:CHECK_SPECIALISTS\' }}', workflow)
        self.assertIn('if [ "$CHECK_ONLY" = "true" ] || [ "$CANARY_ONLY" = "true" ]; then', workflow)
        self.assertIn("python3 -m pip install -r requirements-evidence.txt", workflow)
        self.assertIn("else\n            python3 -m pip install -r requirements.txt", workflow)
        self.assertNotIn("contains(github.event.comment.body", workflow)

    def test_retired_standalone_mode_cannot_execute(self):
        for payload in (event("NO_WEBSITE_HINTS_25"),
                        versioned_event("NO_WEBSITE_HINTS_25")):
            with self.assertRaises(ValueError):
                command.validate(payload)
        with patch.object(command.subprocess, "run") as run:
            with self.assertRaises(ValueError):
                command.execute("NO_WEBSITE_HINTS_25")
            run.assert_not_called()

    def test_read_only_legacy_modes_accepted(self):
        for mode in sorted(command.MODES - command.REQUIRES_ID):
            with self.subTest(mode=mode):
                self.assertEqual(command.validate(event(mode)), mode)

    def test_website_hint_canary_requires_owner_versioned_command(self):
        payload = versioned_event("NO_WEBSITE_HINTS_CANARY")
        self.assertEqual(command.validate(payload), "NO_WEBSITE_HINTS_CANARY")
        self.assertIn("NO_WEBSITE_HINTS_CANARY", command.REQUIRES_ID)
        self.assertIn("NO_WEBSITE_HINTS_CANARY", command.MODES)
        with self.assertRaises(ValueError):
            command.validate(event("NO_WEBSITE_HINTS_CANARY"))

    def test_website_hint_diagnostic_is_owner_only_v2(self):
        payload = versioned_event("NO_WEBSITE_HINTS_DIAGNOSTIC")
        self.assertEqual(command.validate(payload), "NO_WEBSITE_HINTS_DIAGNOSTIC")
        self.assertIn("NO_WEBSITE_HINTS_DIAGNOSTIC", command.REQUIRES_ID)
        self.assertIn("NO_WEBSITE_HINTS_DIAGNOSTIC", command.MODES)

    def test_write_modes_require_opaque_versioned_ids(self):
        for mode in sorted(command.REQUIRES_ID):
            with self.subTest(mode=mode):
                with self.assertRaisesRegex(ValueError, "request_id_required"):
                    command.validate(event(mode))
                current = event()
                current["comment"]["body"] = "LEADS_CHAT_V2:" + mode + ":" + REQUEST_ID
                self.assertEqual(command.validate(current), mode)

    def test_reject_foreign_actor_issue_repo_and_pr(self):
        cases = [
            ("comment", "user", {"login": "untrusted"}),
            ("issue", "number", 1659),
            ("issue", "pull_request", {"url": "some-pr"}),
            ("repository", "full_name", "other/repository"),
        ]
        for top, field, value in cases:
            with self.subTest(case=field):
                changed = copy.deepcopy(event())
                changed[top][field] = value
                with self.assertRaises(ValueError):
                    command.validate(changed)

    def test_reject_non_create_and_wrong_event(self):
        changed = event()
        changed["action"] = "edited"
        with self.assertRaises(ValueError):
            command.validate(changed)
        with self.assertRaises(ValueError):
            command.validate(event(), event_name="push")

    def test_reject_malformed_untrusted_command(self):
        for value in [
            "LEADS_CHAT_V1:EVIDENCE\nrun: malicious",
            "LEADS_CHAT_V1:EVIDENCE;echo malicious",
            "LEADS_CHAT_V1:EVIDENCE ",
            "LEADS_CHAT_V1:SMTP",
            "LEADS_CHAT_V1:FILL_999",
            "LEADS_DRAFT_ONLY:fake",
        ]:
            with self.subTest(value=value):
                changed = event()
                changed["comment"]["body"] = value
                with self.assertRaises(ValueError):
                    command.validate(changed)

    def test_preflight_only_reads_private_suppression(self):
        with patch("registry_readonly.load_discovery_suppressions", return_value=[1, 2]) as read, \
             patch.object(command.subprocess, "run") as run:
            command.execute("CHECK")
        read.assert_called_once()
        run.assert_not_called()

    def test_preflight_fails_closed_on_incomplete_register(self):
        with patch("registry_readonly.load_discovery_suppressions", return_value=[1]):
            with self.assertRaises(RuntimeError):
                command.execute("CHECK")

    def test_check_fails_closed_if_any_discovery_suppression_source_is_missing(self):
        for reason in ("historical_v2_incomplete", "lead_history_headers_invalid",
                       "draft_queue_registry_headers_invalid"):
            with self.subTest(reason=reason):
                with patch("registry_readonly.load_discovery_suppressions",
                           side_effect=RuntimeError(reason)) as loader, \
                     patch.object(command.subprocess, "run") as run:
                    with self.assertRaises(RuntimeError):
                        command.execute("CHECK")
                loader.assert_called_once()
                run.assert_not_called()

    def test_legacy_mailbox_audit_is_rejected_without_execution(self):
        with patch.object(command.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "mode_not_allowlisted"):
                command.execute("DRAFTS_AUDIT")
            with self.assertRaisesRegex(ValueError, "command_not_allowlisted"):
                command.validate(event("DRAFTS_AUDIT"))
            run.assert_not_called()

    def test_evidence_always_forces_approved_no_mail(self):
        with patch.object(command.subprocess, "run") as run:
            command.execute("EVIDENCE")
        args = run.call_args.args[0]
        self.assertEqual(args[1:],
            ["scripts/fast_website_evidence.py",
             "--source", "Approved", "--batch", "1", "--force"])
        self.assertTrue(run.call_args.kwargs["check"])

    def test_discovery_is_bounded_private_handoff_only(self):
        for mode, max_count in [("HINTS_10", "10"), ("HINTS_30", "30"),
                                ("HINTS_50", "50"), ("HINTS_100", "100")]:
            with self.subTest(mode=mode), patch.object(command.subprocess, "run") as run:
                command.execute(mode)
                args = run.call_args.args[0]
                self.assertEqual(args[1], "scripts/new_leads.py")
                self.assertIn(max_count, args)
                self.assertIn("--private-handoff", args)
                self.assertIn("--summary-only", args)
                self.assertNotIn("--send", args)

    def test_historical_review_evidence_is_bounded_private_and_never_sends(self):
        for index in range(1, 6):
            mode = "REVIEW_EVIDENCE_" + str(index)
            with self.subTest(index=index), patch.object(command.subprocess, "run") as run:
                command.execute(mode)
                args = run.call_args.args[0]
                self.assertEqual(args[1:], [
                    "scripts/fast_website_evidence.py",
                    "--source", "Review450", "--batch", str(index),
                ])
                self.assertTrue(run.call_args.kwargs["check"])
                self.assertNotIn("--install", args)
        for disallowed in ("REVIEW_EVIDENCE_0", "REVIEW_EVIDENCE_6"):
            with self.assertRaises(ValueError):
                command.execute(disallowed)


    def test_second_pass_owner_mode_is_bounded(self):
        self.assertIn(command.SECOND_PASS_MODE, command.MODES)
        self.assertIn(command.SECOND_PASS_MODE, command.REQUIRES_ID)
        with patch.object(command.subprocess, "run") as run:
            command.execute(command.SECOND_PASS_MODE)
        self.assertEqual(run.call_args.args[0][1:], [
            "scripts/fast_website_evidence.py", "--source", "LeadHistorySecondPass500"])

    def test_first_500_leadhistory_evidence_is_owner_only_and_fixed_scope(self):
        mode = "EVIDENCE_NEEDS_MANUAL_500"
        self.assertIn(mode, command.MODES)
        self.assertIn(mode, command.REQUIRES_ID)
        self.assertEqual(command.validate(versioned_event(mode)), mode)
        with self.assertRaisesRegex(ValueError, "request_id_required"):
            command.validate(event(mode))
        with patch.object(command.subprocess, "run") as run:
            command.execute(mode)
        self.assertEqual(run.call_args.args[0][1:], [
            "scripts/fast_website_evidence.py",
            "--source", "LeadHistoryNeedsManual500"])
        self.assertTrue(run.call_args.kwargs["check"])
        self.assertNotIn("--send", run.call_args.args[0])

    def test_historical_review_evidence_needs_exact_owner_and_request_id(self):
        for index in range(1, 6):
            mode = "REVIEW_EVIDENCE_" + str(index)
            self.assertIn(mode, command.REQUIRES_ID)
            with self.assertRaisesRegex(ValueError, "request_id_required"):
                command.validate(event(mode))
            self.assertEqual(command.validate(versioned_event(mode)), mode)

    def test_extra_fifty_uses_only_fixed_regions_and_exact_campaign_goal(self):
        self.assertEqual(set(command.EXTRA_VERIFIED), {
            "VERIFIED_EXTRA_50", "VERIFIED_EXTRA_50_ALT"})
        for mode, region in command.EXTRA_VERIFIED.items():
            with self.subTest(mode=mode):
                self.assertIn(mode, command.REQUIRES_ID)
                self.assertEqual(command.validate(versioned_event(mode)), mode)
                with self.assertRaisesRegex(ValueError, "request_id_required"):
                    command.validate(event(mode))
                with patch.dict("os.environ", {"REGION": "untrusted",
                                             "LEAD_CAMPAIGN_GOAL": "9999"}), \
                     patch.object(command.subprocess, "run") as run:
                    command.execute(mode)
                args = run.call_args.args[0]
                self.assertEqual(args[1:], ["scripts/verified_fill.py"])
                self.assertTrue(run.call_args.kwargs["check"])
                env = run.call_args.kwargs["env"]
                self.assertEqual(env["REGION"], region)
                self.assertEqual(env["LEAD_CAMPAIGN_GOAL"], "500")
                self.assertEqual(env["LEAD_CAMPAIGN_SINCE_UTC"],
                                 "2026-11-11T12:42:00+00:00")
                self.assertEqual(env["KEYWORDS"], "vakbedrijven")
                self.assertEqual(env["RADIUS"], "30")
                self.assertNotIn("--send", args)

    def test_region_verified_mode_is_owner_only_and_has_bounded_safe_environment(self):
        self.assertEqual(len(command.REGIONAL_VERIFIED), 24)
        self.assertEqual(len(set(command.REGIONAL_VERIFIED.values())), 24)
        for mode, city in command.REGIONAL_VERIFIED.items():
            with self.subTest(mode=mode):
                self.assertIn(mode, command.REQUIRES_ID)
                self.assertEqual(command.validate(versioned_event(mode)), mode)
                with self.assertRaisesRegex(ValueError, "request_id_required"):
                    command.validate(event(mode))
                with patch.dict("os.environ", {"REGION": "untrusted",
                                                 "KEYWORDS": "unexpected",
                                                 "RADIUS": "1000"}), \
                     patch.object(command.subprocess, "run") as run:
                    command.execute(mode)
                args = run.call_args.args[0]
                self.assertEqual(args[1:], ["scripts/verified_fill.py"])
                self.assertTrue(run.call_args.kwargs["check"])
                env = run.call_args.kwargs["env"]
                self.assertEqual(env["REGION"], city)
                self.assertEqual(env["KEYWORDS"], "vakbedrijven")
                self.assertEqual(env["RADIUS"], "30")
                self.assertEqual(env["LEAD_CAMPAIGN_SINCE_UTC"],
                                 "2026-11-11T12:42:00+00:00")
                self.assertEqual(env["LEAD_CAMPAIGN_GOAL"], "450")
                self.assertNotIn("--send", args)

    def test_exact_goal_request_requires_v2_owner_and_safe_count(self):
        for amount in (1, 50, 450, 1000):
            mode = f"VERIFIED_GOAL_{amount}"
            event_data = versioned_event(mode)
            event_data["comment"]["created_at"] = "2026-11-12T10:00:00Z"
            self.assertEqual(command.validate(event_data), mode)
            with self.assertRaises(ValueError):
                command.validate(event(mode))  # No V1 writes.
            with patch.object(command.subprocess, "run") as runner:
                command.execute(mode, event=event_data)
            args = runner.call_args.args[0]
            self.assertEqual(args[1:], ["scripts/verified_fill.py"])
            self.assertTrue(runner.call_args.kwargs["check"])
            environ = runner.call_args.kwargs["env"]
            self.assertEqual(environ["KEYWORDS"], "webshop,online dienst,restaurant,bakkerij,slagerij,bloemist,meubelwinkel,fietswinkel")
            self.assertEqual(environ["LEAD_AUTO_TARGET"], "1")
            self.assertEqual(environ["LEAD_CAMPAIGN_GOAL"], str(amount))
            self.assertEqual(environ["LEAD_CAMPAIGN_SINCE_UTC"],
                             "2026-11-12T10:00:00+00:00")
            self.assertNotIn("--send", args)
        for mode in ("VERIFIED_GOAL_0", "VERIFIED_GOAL_1001",
                     "VERIFIED_GOAL_0450", "VERIFIED_GOAL_450;sh"):
            with self.assertRaises(ValueError):
                command.validate(versioned_event(mode))

    def test_specialists_require_explicit_bounded_owner_command(self):
        for goal in (100, 200, 300):
            for suffix, expected in (("", "0"), ("_WITH_AUDITS", "1")):
                mode = f"VERIFIED_GOAL_{goal}{suffix}"
                request = versioned_event(mode)
                request["comment"]["created_at"] = "2026-11-12T10:00:00Z"
                self.assertEqual(command.validate(request), mode)
                self.assertEqual(command.requested_goal(mode), goal)
                with patch.dict("os.environ", {"LEAD_SPECIALISTS_REQUESTED": "1"}), \
                     patch.object(command.subprocess, "run") as runner:
                    command.execute(mode, event=request)
                self.assertEqual(runner.call_args.kwargs["env"]["LEAD_SPECIALISTS_REQUESTED"], expected)
        for goal in (1, 90, 301, 1000):
            with self.assertRaises(ValueError):
                command.validate(versioned_event(f"VERIFIED_GOAL_{goal}_WITH_AUDITS"))

    def test_existing_audit_is_owner_only_and_never_discovery(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        for goal in (15, 100, 200, 300):
            mode = f"AUDIT_EXISTING_1234567_{goal}"
            request = versioned_event(mode)
            self.assertEqual(command.existing_audit_scope(command.validate(request)),
                             ("1234567", goal))
        with self.assertRaises(ValueError):
            command.validate(event(mode))
        for bad in ("AUDIT_EXISTING_0_100", "AUDIT_EXISTING_123_10",
                    "AUDIT_EXISTING_123_14", "AUDIT_EXISTING_123_16",
                    "AUDIT_EXISTING_123_100_extra"):
            with self.assertRaises(ValueError):
                command.validate(versioned_event(bad))
        mode = "AUDIT_EXISTING_1234567_100"
        request = versioned_event(mode)
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            with patch.dict("os.environ", {"GITHUB_OUTPUT":str(output), "GITHUB_EVENT_NAME":"issue_comment",
                                           "GITHUB_RUN_ID":"99999", "GITHUB_RUN_ATTEMPT":"1"}), \
                 patch.object(command.subprocess, "run") as runner:
                command.execute(mode, event=request)
                runner.assert_not_called()
                self.assertEqual(output.read_text().splitlines(), ["existing_audit_ready=true",
                    "existing_audit_source_run=1234567", "existing_audit_goal=100"])
                with patch.dict("os.environ", {"GITHUB_RUN_ATTEMPT":"2"}):
                    with self.assertRaises(RuntimeError):
                        command.execute(mode, event=request)
                with patch.dict("os.environ", {"GITHUB_RUN_ID":"1234567"}):
                    with self.assertRaises(RuntimeError):
                        command.execute(mode, event=request)
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/leads-chat-command.yml").read_text()
        dispatch = workflow.split("      - name: Authorize existing cohort audit dispatch",1)[1].split("      - name: Execute one owner",1)[0]
        self.assertNotIn("SERVICE_ACCOUNT", dispatch)
        for name, dependency in (("existing-technical-seo", "technical"),
                                 ("existing-ux-booking", "ux")):
            job = workflow.split("\n  "+name+":",1)[1].split("\n  existing-",1)[0]
            self.assertIn("uses: ./.github/workflows/lead-specialist.yml", job)
            self.assertIn("specialist: " + dependency, job)
            self.assertIn("seo_source_ref: 12d9374f09e1f20a4e7d6df23a05a976fe6faf00", job)
            self.assertIn("needs.execute.outputs.existing_audit_ready == 'true'",job)
            self.assertIn("github.run_attempt == '1'",job)
            self.assertIn('"15","100","200","300"', job)

    def test_exact_goal_needs_trusted_event_time(self):
        for value in ("", "not-a-date", "9999-01-01T00:00:00Z"):
            request = versioned_event("VERIFIED_GOAL_450")
            request["comment"]["created_at"] = value
            with patch.object(command.subprocess, "run") as runner:
                with self.assertRaises(ValueError):
                    command.execute("VERIFIED_GOAL_450", event=request)
                runner.assert_not_called()

    def test_unknown_region_mode_never_runs(self):
        for raw in ("VERIFIED_REGION_00", "VERIFIED_REGION_25",
                    "VERIFIED_REGION_01;echo unsafe", "VERIFIED_REGION_ROTTERDAM"):
            with self.subTest(raw=raw), \
                 patch.object(command.subprocess, "run") as run:
                with self.assertRaises(ValueError):
                    command.execute(raw)
                with self.assertRaises(ValueError):
                    command.validate(versioned_event(raw))
                run.assert_not_called()

    def test_verified_discovery_has_no_mail_sender(self):
        with patch.object(command.subprocess, "run") as run:
            command.execute("VERIFIED_100")
        self.assertEqual(run.call_args.args[0][1:], ["scripts/verified_fill.py"])

    def test_execute_invalid_mode_fails_before_subprocess(self):
        with patch.object(command.subprocess, "run") as run:
            with self.assertRaises(ValueError):
                command.execute("EMAIL_ALL")
            run.assert_not_called()

    def test_versioned_command_schema_fails_closed(self):
        invalid = (
            "LEADS_CHAT_V2:HINTS_10",
            "LEADS_CHAT_V2:HINTS_10:r-" + "G" * 32,
            "LEADS_CHAT_V2:HINTS_10:r-" + "a" * 31,
            "LEADS_CHAT_V2:HINTS_10:" + REQUEST_ID + ":extra",
            "LEADS_CHAT_V2:CHECK:" + REQUEST_ID,
            "LEADS_CHAT_V2:HINTS_10:" + REQUEST_ID + "\\nsecret",
            "LEADS_CHAT_V2:SMTP:" + REQUEST_ID,
        )
        for raw in invalid:
            with self.subTest(raw=raw):
                test = versioned_event()
                test["comment"]["body"] = raw
                with self.assertRaises(ValueError):
                    command.validate(test)

    def test_identical_prior_request_is_noop(self):
        first = versioned_event(comment_id=100)
        retry = versioned_event(comment_id=101)
        self.assertFalse(command.authorize_once(retry, [
            history_row(first), history_row(retry)
        ]))

    def test_first_request_runs_and_later_independent_request_runs(self):
        first = versioned_event(comment_id=100)
        independent = versioned_event(request_id=ALT_ID, comment_id=101)
        data = [history_row(first), history_row(independent)]
        self.assertTrue(command.authorize_once(first, data))
        self.assertTrue(command.authorize_once(independent, data))

    def test_conflicting_reused_id_fails_closed(self):
        first = versioned_event("HINTS_10", comment_id=100)
        changed = versioned_event("HINTS_30", comment_id=101)
        with self.assertRaisesRegex(RuntimeError, "request_id_conflict"):
            command.authorize_once(changed, [history_row(first), history_row(changed)])

    def test_missing_comment_or_changed_immutable_history_blocks(self):
        current = versioned_event()
        with self.assertRaisesRegex(RuntimeError, "history_current_missing"):
            command.authorize_once(current, [])
        bad = history_row(current)
        bad["body"] = "LEADS_CHAT_V2:HINTS_30:" + REQUEST_ID
        with self.assertRaisesRegex(RuntimeError, "history_current_missing"):
            command.authorize_once(current, [bad])

    def test_github_rerun_never_discover_again(self):
        current = versioned_event()
        self.assertFalse(command.authorize_once(current, [history_row(current)], attempt=2))

    def test_missing_private_github_history_token_blocks(self):
        with patch.dict("os.environ", {"GITHUB_TOKEN": ""}):
            with self.assertRaisesRegex(RuntimeError, "history_token_missing"):
                command.list_issue_comments()

    def test_main_retires_old_discovery_modes_without_history_or_execution(self):
        for mode in sorted(command.RETIRED_SEARCH_MODES):
            with self.subTest(mode=mode), patch.dict("os.environ", {
                    "GITHUB_EVENT_PATH": "/fixture", "GITHUB_EVENT_NAME": "issue_comment",
                    "GITHUB_RUN_ATTEMPT": "1"}), patch("pathlib.Path.read_text",
                    return_value=json.dumps(versioned_event(mode))), \
                 patch.object(command, "list_issue_comments") as history, \
                 patch.object(command, "execute") as executor:
                self.assertEqual(command.main(), 1)
                history.assert_not_called()
                executor.assert_not_called()

    def test_main_duplicate_and_rerun_skip_without_any_subprocess(self):
        current = versioned_event("VERIFIED_GOAL_10")
        previous = versioned_event("VERIFIED_GOAL_10", comment_id=100)
        with patch.dict("os.environ", {
                "GITHUB_EVENT_PATH": "/no-file-reads-in-test",
                "GITHUB_EVENT_NAME": "issue_comment",
                "GITHUB_RUN_ATTEMPT": "1",
            }), patch("pathlib.Path.read_text", return_value=json.dumps(current)), \
             patch.object(command, "list_issue_comments",
                          return_value=[history_row(previous), history_row(current)]), \
             patch.object(command, "execute") as executor:
            self.assertEqual(command.main(), 0)
            executor.assert_not_called()
        with patch.dict("os.environ", {
                "GITHUB_EVENT_PATH": "/no-file-reads-in-test",
                "GITHUB_EVENT_NAME": "issue_comment",
                "GITHUB_RUN_ATTEMPT": "2",
            }), patch("pathlib.Path.read_text", return_value=json.dumps(current)), \
             patch.object(command, "list_issue_comments") as history, \
             patch.object(command, "execute") as executor:
            self.assertEqual(command.main(), 0)
            executor.assert_not_called()
            history.assert_not_called()

    def test_list_history_only_reads_github_rest_without_writes(self):
        current = versioned_event()
        response = unittest.mock.MagicMock()
        response.status = 200
        response.read.return_value = json.dumps([history_row(current)]).encode("utf-8")
        handle = unittest.mock.MagicMock()
        handle.__enter__.return_value = response
        with patch.dict("os.environ", {"GITHUB_TOKEN": "synthetic-test-token"}), \
             patch("urllib.request.urlopen", return_value=handle) as opener:
            entries = command.list_issue_comments()
        self.assertEqual(len(entries), 1)
        opener.assert_called_once()
        self.assertEqual(opener.call_args.kwargs["timeout"], 20)
        self.assertIn("/issues/1720/comments", opener.call_args.args[0].full_url)

    def test_github_api_failure_does_not_start_scan(self):
        with patch.dict("os.environ", {"GITHUB_TOKEN": "synthetic-test-token"}), \
             patch("urllib.request.urlopen", side_effect=OSError("not available")):
            with self.assertRaisesRegex(RuntimeError, "history_unavailable"):
                command.list_issue_comments()


    def test_send_is_an_owner_only_v2_command_with_request_id(self):
        self.assertIn("SEND", command.MODES)
        self.assertIn("SEND", command.REQUIRES_ID)
        with self.assertRaisesRegex(ValueError, "request_id_required"):
            command.validate(event("SEND"))
        self.assertEqual(command.validate(versioned_event("SEND")), "SEND")

    def test_send_mode_calls_only_the_blocked_no_transport_policy(self):
        payload = versioned_event("SEND")
        with patch("outreach_send.run_for_owner",
                   return_value={"state": "blocked", "reason": "send_disabled", "sent": 0}) as run:
            command.execute("SEND", event=payload)
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], payload)
        self.assertEqual(run.call_args.kwargs["send_enabled"], "false")

if __name__ == "__main__":
    unittest.main()
