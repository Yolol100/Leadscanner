"""Every supported branch renders a grammatical slot in the approved concept."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import branch_concepts as b
import draft_generator
from draft_preview import singular_branch_map


class BranchConceptTest(unittest.TestCase):
    def evidence(self, branch):
        selected=b.select(branch)
        return dict(branch=branch,**selected,company="Example",email="info@example.org",
                    source_url="https://example.org/contact",plaats="Rotterdam",naam="",
                    place_evidence="1234 AB Rotterdam | https://example.org/contact",
                    service_evidence={"term":b.proof_terms(branch)[0],"excerpt":"Proof "+b.proof_terms(branch)[0],
                                      "source_url":"https://example.org/contact"})
    def test_all_current_branches_same_approved_copy(self):
        self.assertEqual(set(b.SERVICE),set(singular_branch_map()))
        self.assertEqual(len(b.SERVICE),45)
        for branch,dienst in b.SERVICE.items():
            with self.subTest(branch=branch):
                ev=self.evidence(branch)
                row,reason=b.render_history(ev)
                self.assertIsNone(reason)
                expected=draft_generator.BODY.replace("Hallo [naam],","Hallo,",1).replace("[dienst]",dienst).replace("[plaats]","Rotterdam")
                self.assertEqual(row["body"],expected)
                self.assertEqual(row["subject"],draft_generator.SUBJECT)
                self.assertTrue(row["body"].startswith("Hallo,\n"))
                self.assertNotRegex(row["body"],r"\[(naam|dienst|plaats)\]")
    def test_grammatical_mass_and_plural_aliases(self):
        for branch,phrase in (("delicatessenzaken","delicatessenzaak"),("bowlingcentra","bowlingcentrum"),
                              ("groenonderhoudsbedrijven","groenonderhoudsbedrijf"),
                              ("installatiebedrijven","installatiebedrijf"),("midgetgolfbanen","midgetgolfbaan"),
                              ("cv-installateurs","verwarmingsinstallateur")):
            self.assertEqual(b.select(branch)["dienst"],phrase)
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
