"""Adversarial HTML/robots/URL fixtures; no external websites or registry."""
import unittest
from unittest.mock import Mock, patch
import requests
import email_publication_audit as audit
import verify_official_lead as verifier
from test_url_safety import resolver_for
from url_safety import is_public_http_url


class EvidenceTests(unittest.TestCase):
    def page(self, raw):
        p = audit.PublicationHTML()
        p.feed(raw)
        return p

    def test_hidden_subtrees_cannot_supply_address_or_identity(self):
        for tag in ("template", "noscript", "textarea", "script", "style",
                    "div hidden", 'div style="display: none !important"',
                    'div aria-hidden="true"', "div inert"):
            end = tag.split()[0]
            p = self.page(f"<{tag}><p>Fixture Brand info@fixture.invalid</p>"
                          '<a href="mailto:info@fixture.invalid">Contact</a>'
                          f"</{end}><p>Other text</p>")
            self.assertFalse(audit.address_observed(p, "info@fixture.invalid"))
            self.assertFalse(audit.independent_identity(p, "Fixture Brand"))
            self.assertNotIn("Fixture Brand", " ".join(p.texts))

    def test_nested_hidden_and_metadata_not_proof(self):
        p = self.page('<template><div><meta property="og:site_name" content="Fixture Brand">'
                      '<img class="logo" alt="Fixture Brand" src="/logo.svg">'
                      '<a href="/contact">hidden contact</a></div></template>'
                      '<img hidden class="logo" alt="Fixture Brand" src="/logo.svg">')
        self.assertEqual(p.links, [])
        self.assertFalse(audit.independent_identity(p, "Fixture Brand"))
        self.assertFalse(p.logo_names)
        self.assertFalse(p.site_names)

    def test_exact_full_email_and_case_insensitive_mailto(self):
        for address in ("info@fixture.invalid.extra", "info@fixture.invalid9",
                        "xinfo@fixture.invalid", "info@fixture.invalid_thing"):
            p = self.page("<p>"+address+"</p>")
            self.assertFalse(audit.address_observed(p, "info@fixture.invalid"))
        p = self.page('<p>Fixture Brand</p><a href="MAILTO:INFO@fixture.invalid?subject=test">Contact</a>')
        self.assertTrue(audit.address_observed(p,"info@fixture.invalid"))
        self.assertTrue(audit.independent_identity(p,"Fixture Brand"))
        self.assertEqual(verifier.published_addresses(self.page("<p>info@fixture.invalid.</p>")),
                         {"info@fixture.invalid"})

    def test_long_unbroken_text_and_contact_tokens(self):
        long_token = "a" * 250000
        text = long_token + " info@fixture-brand.invalid https://fixture-brand.invalid www.fixture-brand.invalid Fixture Brand"
        clean = verifier.identity_text_without_contacts(text)
        self.assertEqual(clean, long_token + " Fixture Brand")
        self.assertFalse(verifier.identity_words_match("Fixture Brand", verifier.identity_text_without_contacts("info@fixture-brand.invalid")))

    def test_hidden_void_does_not_hide_later_visible_content(self):
        p = self.page('<img hidden alt="No"><p>Fixture Brand info@fixture.invalid</p>')
        self.assertTrue(audit.address_observed(p,"info@fixture.invalid"))


class NetworkTests(unittest.TestCase):
    def test_reject_nonunicast_and_special_ports(self):
        for url in ("http://224.0.0.1/", "http://[ff02::1]/",
                    "http://[fec0::1]/", "https://fixture.invalid:8080/", "https://fixture.invalid:0/"):
            self.assertFalse(is_public_http_url(url,resolver=resolver_for(["93.184.216.34"])))
        self.assertFalse(is_public_http_url("https://fixture.invalid/",
                     resolver=resolver_for(["93.184.216.34", "224.0.0.1"])))

    def policy(self, rules):
        response = Mock(status_code=200)
        response.iter_content.return_value=[rules.encode()]
        client=Mock()
        client.get.return_value=response
        with patch.object(verifier,"_safe_same_site",return_value=True):
            return verifier._robots_policy("https://fixture.invalid/",client)

    def test_wildcard_and_conflicting_groups_conservative_deny(self):
        policy=self.policy("User-agent: *\nAllow: /\nDisallow: /private/*\n")
        self.assertFalse(policy.can_fetch(verifier.AGENT,"https://fixture.invalid/private/file"))
        self.assertTrue(policy.can_fetch(verifier.AGENT,"https://fixture.invalid/contact"))
        policy=self.policy("User-agent: WebactueelLeadscanner\nAllow: /\n"
                           "User-agent: WebactueelLeadscanner\nDisallow: /locked\n")
        self.assertFalse(policy.can_fetch(verifier.AGENT,"https://fixture.invalid/locked"))

    def test_origin_and_path_redirects_stopped_before_request(self):
        policy=self.policy("User-agent: *\nDisallow: /private\n")
        for dest in ("https://fixture.invalid/private","https://www.fixture.invalid/contact",
                     "http://fixture.invalid/contact"):
            client=Mock()
            response=Mock(status_code=302,headers={"Location":dest})
            client.get.return_value=response
            reasons=[]
            with patch.object(verifier,"_safe_same_site",return_value=True):
                self.assertIsNone(verifier._get("https://fixture.invalid/","fixture.invalid",client,
                                  diagnostic=reasons.append,policy=policy,
                                  robots_base="https://fixture.invalid/"))
            self.assertEqual(reasons,["robots_disallowed_redirect"])
            client.get.assert_called_once()
        self.assertFalse(verifier.robots_allows(True,"https://fixture.invalid/","https://www.fixture.invalid/"))

    def test_publication_guard_never_follows_unapproved_origin(self):
        client=Mock()
        guard=audit.GuardedSession(client,True,"fixture.invalid","https://fixture.invalid/")
        with self.assertRaises(requests.RequestException):
            guard.get("https://www.fixture.invalid/contact")
        client.get.assert_not_called()
