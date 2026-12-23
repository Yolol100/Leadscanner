"""Every supported branch renders a grammatical slot in the approved concept."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import branch_concepts as b
import draft_generator
from draft_preview import singular_branch_map
from target_scope import DEFAULT_LEAD_KEYWORDS, requested_category_terms
from verify_official_lead import CATEGORIES


class BranchConceptTest(unittest.TestCase):
    def evidence(self, branch):
        selected=b.select(branch)
        url = "https://example.org/contact"
        service = "Onze " + b.proof_terms(branch)[0]
        action = {"webshops":"Voeg toe aan winkelwagen", "online diensten":"Boek een online consult"}.get(branch, "")
        return dict(branch=branch,**selected,company="Example",email="info@example.org",
                    source_url="https://example.org/contact",plaats="Rotterdam",naam="",
                    place_evidence="1234 AB Rotterdam | https://example.org/contact",
                    service_evidence=b.service_proof(branch, service, url),
                    action_evidence=b.action_proof(branch, action, url))
    def test_all_current_branches_same_approved_copy(self):
        self.assertEqual(set(b.SERVICE),set(singular_branch_map()) | {"bakkerijen","slagerijen","woonwinkels"})
        self.assertEqual(set(b.PROOF),set(b.SERVICE))
        self.assertEqual(len(b.SERVICE),48)
        active = {CATEGORIES[term][1] for keyword in DEFAULT_LEAD_KEYWORDS for term in requested_category_terms(keyword)}
        self.assertLessEqual(active,set(b.SERVICE))
        for branch,dienst in b.SERVICE.items():
            with self.subTest(branch=branch):
                ev=self.evidence(branch)
                row,reason=b.render_history(ev)
                self.assertIsNone(reason)
                expected=draft_generator.BODY.replace("Hallo [naam],","Hallo,",1).replace("[dienst]",dienst).replace("[plaats]","Rotterdam")
                self.assertEqual(row["body"],expected)
                self.assertEqual(row["subject"],draft_generator.SUBJECT)
                self.assertIs(row["verzendgereed"],False)
                self.assertTrue(row["body"].startswith("Hallo,\n"))
                self.assertNotRegex(row["body"],r"\[(naam|dienst|plaats)\]")
    def test_grammatical_mass_and_plural_aliases(self):
        for branch,phrase in (("delicatessenzaken","delicatessenzaak"),("bowlingcentra","bowlingcentrum"),
                              ("groenonderhoudsbedrijven","groenonderhoudsbedrijf"),
                              ("installatiebedrijven","installatiebedrijf"),("midgetgolfbanen","midgetgolfbaan"),
                              ("cv-installateurs","verwarmingsinstallateur")):
            self.assertEqual(b.select(branch)["dienst"],phrase)
    def test_specific_first_party_evidence_and_default_branches(self):
        url = "https://example.org/contact"
        cases = {
            "bakkerijen": ("Onze bakkerij.", "Een bakkerij naast ons.", "Onze bakkerij-klanten.", "Onze bakkerijsoftware."),
            "slagerijen": ("Onze slagerij.", "De slager om de hoek.", "Onze slagerij klanten.", "Onze slagerijsoftware."),
            "woonwinkels": ("Onze meubelwinkel.", "Onze woonwinkel.", "We bezoeken een meubelwinkel.", "Ons meubelwinkeladvies."),
            "delicatessenzaken": ("Onze delicatessenzaak.", "Onze speciaalzaak.", "Een delicatessenzaak is onze leverancier."),
            "cv-installateurs": ("Onze cv-installateur.", "Onze ketel.", "Wij verkopen een warmtepomp."),
            "speeltuinen": ("Onze indoor speeltuin.", "Onze speeltuin.", "Onze speeltuin is buiten."),
            "groenonderhoudsbedrijven": ("Ons groenonderhoudsbedrijf.", "Ons gazon.", "Wij maaien."),
            "juweliers": ("Onze juwelierszaak.", "Onze sieraden.", "Wij bezoeken een juwelier."),
            "restaurants": ("Ons restaurant.", "Ons restaurantgids.", "Onze restaurant-gids.", "Niet ons restaurant.", "Ons. Restaurant."),
            "online diensten": ("Ons online consult.", "Wij bespreken een online sessie van een partner."),
            "webshops": ("Onze webshop.", "Onze winkelwagen.", "Wij adviseren over een webshop."),
        }
        for branch,(positive,*negative) in cases.items():
            with self.subTest(branch=branch):
                proof = b.service_proof(branch,positive,url)
                self.assertIsNotNone(proof)
                self.assertIn(proof["excerpt"],positive)
                for text in negative:
                    self.assertIsNone(b.service_proof(branch,text,url),text)

    def test_online_extra_action_and_provenance(self):
        for branch in ("webshops","online diensten"):
            ev = self.evidence(branch)
            self.assertIsNone(b.render_history(dict(ev,action_evidence=None))[0])
            self.assertIsNone(b.render_history(dict(ev,action_evidence={"excerpt":"Boek een online consult","source_url":"https://elsewhere.example"}))[0])
            self.assertIs(b.render_history(ev)[0]["verzendgereed"],False)

    def test_unknown_or_mismatched_or_tampered_evidence_blocks(self):
        self.assertIsNone(b.select("unverifiable"))
        ev=self.evidence("restaurants")
        for change in ({"dienst":"bloemist"},{"branch":"bloemisten"},{"template_id":"old-version"},
                       {"naam":"Guessed"},{"plaats":"[plaats]"},{"plaats":"Rotterdam\nOther"},
                       {"place_evidence":"1234 AB Breda | https://example.org/contact"},
                       {"service_evidence":{"term":"restaurant","source_url":"https://elsewhere.example","excerpt":"x"}}):
            self.assertIsNone(b.render_history(dict(ev,**change))[0])
        self.assertNotIn("training",b.proof_terms("personal trainers"))


if __name__=="__main__":unittest.main()
