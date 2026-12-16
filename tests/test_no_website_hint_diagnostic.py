import unittest
from unittest.mock import Mock, patch

from no_website_hint_diagnostic import _http_code


class HintDiagnosticTests(unittest.TestCase):
    def test_http_errors_are_fixed_codes(self):
        for code in (400, 401, 403, 404, 409, 429, 500, 502, 503, 504):
            self.assertEqual(_http_code(Mock(status_code=code)), "HTTP_" + str(code))

    def test_unexpected_http_code_is_generic(self):
        self.assertEqual(_http_code(Mock(status_code=418)), "HTTP_OTHER")


if __name__ == "__main__":
    unittest.main()
