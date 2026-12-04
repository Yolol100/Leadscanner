"""Direct public HTTP transport; no ambient proxy, auth, cookies or second DNS.

Only internal, bounded GETs may use this helper. The real requests session is
not reused for untrusted public pages. Test clients and explicit guarded
wrappers keep their injectable get interface. Google/provider traffic is
not routed through this transport.
"""
import ssl
import requests
import urllib3
from urllib.parse import urlsplit
from url_safety import resolve_public_endpoint


class PinnedResponse:
    def __init__(self, response, pool):
        self._response = response
        self._pool = pool
        self.status_code = response.status
        self.headers = response.headers

    def iter_content(self, chunk_size=16384):
        try:
            yield from self._response.stream(chunk_size, decode_content=True)
        except urllib3.exceptions.TimeoutError:
            raise requests.Timeout("public_stream_timeout") from None
        except (urllib3.exceptions.HTTPError, OSError):
            raise requests.RequestException("public_stream_unavailable") from None

    def close(self):
        try:
            self._response.close()
        finally:
            self._pool.close()


def pinned_get(url, *, timeout, headers, stream, allow_redirects):
    if stream is not True or allow_redirects is not False:
        raise requests.RequestException("public_request_contract")
    pool = None
    try:
        request = requests.Request("GET", url).prepare()
        endpoint = resolve_public_endpoint(request.url)
        if endpoint is None:
            raise requests.RequestException("public_endpoint_unavailable")
        # Verify the original target also matches the normalized request host.
        original = urlsplit(url)
        original_host = (original.hostname or "").casefold().rstrip(".").encode("idna").decode("ascii")
        if (original_host != endpoint.hostname or original.scheme.casefold() != endpoint.scheme
                or original.username is not None or original.password is not None
                or not request.path_url.startswith("/") or request.path_url.startswith("//")
                or "\\" in url or any(ord(ch) <= 32 or ord(ch) == 127 for ch in url)):
            raise requests.RequestException("public_target_changed")
        ip = endpoint.addresses[0]
        # urllib3 documents connecting to a numeric endpoint with the original
        # Host/SNI/certificate name. Do not retry another endpoint on failure.
        authority = "[" + endpoint.hostname + "]" if ":" in endpoint.hostname else endpoint.hostname
        default_port = 443 if endpoint.scheme == "https" else 80
        if endpoint.port != default_port:
            authority += ":" + str(endpoint.port)
        outgoing = {"Host": authority, "User-Agent": headers["User-Agent"],
                    "Accept-Encoding": "identity", "Connection": "close"}
        if endpoint.scheme == "https":
            pool = urllib3.HTTPSConnectionPool(
                ip, port=endpoint.port, server_hostname=endpoint.hostname,
                assert_hostname=endpoint.hostname, cert_reqs=ssl.CERT_REQUIRED,
                ca_certs=requests.certs.where(), maxsize=1)
        else:
            pool = urllib3.HTTPConnectionPool(ip, port=endpoint.port, maxsize=1)
        response = pool.urlopen(
            "GET", request.path_url, headers=outgoing,
            timeout=urllib3.Timeout(connect=timeout[0], read=timeout[1]),
            retries=False, redirect=False, assert_same_host=False,
            preload_content=False, decode_content=False)
        return PinnedResponse(response, pool)
    except urllib3.exceptions.TimeoutError:
        if pool is not None:
            pool.close()
        raise requests.Timeout("public_connection_timeout") from None
    except (urllib3.exceptions.HTTPError, requests.RequestException,
            OSError, UnicodeError, ValueError, TypeError, KeyError):
        if pool is not None:
            pool.close()
        raise requests.RequestException("public_connection_unavailable") from None


def public_get(session, url, **kwargs):
    # The production callers use requests or requests.Session. The explicit
    # GuardedSession calls this helper with its underlying real session.
    # Do not let Mock(spec=Session) impersonate an actual network transport.
    if session is requests or issubclass(type(session), requests.sessions.Session):
        return pinned_get(url, **kwargs)
    return session.get(url, **kwargs)
