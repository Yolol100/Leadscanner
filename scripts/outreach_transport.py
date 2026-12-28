"""Own-mailbox SMTP/IMAP transport and persistent send register.

Production configuration is supplied only by the VPS process environment.
This module never logs credentials or message bodies. It has no provider
fallback and refuses plaintext transport outside explicitly injected tests.
"""
from __future__ import annotations

import email
import email.policy
import hashlib
import imaplib
import os
import re
import smtplib
import sqlite3
import ssl
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import getaddresses, make_msgid
from pathlib import Path
from typing import Callable

SENDER_ADDRESS = "info@andrewbaeten.nl"
OWNER_TEST_ADDRESS = "andrewbaeten11@gmail.com"
DAILY_LIMIT = 450
FOLLOWUP_DELAY = timedelta(days=4)
DEFAULT_DB_PATH = "/var/lib/leadscanner/send-register.sqlite3"
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class TransportConfigurationError(RuntimeError):
    pass


class SendBlocked(RuntimeError):
    pass


def utc_now():
    return datetime.now(timezone.utc)


def as_utc(value):
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(
        str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp_timezone_missing")
    return parsed.astimezone(timezone.utc)


def normalize_email(value):
    return str(value or "").strip().casefold()


def is_stop_reply(text):
    value = re.sub(r"[^a-z0-9 ]+", " ", str(text or "").casefold())
    value = " ".join(value.split())
    phrases = (
        "nee", "nee bedankt", "nee dank je", "geen interesse", "stop",
        "stop hiermee", "niet meer mailen", "verwijder mij", "afmelden",
        "uitschrijven", "unsubscribe", "remove me",
    )
    return value in phrases or value.startswith(("nee ", "stop ")) or any(
        value.startswith(phrase + " ") for phrase in phrases
        if phrase not in {"nee", "stop"})


@dataclass(frozen=True)
class SMTPSettings:
    host: str
    port: int
    username: str
    password: str = field(repr=False)
    security: str = "starttls"
    sender: str = SENDER_ADDRESS

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        host = env.get("SMTP_HOST", "").strip()
        username = env.get("SMTP_USERNAME", "").strip()
        password = env.get("SMTP_PASSWORD", "")
        security = env.get("SMTP_SECURITY", "starttls").strip().casefold()
        sender = env.get("SMTP_FROM", SENDER_ADDRESS).strip()
        try:
            port = int(env.get("SMTP_PORT", "465" if security == "ssl" else "587"))
        except (TypeError, ValueError):
            raise TransportConfigurationError("smtp_port_invalid") from None
        if not host or not username or not password:
            raise TransportConfigurationError("smtp_credentials_missing")
        if username.casefold() != SENDER_ADDRESS:
            raise TransportConfigurationError("smtp_account_not_allowlisted")
        if sender.casefold() != SENDER_ADDRESS:
            raise TransportConfigurationError("smtp_sender_not_allowlisted")
        if security not in {"starttls", "ssl"} or not (1 <= port <= 65535):
            raise TransportConfigurationError("smtp_tls_configuration_invalid")
        return cls(host, port, username, password, security, sender)


@dataclass(frozen=True)
class IMAPSettings:
    host: str
    port: int
    username: str
    password: str = field(repr=False)
    security: str = "ssl"
    mailbox: str = "INBOX"

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        host = env.get("IMAP_HOST", "").strip()
        username = env.get("IMAP_USERNAME", "").strip()
        password = env.get("IMAP_PASSWORD", "")
        security = env.get("IMAP_SECURITY", "ssl").strip().casefold()
        try:
            port = int(env.get("IMAP_PORT", "993" if security == "ssl" else "143"))
        except (TypeError, ValueError):
            raise TransportConfigurationError("imap_port_invalid") from None
        if not host or not username or not password:
            raise TransportConfigurationError("imap_credentials_missing")
        if username.casefold() != SENDER_ADDRESS:
            raise TransportConfigurationError("imap_account_not_allowlisted")
        if security not in {"ssl", "starttls"} or not (1 <= port <= 65535):
            raise TransportConfigurationError("imap_tls_configuration_invalid")
        return cls(host, port, username, password, security)


class SMTPTransport:
    def __init__(self, settings: SMTPSettings, *, smtp_factory=None,
                 ssl_context=None, allow_insecure_for_tests=False):
        self.settings = settings
        self.smtp_factory = smtp_factory
        self.ssl_context = ssl_context or ssl.create_default_context()
        self.allow_insecure_for_tests = allow_insecure_for_tests

    def send(self, *, recipient, subject, body, message_id,
             in_reply_to=None, references=None):
        recipient = normalize_email(recipient)
        if not EMAIL_RE.fullmatch(recipient):
            raise SendBlocked("recipient_invalid")
        message = EmailMessage()
        message["From"] = self.settings.sender
        message["To"] = recipient
        message["Subject"] = str(subject)
        message["Message-ID"] = message_id
        if in_reply_to:
            message["In-Reply-To"] = in_reply_to
        if references:
            message["References"] = references
        message.set_content(str(body))
        client = None
        try:
            if self.smtp_factory:
                factory = self.smtp_factory
            elif self.settings.security == "ssl":
                factory = smtplib.SMTP_SSL
            else:
                factory = smtplib.SMTP
            client = factory(self.settings.host, self.settings.port, timeout=25)
            if self.settings.security == "starttls":
                if not self.allow_insecure_for_tests:
                    client.starttls(context=self.ssl_context)
            elif self.settings.security == "ssl" and self.smtp_factory:
                # A fake SMTP server can be injected only by tests.
                pass
            client.ehlo()
            client.login(self.settings.username, self.settings.password)
            client.send_message(message, from_addr=self.settings.sender,
                                to_addrs=[recipient])
            return message_id
        except Exception:
            # Never leak SMTP responses, auth data, recipients or message text.
            raise RuntimeError("smtp_delivery_failed") from None
        finally:
            if client is not None:
                try:
                    client.quit()
                except Exception:
                    try:
                        client.close()
                    except Exception:
                        pass


class IMAPTransport:
    def __init__(self, settings: IMAPSettings, *, imap_factory=None,
                 ssl_context=None, allow_insecure_for_tests=False):
        self.settings = settings
        self.imap_factory = imap_factory
        self.ssl_context = ssl_context or ssl.create_default_context()
        self.allow_insecure_for_tests = allow_insecure_for_tests

    @staticmethod
    def _body(message):
        if message.is_multipart():
            for part in message.walk():
                if part.get_content_type() == "text/plain" and not part.get_filename():
                    try:
                        return part.get_content()
                    except Exception:
                        continue
            return ""
        try:
            return message.get_content()
        except Exception:
            payload = message.get_payload(decode=True) or b""
            return payload.decode(message.get_content_charset() or "utf-8", errors="replace")

    def fetch_unseen(self):
        client = None
        try:
            if self.imap_factory:
                factory = self.imap_factory
            elif self.settings.security == "ssl":
                factory = imaplib.IMAP4_SSL
            else:
                factory = imaplib.IMAP4
            if self.settings.security == "ssl":
                client = factory(self.settings.host, self.settings.port,
                                 ssl_context=self.ssl_context) if not self.imap_factory else factory(self.settings.host, self.settings.port)
            else:
                client = factory(self.settings.host, self.settings.port)
                if not self.allow_insecure_for_tests:
                    if not hasattr(client, "starttls"):
                        raise TransportConfigurationError("imap_starttls_unavailable")
                    client.starttls(ssl_context=self.ssl_context)
            client.login(self.settings.username, self.settings.password)
            status, _ = client.select(self.settings.mailbox)
            if status != "OK":
                raise RuntimeError("imap_mailbox_unavailable")
            status, data = client.search(None, "UNSEEN")
            if status != "OK":
                raise RuntimeError("imap_search_failed")
            results = []
            for uid in (data[0] or b"").split():
                status, fetched = client.fetch(uid, "(RFC822)")
                if status != "OK":
                    raise RuntimeError("imap_fetch_failed")
                raw = next((item[1] for item in fetched
                            if isinstance(item, tuple) and isinstance(item[1], bytes)), None)
                if raw is None:
                    continue
                message = email.message_from_bytes(raw, policy=email.policy.default)
                senders = getaddresses(message.get_all("From", []))
                sender = normalize_email(senders[0][1] if senders else "")
                results.append({
                    "uid": uid.decode("ascii", errors="ignore"),
                    "sender": sender,
                    "subject": str(message.get("Subject", "")),
                    "message_id": str(message.get("Message-ID", "")).strip(),
                    "in_reply_to": str(message.get("In-Reply-To", "")).strip(),
                    "references": str(message.get("References", "")).strip(),
                    "body": self._body(message),
                })
            return results
        except TransportConfigurationError:
            raise
        except Exception:
            raise RuntimeError("imap_read_failed") from None
        finally:
            if client is not None:
                try:
                    client.logout()
                except Exception:
                    pass


    def mark_seen(self, uid):
        client = None
        try:
            if self.imap_factory:
                client = self.imap_factory(self.settings.host, self.settings.port)
            elif self.settings.security == "ssl":
                client = imaplib.IMAP4_SSL(self.settings.host, self.settings.port,
                                           ssl_context=self.ssl_context)
            else:
                client = imaplib.IMAP4(self.settings.host, self.settings.port)
                if not self.allow_insecure_for_tests:
                    client.starttls(ssl_context=self.ssl_context)
            client.login(self.settings.username, self.settings.password)
            if client.select(self.settings.mailbox)[0] != "OK":
                raise RuntimeError("imap_mailbox_unavailable")
            if client.store(str(uid).encode("ascii"), "+FLAGS", "\\\\Seen")[0] != "OK":
                raise RuntimeError("imap_mark_seen_failed")
        except Exception:
            raise RuntimeError("imap_mark_seen_failed") from None
        finally:
            if client is not None:
                try:
                    client.logout()
                except Exception:
                    pass


class SendRegister:
    """SQLite-backed persistent send log, reply attribution and stoplist."""
    def __init__(self, path=DEFAULT_DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.path.parent, 0o700)
        except OSError:
            pass
        self._initialize()

    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def _initialize(self):
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS sends (
                    id INTEGER PRIMARY KEY,
                    draft_id TEXT NOT NULL,
                    step TEXT NOT NULL CHECK(step IN ('initial','followup','test')),
                    recipient TEXT NOT NULL,
                    variant TEXT NOT NULL CHECK(variant IN ('A','B','TEST')),
                    reserved_at TEXT NOT NULL,
                    sent_at TEXT,
                    message_id TEXT NOT NULL UNIQUE,
                    thread_id TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('sending','sent','failed')),
                    followup_cancelled_at TEXT,
                    UNIQUE(draft_id, step)
                );
                CREATE INDEX IF NOT EXISTS sends_day_idx ON sends(status, sent_at, reserved_at);
                CREATE INDEX IF NOT EXISTS sends_recipient_idx ON sends(recipient);
                CREATE TABLE IF NOT EXISTS replies (
                    message_id TEXT PRIMARY KEY,
                    sender TEXT NOT NULL,
                    variant TEXT NOT NULL CHECK(variant IN ('A','B')),
                    thread_id TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    is_stop INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS stoplist (
                    email TEXT PRIMARY KEY,
                    reason TEXT NOT NULL,
                    added_at TEXT NOT NULL,
                    source_message_id TEXT
                );
            """)
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(sends)")}
            if "followup_cancelled_at" not in columns:
                conn.execute("ALTER TABLE sends ADD COLUMN followup_cancelled_at TEXT")
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def is_stopped(self, recipient):
        with self._connect() as conn:
            return conn.execute("SELECT 1 FROM stoplist WHERE email=?",
                                (normalize_email(recipient),)).fetchone() is not None

    def stoplist(self):
        with self._connect() as conn:
            return {row["email"] for row in conn.execute("SELECT email FROM stoplist")}

    def reserve(self, *, draft_id, recipient, variant, step, message_id,
                thread_id, now=None, limit=DAILY_LIMIT):
        stamp = as_utc(now or utc_now())
        if step not in {"initial", "followup", "test"}:
            raise SendBlocked("send_step_invalid")
        if variant not in {"A", "B", "TEST"}:
            raise SendBlocked("send_variant_invalid")
        if not EMAIL_RE.fullmatch(normalize_email(recipient)):
            raise SendBlocked("recipient_invalid")
        if limit < 1 or limit > DAILY_LIMIT:
            raise SendBlocked("daily_limit_out_of_range")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            email_addr = normalize_email(recipient)
            if conn.execute("SELECT 1 FROM stoplist WHERE email=?", (email_addr,)).fetchone():
                raise SendBlocked("recipient_stoplisted")
            if conn.execute(
                "SELECT 1 FROM sends WHERE draft_id=? AND step=? AND status IN ('sending','sent')",
                (draft_id, step),
            ).fetchone():
                raise SendBlocked("send_already_reserved_or_sent")
            day = stamp.date().isoformat()
            used = conn.execute(
                """SELECT COUNT(*) AS n FROM sends
                   WHERE status IN ('sending','sent')
                   AND substr(COALESCE(sent_at,reserved_at),1,10)=?""",
                (day,),
            ).fetchone()["n"]
            if used >= limit:
                raise SendBlocked("daily_send_limit_reached")
            conn.execute(
                """INSERT INTO sends
                   (draft_id,step,recipient,variant,reserved_at,message_id,thread_id,status)
                   VALUES (?,?,?,?,?,?,?,'sending')""",
                (draft_id, step, email_addr, variant, stamp.isoformat(),
                 message_id, thread_id),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def mark_sent(self, *, draft_id, step, sent_at=None):
        stamp = as_utc(sent_at or utc_now()).isoformat()
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE sends SET status='sent', sent_at=? WHERE draft_id=? AND step=? AND status='sending'",
                (stamp, draft_id, step),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("send_register_readback_failed")

    def mark_failed(self, *, draft_id, step):
        with self._connect() as conn:
            conn.execute(
                "UPDATE sends SET status='failed' WHERE draft_id=? AND step=? AND status='sending'",
                (draft_id, step),
            )

    def get_send(self, draft_id, step="initial"):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sends WHERE draft_id=? AND step=?",
                (draft_id, step),
            ).fetchone()
            return dict(row) if row else None

    def followup_due(self, draft_id, now=None):
        stamp = as_utc(now or utc_now())
        with self._connect() as conn:
            initial = conn.execute(
                "SELECT * FROM sends WHERE draft_id=? AND step='initial' AND status='sent'",
                (draft_id,),
            ).fetchone()
            if (not initial or initial["followup_cancelled_at"] is not None
                    or stamp < as_utc(initial["sent_at"]) + FOLLOWUP_DELAY):
                return None
            if conn.execute("SELECT 1 FROM replies WHERE thread_id=?",
                            (initial["thread_id"],)).fetchone():
                return None
            if conn.execute("SELECT 1 FROM stoplist WHERE email=?",
                            (initial["recipient"],)).fetchone():
                return None
            if conn.execute(
                "SELECT 1 FROM sends WHERE draft_id=? AND step='followup' AND status IN ('sending','sent')",
                (draft_id,),
            ).fetchone():
                return None
            return dict(initial)

    def record_reply(self, *, message_id, sender, in_reply_to="", references="",
                     received_at=None, body=""):
        sender = normalize_email(sender)
        message_id = str(message_id or "").strip()
        if (not sender or not EMAIL_RE.fullmatch(sender)
                or not message_id or not message_id.startswith("<")
                or not message_id.endswith(">")):
            return None
        refs = [str(in_reply_to).strip()] + str(references or "").split()
        refs = [ref for ref in refs if ref]
        if not refs:
            return None
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT sender FROM replies WHERE message_id=?", (message_id,)
            ).fetchone()
            if existing:
                if existing["sender"] != sender:
                    conn.rollback()
                    return None
                conn.commit()
                return {"duplicate": True, "sender": sender}
            matched = None
            for ref in refs:
                matched = conn.execute(
                    """SELECT * FROM sends
                       WHERE message_id=? AND status='sent' AND recipient=?""",
                    (ref, sender),
                ).fetchone()
                if matched:
                    break
            if not matched:
                conn.rollback()
                return None
            variant = matched["variant"]
            if variant not in {"A", "B"}:
                conn.rollback()
                return None
            stamp = as_utc(received_at or utc_now()).isoformat()
            stop = is_stop_reply(body)
            cursor = conn.execute(
                """INSERT OR IGNORE INTO replies
                   (message_id,sender,variant,thread_id,received_at,is_stop)
                   VALUES (?,?,?,?,?,?)""",
                (message_id, sender, variant, matched["thread_id"], stamp, int(stop)),
            )
            if cursor.rowcount != 1:
                conn.rollback()
                return {"duplicate": True, "sender": sender}
            # Every attributable reply ends the sequence, not only explicit opt-outs.
            conn.execute(
                """INSERT INTO stoplist(email,reason,added_at,source_message_id)
                   VALUES (?,?,?,?)
                   ON CONFLICT(email) DO UPDATE SET reason=excluded.reason,
                       added_at=excluded.added_at,
                       source_message_id=excluded.source_message_id""",
                (matched["recipient"], "reply_received", stamp, message_id),
            )
            # Cancel mail 2 atomically in the existing send register.
            conn.execute(
                """UPDATE sends SET followup_cancelled_at=?
                   WHERE draft_id=? AND step='initial'
                     AND followup_cancelled_at IS NULL""",
                (stamp, matched["draft_id"]),
            )
            conn.commit()
            return {"duplicate": False, "variant": variant,
                    "thread_id": matched["thread_id"], "is_stop": stop,
                    "sender": sender, "followup_cancelled": True}
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def counters(self):
        with self._connect() as conn:
            result = {variant: {"sent": 0, "replies": 0} for variant in ("A", "B")}
            for row in conn.execute(
                "SELECT variant,COUNT(*) AS n FROM sends WHERE status='sent' AND variant IN ('A','B') GROUP BY variant"
            ):
                result[row["variant"]]["sent"] = row["n"]
            for row in conn.execute(
                "SELECT variant,COUNT(*) AS n FROM replies GROUP BY variant"
            ):
                result[row["variant"]]["replies"] = row["n"]
            return result

    def sent_today(self, now=None):
        day = as_utc(now or utc_now()).date().isoformat()
        with self._connect() as conn:
            return conn.execute(
                """SELECT COUNT(*) AS n FROM sends
                   WHERE status IN ('sending','sent')
                   AND substr(COALESCE(sent_at,reserved_at),1,10)=?""",
                (day,),
            ).fetchone()["n"]


class SendService:
    def __init__(self, register: SendRegister, smtp: SMTPTransport,
                 *, send_enabled=None):
        self.register = register
        self.smtp = smtp
        self.send_enabled = (
            str(os.getenv("LEAD_SEND_ENABLED", "false")).casefold() == "true"
            if send_enabled is None else str(send_enabled).casefold() == "true"
        )

    def _require_owner_gate(self, owner_authorized):
        if not owner_authorized:
            raise SendBlocked("owner_send_command_required")
        if not self.send_enabled:
            raise SendBlocked("send_disabled")

    def _send(self, *, draft_id, recipient, variant, step, subject, body,
              thread_id=None, in_reply_to=None, now=None, owner_authorized=False):
        self._require_owner_gate(owner_authorized)
        message_id = make_msgid(domain="andrewbaeten.nl")
        if not thread_id:
            thread_id = message_id
        references = " ".join(x for x in (thread_id, in_reply_to) if x)
        self.register.reserve(
            draft_id=draft_id, recipient=recipient, variant=variant, step=step,
            message_id=message_id, thread_id=thread_id, now=now,
        )
        try:
            self.smtp.send(
                recipient=recipient, subject=subject, body=body,
                message_id=message_id, in_reply_to=in_reply_to,
                references=references or None,
            )
            self.register.mark_sent(draft_id=draft_id, step=step, sent_at=now)
        except Exception:
            self.register.mark_failed(draft_id=draft_id, step=step)
            raise
        return {"message_id": message_id, "thread_id": thread_id,
                "recipient": normalize_email(recipient), "variant": variant,
                "step": step}

    def send_initial(self, draft, *, owner_authorized=False, now=None):
        self._require_owner_gate(owner_authorized)
        if draft.get("variant") not in {"A", "B"}:
            raise SendBlocked("draft_variant_missing")
        from outreach_send import has_send_basis
        if not has_send_basis(draft):
            raise SendBlocked("legal_send_basis_missing")
        if draft.get("optout_mechanism_ready") is not True:
            raise SendBlocked("provider_optout_not_ready")
        return self._send(
            draft_id=draft["draft_id"], recipient=draft["email"],
            variant=draft["variant"], step="initial", subject=draft["subject"],
            body=draft["body"], owner_authorized=owner_authorized, now=now,
        )

    def send_followup(self, draft, *, body, owner_authorized=False, now=None):
        self._require_owner_gate(owner_authorized)
        initial = self.register.followup_due(draft["draft_id"], now=now)
        if not initial:
            raise SendBlocked("followup_not_due_or_suppressed")
        from outreach_send import has_send_basis
        if not has_send_basis(draft):
            raise SendBlocked("legal_send_basis_missing")
        if draft.get("optout_mechanism_ready") is not True:
            raise SendBlocked("provider_optout_not_ready")
        return self._send(
            draft_id=draft["draft_id"], recipient=initial["recipient"],
            variant=initial["variant"], step="followup",
            subject="Re: " + str(draft["subject"]), body=body,
            thread_id=initial["thread_id"], in_reply_to=initial["message_id"],
            owner_authorized=owner_authorized, now=now,
        )


def process_imap_replies(imap: IMAPTransport, register: SendRegister):
    """Poll the own mailbox; persist attributable replies without storing bodies."""
    processed = 0
    duplicates = 0
    mark_seen_failed = 0
    for message in imap.fetch_unseen():
        result = register.record_reply(
            message_id=message.get("message_id", ""),
            sender=message.get("sender", ""),
            in_reply_to=message.get("in_reply_to", ""),
            references=message.get("references", ""),
            body=message.get("body", ""),
        )
        if result:
            try:
                imap.mark_seen(message.get("uid", ""))
            except RuntimeError:
                mark_seen_failed += 1
            if result.get("duplicate"):
                duplicates += 1
            else:
                processed += 1
    return {"processed": processed, "duplicates": duplicates,
            "mark_seen_failed": mark_seen_failed,
            "counters": register.counters()}


def run_reply_poll(*, env=None, imap_factory=None):
    """Manual, separately gated IMAP poll. No timer is installed or enabled."""
    env = os.environ if env is None else env
    if str(env.get("LEAD_REPLY_POLL_ENABLED", "false")).strip().casefold() != "true":
        return {"state": "disabled", "processed": 0, "duplicates": 0}
    settings = IMAPSettings.from_env(env)
    register = SendRegister(env.get("LEAD_SEND_DB_PATH", DEFAULT_DB_PATH))
    imap = IMAPTransport(settings, imap_factory=imap_factory,
                         allow_insecure_for_tests=imap_factory is not None)
    result = process_imap_replies(imap, register)
    return {"state": "completed", **result}



def execute_owner_batch(event, comments, drafts, service, *, attempt=1):
    """VPS entrypoint: validate exact owner command and request history before sending."""
    from leads_chat_command import authorize_once, validate
    if os.getenv("LEAD_SEND_RUNTIME", "").strip().casefold() != "vps":
        raise SendBlocked("vps_runtime_required")
    if validate(event, event_name="issue_comment") != "SEND":
        raise SendBlocked("send_command_unauthorized")
    if attempt != 1 or not authorize_once(event, comments, attempt=attempt):
        return {"state": "duplicate_noop", "sent": 0}
    if not service.send_enabled:
        raise SendBlocked("send_disabled")
    sent = []
    limit_reached = False
    for draft in drafts:
        try:
            sent.append(service.send_initial(draft, owner_authorized=True))
        except SendBlocked as exc:
            if str(exc) == "daily_send_limit_reached":
                limit_reached = True
                break
            raise
    return {"state": "daily_limit_reached" if limit_reached else "completed",
            "sent": len(sent), "results": sent}


def execute_owner_followup_batch(event, comments, candidates, templates, service,
                                 *, attempt=1):
    """VPS entrypoint for day-4 follow-ups under the same owner and daily gates."""
    from leads_chat_command import authorize_once, validate
    if os.getenv("LEAD_SEND_RUNTIME", "").strip().casefold() != "vps":
        raise SendBlocked("vps_runtime_required")
    if validate(event, event_name="issue_comment") != "SEND":
        raise SendBlocked("send_command_unauthorized")
    if attempt != 1 or not authorize_once(event, comments, attempt=attempt):
        return {"state": "duplicate_noop", "sent": 0}
    if not service.send_enabled:
        raise SendBlocked("send_disabled")
    if not isinstance(templates, dict) or not all(templates.get(v) for v in ("A", "B")):
        raise SendBlocked("followup_templates_missing")
    sent = []
    limit_reached = False
    for draft in candidates:
        variant = draft.get("variant")
        if variant not in {"A", "B"}:
            continue
        try:
            sent.append(service.send_followup(
                draft, body=templates[variant], owner_authorized=True))
        except SendBlocked as exc:
            if str(exc) == "daily_send_limit_reached":
                limit_reached = True
                break
            if str(exc) == "followup_not_due_or_suppressed":
                continue
            raise
    return {"state": "daily_limit_reached" if limit_reached else "completed",
            "sent": len(sent), "results": sent}


def send_test_mail_once(smtp: SMTPTransport, *, owner_authorized=False,
                        explicit_test_authorization=False):
    """One-message owner test path; hard allowlist prevents lead delivery."""
    if not owner_authorized or not explicit_test_authorization:
        raise SendBlocked("owner_test_mail_authorization_required")
    message_id = make_msgid(domain="andrewbaeten.nl")
    return smtp.send(
        recipient=OWNER_TEST_ADDRESS,
        subject="Testmail Leadscanner SMTP",
        body="Dit is de eenmalige technische testmail voor het eigen mailtransport.",
        message_id=message_id,
    )
