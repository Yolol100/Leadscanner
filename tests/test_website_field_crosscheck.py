import unittest
from probe_website_field_crosscheck import record, evaluate, phone


def feature(id, name="Fixture", site=None, street="Teststraat 1", code="1234 AB",
            town="Delft", tel="+31151234567", status="open"):
    return {"id":id, "properties":{"names":{"primary":name}, "websites":site,
            "addresses":[{"country":"NL","locality":town,"postcode":code,"freeform":street}],
            "phones":[tel], "operating_status":status}}


class WebsiteCrosscheckTests(unittest.TestCase):
    def test_positive_signals_and_no_negative_proof(self):
        current = [record(feature("a")), record(feature("b", site=["https://fixture.invalid"])),
                   record(feature("c", name="Other", street="Other 2",tel="+31159876543")),
                   record(feature("d", name="Historical",street="Test 3",tel="+31151111111"))]
        old = [record(feature("d", name="Historical",street="Test 3",tel="+31151111111",
                              site=["https://old.invalid"]))]
        x=evaluate(current,old)
        self.assertEqual(x["without_listed_website"],3)
        self.assertEqual(x["same_name_exact_address_reference"],1)
        self.assertEqual(x["same_name_phone_town_reference"],1)
        self.assertEqual(x["previous_same_id_name_reference"],1)
        self.assertEqual(x["any_conflicting_reference"],2)
        self.assertEqual(x["no_reference_detected"],1)

    def test_closed_or_malformed_is_not_positive_reference(self):
        rows=[record(feature("a")),record(feature("b",site=["https://fixture.invalid"],status="permanently_closed")),
              record(feature("c",site=["not-a-url"]))]
        x=evaluate(rows,[])
        self.assertEqual(x["without_listed_website"],1)
        self.assertEqual(x["any_conflicting_reference"],0)

    def test_same_id_current_and_changed_name_previous(self):
        a=record(feature("a"))
        b=record(feature("a",name="Renamed",site=["https://fixture.invalid"]))
        x=evaluate([a,b],[b])
        self.assertEqual(x["same_id_reference"],1)
        self.assertEqual(x["previous_same_id_name_reference"],0)

    def test_phone_and_identity_rules(self):
        self.assertEqual(phone("015-1234567"),phone("+31 15 1234567"))
        self.assertEqual(phone("0031 15 1234567"),phone("+31151234567"))
        self.assertEqual(phone("ext 123"),"")
        self.assertEqual(phone("+441234567890"),"")
        a=record(feature("a"))
        b=record(feature("b",name="Other",site=["https://fixture.invalid"]))
        self.assertEqual(evaluate([a,b],[])["any_conflicting_reference"],0)
