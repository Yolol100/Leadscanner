"""Local fake SMTP/IMAP server tests; no external network or mail is used."""
import email
import email.policy
import socketserver
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

import outreach_transport as transport


class FakeSMTPHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 fake-smtp ESMTP ready\r\n")
        data_mode = False
        self.server.messages = getattr(self.server, "messages", [])
        while True:
            line = self.rfile.readline()
            if not line:
                return
            command = line.decode("utf-8", "replace").rstrip("\r\n")
            upper = command.upper()
            if data_mode:
                if command == ".":
                    self.server.messages.append("\n".join(self.server.data_lines))
                    self.server.data_lines = []
                    data_mode = False
                    self.wfile.write(b"250 queued\r\n")
                else:
                    self.server.data_lines.append(command)
                continue
            if upper.startswith("EHLO") or upper.startswith("HELO"):
                self.wfile.write(b"250-fake-smtp\r\n250 AUTH PLAIN LOGIN\r\n")
            elif upper.startswith("AUTH"):
                self.wfile.write(b"235 authenticated\r\n")
            elif upper.startswith("MAIL FROM"):
                self.wfile.write(b"250 sender ok\r\n")
            elif upper.startswith("RCPT TO"):
                self.wfile.write(b"250 recipient ok\r\n")
            elif upper == "DATA":
                data_mode = True
                self.server.data_lines = []
                self.wfile.write(b"354 end with dot\r\n")
            elif upper == "QUIT":
                self.wfile.write(b"221 bye\r\n")
                return
            else:
                self.wfile.write(b"250 ok\r\n")


class FakeIMAPHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"* OK fake-imap ready\r\n")
        while True:
            line = self.rfile.readline()
            if not line:
                return
            command = line.decode("utf-8", "replace").rstrip("\r\n")
            parts = command.split(" ", 2)
            tag = parts[0]
            verb = parts[1].upper() if len(parts) > 1 else ""
            if verb == "CAPABILITY":
                self.wfile.write(b"* CAPABILITY IMAP4rev1 AUTH=PLAIN\r\n")
                self.wfile.write((tag + " OK capability complete\r\n").encode())
            elif verb == "LOGIN":
                self.wfile.write((tag + " OK login complete\r\n").encode())
            elif verb == "SELECT":
                self.wfile.write(b"* 1 EXISTS\r\n")
                self.wfile.write((tag + " OK [READ-WRITE] selected\r\n").encode())
            elif verb == "SEARCH":
                self.wfile.write(b"* SEARCH 1\r\n")
                self.wfile.write((tag + " OK search complete\r\n").encode())
            elif verb == "FETCH":
                raw = self.server.message
                self.wfile.write(b"* 1 FETCH (RFC822 {" + str(len(raw)).encode() + b"}\r\n")
                self.wfile.write(raw + b")\r\n")
                self.wfile.write((tag + " OK fetch complete\r\n").encode())
            elif verb == "STORE":
                self.wfile.write((tag + " OK stored\r\n").encode())
            elif verb == "LOGOUT":
                self.wfile.write(b"* BYE logout\r\n")
                self.wfile.write((tag + " OK logout complete\r\n").encode())
                return
            else:
                self.wfile.write((tag + " BAD unsupported\r\n").encode())


class LocalServer:
    def __init__(self, server_class, handler, payload=None):
        self.server = server_class(("127.0.0.1", 0), handler)
        if payload is not None:
            self.server.message = payload
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self.server.server_address[1], self.server

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class RegisterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = transport.SendRegister(Path(self.temp.name) / "send.sqlite3")
        self.now = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp.cleanup()

    def reserve(self, index, step="initial", recipient=None, variant="A"):
        self.db.reserve(
            draft_id=f"draft-{index}", recipient=recipient or f"person{index}@example.test",
            variant=variant, step=step, message_id=f"<m{index}-{step}@example.test>",
            thread_id=f"<thread{index}@example.test>", now=self.now,
        )

    def test_persistent_send_register_records_recipient_variant_time_and_thread(self):
        self.reserve(1, variant="B")
        self.db.mark_sent(draft_id="draft-1", step="initial", sent_at=self.now)
        row = self.db.get_send("draft-1")
        self.assertEqual(row["recipient"], "person1@example.test")
        self.assertEqual(row["variant"], "B")
        self.assertEqual(row["sent_at"], self.now.isoformat())
        self.assertEqual(row["thread_id"], "<thread1@example.test>")

    def test_daily_cap_is_atomic_and_shared_between_initial_and_followup(self):
        for i in range(450):
            self.reserve(i, step="initial" if i < 225 else "followup")
        with self.assertRaisesRegex(transport.SendBlocked, "daily_send_limit_reached"):
            self.reserve(999)

    def test_stoplist_is_checked_before_each_reservation(self):
        self.reserve(1)
        self.db.mark_sent(draft_id="draft-1", step="initial", sent_at=self.now)
        self.db.record_reply(message_id="<reply@ex.test>", sender="person1@example.test",
                             in_reply_to="<m1-initial@example.test>", body="Nee, bedankt.",
                             received_at=self.now)
        with self.assertRaisesRegex(transport.SendBlocked, "recipient_stoplisted"):
            self.db.reserve(draft_id="draft-2", recipient="person1@example.test",
                            variant="B", step="initial", message_id="<m2@ex.test>",
                            thread_id="<t2@ex.test>", now=self.now)

    def test_followup_send_reuses_original_thread_and_message_reference(self):
        self.reserve(8, variant="B")
        self.db.mark_sent(draft_id="draft-8", step="initial", sent_at=self.now)
        class CaptureSMTP:
            def __init__(self):
                self.calls = []
            def send(self, **kwargs):
                self.calls.append(kwargs)
                return kwargs["message_id"]
        smtp = CaptureSMTP()
        service = transport.SendService(self.db, smtp, send_enabled=True)
        draft = {
            "draft_id": "draft-8",
            "subject": "Heb je je bedrijf al geclaimd in ChatGPT?",
            "variant": "B",
            "legal_basis": "published_commercial_address",
            "legal_basis_evidence": "evidence",
            "address_purpose": "commercial_messages",
            "purpose_evidence": "evidence",
            "optout_mechanism_ready": True,
        }
        result = service.send_followup(
            draft, body="approved follow-up",
            owner_authorized=True, now=self.now + timedelta(days=4))
        self.assertEqual(result["thread_id"], "<thread8@example.test>")
        self.assertEqual(smtp.calls[0]["in_reply_to"], "<m8-initial@example.test>")
        self.assertIn("<thread8@example.test>", smtp.calls[0]["references"])

    def test_non_stop_reply_blocks_followup_and_is_counted(self):
        self.reserve(3, variant="B")
        self.db.mark_sent(draft_id="draft-3", step="initial", sent_at=self.now)
        self.db.record_reply(message_id="<reply3@ex.test>", sender="person3@example.test",
                             in_reply_to="<m3-initial@example.test>", body="Dank je.",
                             received_at=self.now)
        self.assertIsNone(self.db.followup_due("draft-3", self.now + timedelta(days=5)))
        self.assertEqual(self.db.counters()["B"]["replies"], 1)

    def test_stop_reply_persists_stoplist_and_reply_counter(self):
        self.reserve(4, variant="A")
        self.db.mark_sent(draft_id="draft-4", step="initial", sent_at=self.now)
        self.db.record_reply(message_id="<reply4@ex.test>", sender="person4@example.test",
                             in_reply_to="<m4-initial@example.test>", body="Stop alstublieft.",
                             received_at=self.now)
        self.assertTrue(self.db.is_stopped("PERSON4@example.test"))
        self.assertEqual(self.db.counters()["A"]["replies"], 1)
        self.assertIsNone(self.db.followup_due("draft-4", self.now + timedelta(days=5)))

    def test_duplicate_message_and_idempotency_are_rejected(self):
        self.reserve(5)
        with self.assertRaisesRegex(transport.SendBlocked, "send_already_reserved_or_sent"):
            self.reserve(5)

    def test_register_and_stoplist_survive_reopening_database(self):
        self.reserve(7, variant="B")
        self.db.mark_sent(draft_id="draft-7", step="initial", sent_at=self.now)
        self.db.record_reply(message_id="<reply7@ex.test>", sender="person7@example.test",
                             in_reply_to="<m7-initial@example.test>", body="Nee.",
                             received_at=self.now)
        reopened = transport.SendRegister(self.db.path)
        self.assertTrue(reopened.is_stopped("person7@example.test"))
        self.assertEqual(reopened.counters()["B"], {"sent": 1, "replies": 1})

    def test_reply_stops_sequence_and_cancels_mail_two(self):
        self.reserve(30, variant="A")
        self.db.mark_sent(draft_id="draft-30", step="initial", sent_at=self.now)
        due = self.now + timedelta(days=5)
        self.assertIsNotNone(self.db.followup_due("draft-30", due))
        result = self.db.record_reply(
            message_id="<reply30@example.test>", sender="person30@example.test",
            in_reply_to="<m30-initial@example.test>", body="Dank je.",
            received_at=self.now)
        self.assertTrue(result["followup_cancelled"])
        self.assertTrue(self.db.is_stopped("person30@example.test"))
        self.assertIsNone(self.db.followup_due("draft-30", due))
        self.assertIsNotNone(self.db.get_send("draft-30")["followup_cancelled_at"])

    def test_unknown_sender_changes_nothing(self):
        self.reserve(31, variant="B")
        self.db.mark_sent(draft_id="draft-31", step="initial", sent_at=self.now)
        before = self.db.followup_due("draft-31", self.now + timedelta(days=5))
        result = self.db.record_reply(
            message_id="<unknown31@example.test>", sender="stranger@example.test",
            in_reply_to="<m31-initial@example.test>", body="Stop.",
            received_at=self.now)
        self.assertIsNone(result)
        self.assertFalse(self.db.is_stopped("person31@example.test"))
        self.assertFalse(self.db.is_stopped("stranger@example.test"))
        self.assertEqual(self.db.counters()["B"]["replies"], 0)
        self.assertIsNotNone(self.db.followup_due("draft-31", self.now + timedelta(days=5)))
        self.assertEqual(before["draft_id"], "draft-31")

    def test_duplicate_poll_is_idempotent(self):
        self.reserve(32, variant="A")
        self.db.mark_sent(draft_id="draft-32", step="initial", sent_at=self.now)
        message = {
            "uid": "32", "message_id": "<reply32@example.test>",
            "sender": "person32@example.test",
            "in_reply_to": "<m32-initial@example.test>", "references": "",
            "body": "Ja, bedankt.",
        }
        class FakeIMAP:
            def __init__(self):
                self.seen = []
            def fetch_unseen(self):
                return [message]
            def mark_seen(self, uid):
                self.seen.append(uid)
        first = transport.process_imap_replies(FakeIMAP(), self.db)
        second_imap = FakeIMAP()
        second = transport.process_imap_replies(second_imap, self.db)
        self.assertEqual(first["processed"], 1)
        self.assertEqual(second["processed"], 0)
        self.assertEqual(second["duplicates"], 1)
        self.assertEqual(self.db.counters()["A"]["replies"], 1)
        self.assertTrue(self.db.is_stopped("person32@example.test"))
        self.assertEqual(second_imap.seen, ["32"])

    def test_reply_poll_completes_when_mark_seen_fails(self):
        self.reserve(33)
        self.db.mark_sent(draft_id="draft-33", step="initial", sent_at=self.now)
        message = {
            "uid": "33", "message_id": "<reply33@example.test>",
            "sender": "person33@example.test",
            "in_reply_to": "<m33-initial@example.test>", "body": "Nee.",
        }

        class FakeIMAP:
            def __init__(self, *args, **kwargs):
                pass

            def fetch_unseen(self):
                return [message]

            def mark_seen(self, uid):
                raise RuntimeError("imap_mark_seen_failed")

        env = {
            "LEAD_REPLY_POLL_ENABLED": "true",
            "LEAD_SEND_DB_PATH": str(self.db.path),
            "IMAP_HOST": "example.test",
            "IMAP_USERNAME": transport.SENDER_ADDRESS,
            "IMAP_PASSWORD": "fake",
        }
        from unittest.mock import patch
        with patch.object(transport, "IMAPTransport", FakeIMAP):
            first = transport.run_reply_poll(env=env)
            second = transport.run_reply_poll(env=env)

        self.assertEqual(first["state"], "completed")
        self.assertEqual(first["processed"], 1)
        self.assertEqual(first["mark_seen_failed"], 1)
        self.assertEqual(second["state"], "completed")
        self.assertEqual(second["processed"], 0)
        self.assertEqual(second["duplicates"], 1)
        self.assertEqual(second["mark_seen_failed"], 1)
        reopened = transport.SendRegister(self.db.path)
        self.assertEqual(reopened.counters()["A"]["replies"], 1)
        self.assertTrue(reopened.is_stopped("person33@example.test"))
        self.assertIsNotNone(reopened.get_send("draft-33")["followup_cancelled_at"])

    def test_reply_poll_switch_defaults_off_and_requires_explicit_enable(self):
        result = transport.run_reply_poll(env={})
        self.assertEqual(result["state"], "disabled")
        with self.assertRaisesRegex(transport.TransportConfigurationError,
                                    "imap_credentials_missing"):
            transport.run_reply_poll(env={"LEAD_REPLY_POLL_ENABLED": "true"})

    def test_failed_send_does_not_count_as_sent(self):
        self.reserve(6)
        self.db.mark_failed(draft_id="draft-6", step="initial")
        self.assertEqual(self.db.sent_today(self.now), 0)


class AdapterTests(unittest.TestCase):
    def test_smtp_adapter_sends_through_local_fake_smtp_server(self):
        with LocalServer(socketserver.ThreadingTCPServer, FakeSMTPHandler) as (port, server):
            settings = transport.SMTPSettings("127.0.0.1", port, "test-user",
                                              "not-a-real-secret", "starttls")
            adapter = transport.SMTPTransport(
                settings, allow_insecure_for_tests=True)
            adapter.send(recipient="andrewbaeten11@gmail.com",
                         subject="test", body="test body",
                         message_id="<test@andrewbaeten.nl>")
            self.assertEqual(len(server.messages), 1)
            self.assertIn("From: info@andrewbaeten.nl", server.messages[0])
            self.assertIn("To: andrewbaeten11@gmail.com", server.messages[0])
            self.assertIn("Message-ID: <test@andrewbaeten.nl>", server.messages[0])

    def test_imap_adapter_reads_reply_from_local_fake_imap_server(self):
        message = EmailMessage()
        message["From"] = "Andrew Owner <andrewbaeten11@gmail.com>"
        message["To"] = "info@andrewbaeten.nl"
        message["Subject"] = "Re: test"
        message["Message-ID"] = "<reply@andrewbaeten11.nl>"
        message["In-Reply-To"] = "<initial@andrewbaeten.nl>"
        message.set_content("Nee, bedankt.")
        with LocalServer(socketserver.ThreadingTCPServer, FakeIMAPHandler,
                         message.as_bytes()) as (port, _server):
            settings = transport.IMAPSettings("127.0.0.1", port, "test-user",
                                              "not-a-real-secret", "starttls")
            adapter = transport.IMAPTransport(
                settings, allow_insecure_for_tests=True)
            replies = adapter.fetch_unseen()
            self.assertEqual(len(replies), 1)
            self.assertEqual(replies[0]["sender"], "andrewbaeten11@gmail.com")
            self.assertEqual(replies[0]["in_reply_to"], "<initial@andrewbaeten.nl>")
            self.assertIn("Nee", replies[0]["body"])

    def test_environment_requires_secrets_and_tls(self):
        with self.assertRaisesRegex(transport.TransportConfigurationError, "smtp_credentials_missing"):
            transport.SMTPSettings.from_env({})
        with self.assertRaisesRegex(transport.TransportConfigurationError, "imap_credentials_missing"):
            transport.IMAPSettings.from_env({})


    def test_execute_owner_batch_requires_vps_runtime_and_owner_comment_history(self):
        class DummyService:
            send_enabled = True
            def __init__(self):
                self.sent = []
            def send_initial(self, draft, *, owner_authorized=False):
                self.sent.append((draft, owner_authorized))
                return {"draft_id": draft["draft_id"]}
        service = DummyService()
        event = {
            "action": "created",
            "repository": {"full_name": "Yolol100/Leadscanner"},
            "issue": {"number": 1720},
            "comment": {"id": 500, "user": {"login": "Yolol100"},
                        "body": "LEADS_CHAT_V2:SEND:r-" + "a" * 32},
        }
        comments = [{"id": 500, "user": {"login": "Yolol100"},
                     "body": event["comment"]["body"]}]
        draft = {"draft_id": "draft-one"}
        old_runtime = __import__("os").environ.get("LEAD_SEND_RUNTIME")
        try:
            __import__("os").environ["LEAD_SEND_RUNTIME"] = "vps"
            result = transport.execute_owner_batch(event, comments, [draft], service)
        finally:
            if old_runtime is None:
                __import__("os").environ.pop("LEAD_SEND_RUNTIME", None)
            else:
                __import__("os").environ["LEAD_SEND_RUNTIME"] = old_runtime
        self.assertEqual(result["sent"], 1)
        self.assertEqual(service.sent, [(draft, True)])

class ServiceGateTests(unittest.TestCase):
    def test_owner_command_and_hard_switch_both_required(self):
        temp = tempfile.TemporaryDirectory()
        try:
            db = transport.SendRegister(Path(temp.name) / "send.sqlite3")
            class NeverSMTP:
                def send(self, **kwargs):
                    raise AssertionError("must not send")
            service = transport.SendService(db, NeverSMTP(), send_enabled=False)
            draft = {
                "draft_id": "draft-gate", "email": "person@example.test",
                "variant": "A", "subject": "subject", "body": "body",
                "legal_basis": "prior_consent",
                "legal_basis_evidence": "evidence",
                "optout_mechanism_ready": True,
            }
            with self.assertRaisesRegex(transport.SendBlocked, "owner_send_command_required"):
                service.send_initial(draft, owner_authorized=False)
            with self.assertRaisesRegex(transport.SendBlocked, "send_disabled"):
                service.send_initial(draft, owner_authorized=True)
        finally:
            temp.cleanup()

    def test_only_explicit_owner_test_path_can_target_owner_test_address(self):
        class CaptureSMTP:
            def __init__(self):
                self.calls = []
            def send(self, **kwargs):
                self.calls.append(kwargs)
                return kwargs["message_id"]
        smtp = CaptureSMTP()
        with self.assertRaisesRegex(transport.SendBlocked, "owner_test_mail_authorization_required"):
            transport.send_test_mail_once(smtp)
        result = transport.send_test_mail_once(
            smtp, owner_authorized=True, explicit_test_authorization=True)
        self.assertEqual(result, smtp.calls[0]["message_id"])
        self.assertEqual(smtp.calls[0]["recipient"], "andrewbaeten11@gmail.com")


if __name__ == "__main__":
    unittest.main()
