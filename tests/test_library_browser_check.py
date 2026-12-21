"""The catalog's Turnstile page is reported as such, not as a path error."""

import unittest

from ninova_mcp import library_account
from ninova_mcp.library_client import LibraryClient, LibraryError

URL = "https://katalog.kutuphane.itu.edu.tr/ts-verify?r=/client/tr_TR/default/"


class BrowserCheckTests(unittest.TestCase):
    def test_account_reports_the_browser_check(self):
        with self.assertRaisesRegex(library_account.LibraryAccountError, "browser check"):
            library_account._validate_url(URL)

    def test_catalog_reports_the_browser_check(self):
        with self.assertRaisesRegex(LibraryError, "browser check"):
            LibraryClient()._validate_url(URL)


if __name__ == "__main__":
    unittest.main()
