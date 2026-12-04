"""Shadow diagnostics, scope, negative controls, and no production promotion."""
import copy
import json
import unittest
from unittest.mock import Mock, patch
import email_publication_audit as audit
import email_proof_canary as proof
import identity_diagnostic as ident
import leads_chat_command as cmd
from test_email_proof_canary import record
from test_leads_chat_command import versioned_event,history_row

SITE="https://fixture.invalid/"
ORG={"@context":"https://schema.org","@type":"Organization",
     "name":"Fixture Trading","legalName":"Different Legal B.V.","url":SITE}
BRAND='<meta property="og:site_name" content="Fixture Trading"><img class="logo" alt="Fixture Trading logo" src="/logo.svg">'
REC=dict(company="Different Legal B.V.",website=SITE)


def html(node, brand=BRAND):
    return '<script type="application/ld+json">'+json.dumps(node)+'</script>'+brand


def signal(raw, rec=REC):
    page=audit.PublicationHTML()
    page.feed(raw)
    return ident.organization_signal(raw,page,rec)


class IdentitySignalTests(unittest.TestCase):
    def test_trade_name_and_legal_name_shadow_only(self):
        raw=html(ORG)
        page=audit.PublicationHTML()
        page.feed(raw)
        self.assertFalse(audit.independent_identity(page,REC["company"]))
        self.assertTrue(signal(raw))
        self.assertFalse(audit.address_observed(page,"info@fixture.invalid"))

    def test_graph_and_visible_brand(self):
        node=dict(ORG)
        node.pop("@context")
        graph={"@context":"https://schema.org","@graph":[node,{"@type":"WebSite","url":SITE}]}
        self.assertTrue(signal(html(graph, '<meta property="og:site_name" content="Fixture Trading"><h1>Fixture Trading</h1>')))
        self.assertFalse(signal(html(graph,"<h1>Fixture Trading</h1>")))

    def test_no_alias_only_no_external_no_person(self):
        for modified in (
            dict(ORG,url="https://other.invalid/"),
            dict(ORG,url="https://fixture.invalid:8443/"),
            dict(ORG,url="https://fixture.invalid/about"),
            dict(ORG,**{"@type":"Person"}),
            dict(ORG,**{"@context":"https://evil.invalid/schema"}),
            dict(ORG,legalName="Other Legal BV"),
        ):
            self.assertFalse(signal(html(modified)))
        self.assertFalse(signal(html(ORG,'<meta property="og:site_name" content="Wrong Brand">'+BRAND)))
        self.assertFalse(signal(html(ORG,'<meta property="og:site_name" content="Fixture Trading">')))
        self.assertFalse(signal(html(ORG),dict(REC,company="Different Legal 2 B.V.")))

    def test_conflicting_nodes_nested_and_hidden(self):
        self.assertFalse(signal(html([ORG,dict(ORG,name="Other Trading",legalName="Other Legal")])))
        self.assertFalse(signal(html({"@context":"https://schema.org","@type":"WebSite","publisher":ORG})))
        self.assertFalse(signal("<template>"+html(ORG)+"</template>"))
        self.assertFalse(signal(html(ORG).replace('type="application/ld+json"','type="application/ld+json" src="/thirdparty.js"')))
        self.assertFalse(signal(html(ORG).replace('"name":','"name":"Wrong","name":')))
        self.assertFalse(signal(html(ORG).replace('"url":','"padding":"'+("a"*64001)+'","url":')))
        self.assertFalse(signal(html(ORG)*13))


class BenchmarkTests(unittest.TestCase):
    def test_stratified_new_sample_disjoint_from_prior_canary(self):
        rows=[dict(record_key="fixture"+str(i),company="Brand "+str(i)) for i in range(2097)]
        original={}
        statuses=(["BLOCKED"]*107+["BLOCKED"]*96+["NOT_OBSERVED"]*7+["SUPPRESSED"]*321+["PUBLISHED"]*1566)
        for i,r in enumerate(rows):
            reason=("contact_identity_address_unconfirmed" if i<89 else
                    "homepage_identity_unverified" if i<107 else "fixture")
            original[r["record_key"]]=dict(status=statuses[i],reason=reason)
        prior={x["record_key"] for x in proof.choose_sample(rows,original,{})}
        sample=proof.choose_benchmark(rows,original,{})
        self.assertTrue(prior.isdisjoint(x["record_key"] for x in sample))
        self.assertEqual([x["benchmark_role"] for x in sample],
                         ["contact_gap","contact_gap","homepage_gap","historical_positive","historical_positive"])

    def test_same_page_shadow_does_not_change_blocked_results(self):
        sample=[dict(record(i),company="Different Legal B.V." if i==0 else "Other Brand "+str(i),
                     benchmark_role=("contact_gap" if i<2 else "homepage_gap" if i==2 else "historical_positive"))
                for i in range(5)]
        raw=html(ORG)+ '<p>info@fixture.invalid</p>'
        def observe(r,*,contact_identity_fallback,evidence_observer):
            page=audit.PublicationHTML()
            page.feed(raw)
            evidence_observer("homepage",raw,page)
            return audit.result("BLOCKED","homepage_identity_unverified",SITE,1)
        state=(["fixture"],[],[])
        with patch.object(proof,"select_benchmark",return_value=sample), \
                patch.object(ident,"corroborated_labels",wraps=ident.corroborated_labels) as parse:
            out=proof.run_sample(lambda:copy.deepcopy(state),lambda batch:[
                proof.unobserved_view() for _ in batch],observe=observe,
                suppression_check=lambda r,s:False,benchmark=True)
        self.assertEqual(out["outcomes"],{"BLOCKED":5})
        self.assertEqual(out["strata"]["contact_gap"]["extra_identity_with_exact_address"],1)
        self.assertEqual(out["mismatched_name_checks"],20)
        self.assertEqual(parse.call_count,5)
        # A mismatched-name check can recognize the known label when the
        # synthetic page is deliberately reused for other records. Never
        # convert the resulting signal into an approval.
        self.assertEqual(out["candidate_promotions"],0)
        self.assertEqual(out["private_writes"],0)
        self.assertEqual(out["independently_adjudicated_labels"],0)
        self.assertNotIn("fixture.invalid",str(out))

    def test_no_network_when_suppressed(self):
        sample=[dict(record(i),benchmark_role="contact_gap") for i in range(5)]
        worker=Mock()
        with patch.object(proof,"select_benchmark",return_value=sample):
            out=proof.run_sample(lambda:([],[],[]),Mock(),observe=worker,
                    suppression_check=lambda r,s:True,benchmark=True)
        self.assertEqual(out["outcomes"],{"SUPPRESSED":5})
        self.assertEqual(out["candidate_promotions"],0)
        worker.assert_not_called()

    def test_explicit_benchmark_owner_once_and_successful_source(self):
        def ev(mode,c,i):
            return versioned_event(mode,request_id="r-"+c*32,comment_id=i)
        events=[ev(cmd.EMAIL_FRESH_MODE,"a",495),ev(cmd.EMAIL_GAP_MODE,"b",496),
                ev(proof.MODE,"c",497),ev(proof.RECOVERY_MODE,"d",498)]
        current=ev(proof.BENCHMARK_MODE,"e",500)
        rows=[history_row(x) for x in events]
        self.assertFalse(cmd.authorize_once(current,rows[:-1]+[history_row(current)]))
        self.assertTrue(cmd.authorize_once(current,rows+[history_row(current)]))
        self.assertFalse(cmd.authorize_once(current,rows+[history_row(current)],attempt=2))
        later=ev(proof.BENCHMARK_MODE,"f",501)
        self.assertFalse(cmd.authorize_once(later,rows+[history_row(current),history_row(later)]))
        receipt=dict(id=proof.BENCHMARK_SOURCE_RUN,head_sha=proof.BENCHMARK_SOURCE_SHA,
                     event="issue_comment",run_attempt=1,status="completed",conclusion="success")
        proof.verify_benchmark_source(lambda _:receipt)
        with self.assertRaisesRegex(RuntimeError,"identity_benchmark_history"):
            proof.verify_benchmark_source(lambda _:dict(receipt,conclusion="failure"))
