"""Manual, fail-closed IMAP reply poll entrypoint; no scheduler is configured."""
import json

from outreach_transport import run_reply_poll


def main():
    result = run_reply_poll()
    print(json.dumps(result, sort_keys=True))
    return 0 if result.get("state") in {"disabled", "completed"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
