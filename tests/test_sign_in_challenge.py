"""Only a real CAPTCHA box or a code field counts as a challenge."""

from __future__ import annotations

import copy
import unittest

from ninova_mcp.client import SignInChallengeError
from ninova_mcp.sign_in_challenge import find_challenge

# The fields of the İTÜ sign-on form in December 2026, and words that must not alarm.
TODAY = """<form>
<input type="hidden" name="ctl00$ContentPlaceHolder1$hfVerifier"><input type="hidden" name="ctl00$ContentPlaceHolder1$hfCode">
<input type="text" name="ctl00$ContentPlaceHolder1$tbUserName"><input type="password" name="ctl00$ContentPlaceHolder1$tbPassword">
<input type="submit" name="ctl00$ContentPlaceHolder1$btnLogin">
<p>Doğrulama kodu, SMS, captcha ve two-factor hakkında duyuru</p></form>"""


class FindChallengeTests(unittest.TestCase):
    def test_todays_form_has_no_challenge(self) -> None:
        self.assertIsNone(find_challenge(TODAY))
        self.assertIsNone(find_challenge(""))

    def test_captcha_elements(self) -> None:
        for extra in (
            '<div class="g-recaptcha"></div>', '<div class="cf-turnstile"></div>',
            '<iframe src="https://newassets.hcaptcha.com/x"></iframe>',
            '<script src="https://www.google.com/recaptcha/api.js"></script>',
            '<input type="text" name="ctl00$tbCaptcha">', '<input name="txtGuvenlikKodu">',
        ):
            with self.subTest(extra=extra):
                self.assertEqual(find_challenge(TODAY + extra), "captcha")

    def test_code_fields(self) -> None:
        for extra in (
            '<input type="text" name="tbOtp">', '<input id="SmsKodu">', '<input type="tel" name="DogrulamaKodu">',
            '<input autocomplete="one-time-code" name="x">', '<input name="verification_code">',
        ):
            with self.subTest(extra=extra):
                self.assertEqual(find_challenge(TODAY + extra), "second_factor")
        self.assertIsNone(find_challenge('<input type="hidden" name="SmsKodu">'))

    def test_the_error_survives_a_copy(self) -> None:
        error = SignInChallengeError("captcha", password_sent=False)
        self.assertEqual((str(copy.copy(error)), copy.copy(error).challenge), (str(error), "captcha"))


if __name__ == "__main__":
    unittest.main()
