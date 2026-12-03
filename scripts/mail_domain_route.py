"""Bounded DNS-only mail-domain validation, never SMTP or mailbox probing."""
from functools import lru_cache
import re

MAIL_ROUTABLE = frozenset({"mx_advertised", "implicit_mx"})


def classify_mail_route(domain, resolve):
    """Resolver returns records or raises typed DNS errors; no address disclosure.

    MX/A/AAAA existence does not establish that a particular mailbox exists.
    """
    from dns import exception, resolver

    if not re.fullmatch(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", domain):
        return "no_mail_route"
    try:
        mx = list(resolve(domain, "MX", lifetime=2.0, search=False))
        exchanges = [str(record.exchange) for record in mx]
        if exchanges:
            # RFC 7505 null MX must not be treated as a usable route.
            if "." in exchanges:
                return "no_mail_route" if exchanges == ["."] else "unknown"
            return "mx_advertised"
    except resolver.NXDOMAIN:
        return "no_mail_route"
    except resolver.NoAnswer:
        pass
    except (exception.DNSException, OSError):
        return "unknown"
    # RFC 5321: no explicit MX may still permit an implicit host address.
    uncertain = False
    for rrtype in ("A", "AAAA"):
        try:
            if list(resolve(domain, rrtype, lifetime=2.0, search=False)):
                return "implicit_mx"
        except resolver.NXDOMAIN:
            return "no_mail_route"
        except resolver.NoAnswer:
            continue
        except (exception.DNSException, OSError):
            uncertain = True
    return "unknown" if uncertain else "no_mail_route"


@lru_cache(maxsize=2048)
def _domain_route(domain):
    from dns import resolver
    return classify_mail_route(domain, resolver.resolve)


def mail_domain_route(email):
    domain = str(email or "").rsplit("@", 1)[-1].lower().rstrip(".")
    return _domain_route(domain)
