"""Tests for the grounded-answer checker. Run: python3 -m unittest -v"""

import unittest

from grounded_checker import check_grounded

SOURCE = (
    "PostPilot costs ₹1,999 per month. It writes LinkedIn posts in the "
    "customer's voice and emails them for approval. Meera Nair founded "
    "PostPilot in Bengaluru in 2026."
)


class TestGroundedChecker(unittest.TestCase):
    def test_fully_grounded_answer_passes(self):
        answer = (
            "PostPilot costs ₹1,999 per month and writes LinkedIn posts in "
            "the customer's voice."
        )
        result = check_grounded(SOURCE, answer)
        self.assertTrue(result.grounded, result.to_dict())
        self.assertEqual(result.unsupported_claims, [])

    def test_changed_number_is_flagged(self):
        # Token overlap alone would pass this: only the number changed.
        # The deterministic number check must catch it.
        answer = "PostPilot costs ₹3,500 per month."
        result = check_grounded(SOURCE, answer)
        self.assertFalse(result.grounded)
        self.assertEqual(len(result.unsupported_claims), 1)
        self.assertIn("3500", result.unsupported_claims[0].reasons[0])

    def test_added_unsupported_detail_is_flagged(self):
        answer = (
            "PostPilot costs ₹1,999 per month. "
            "PostPilot also offers a free mobile app for iPhone users."
        )
        result = check_grounded(SOURCE, answer)
        self.assertFalse(result.grounded)
        flagged = [c.claim for c in result.unsupported_claims]
        self.assertEqual(len(flagged), 1)
        self.assertIn("mobile app", flagged[0])

    def test_paraphrase_passes(self):
        # Same facts, different words: must not false-flag.
        answer = (
            "For ₹1,999 monthly, PostPilot drafts LinkedIn posts in your "
            "voice and sends them by email for approval."
        )
        result = check_grounded(SOURCE, answer)
        self.assertTrue(result.grounded, result.to_dict())

    def test_empty_source_never_says_grounded(self):
        result = check_grounded("", "PostPilot costs ₹1,999 per month.")
        self.assertFalse(result.grounded)
        self.assertEqual(result.verdict, "insufficient_source")

    def test_invented_name_is_flagged(self):
        answer = "PostPilot was founded by Priya Sharma in Bengaluru."
        result = check_grounded(SOURCE, answer)
        self.assertFalse(result.grounded)
        reasons = " ".join(result.unsupported_claims[0].reasons)
        self.assertIn("priya sharma", reasons)

    def test_changed_date_is_flagged(self):
        source = "The plan renews on 21 December 2026."
        answer = "The plan renews on 25 December 2026."
        result = check_grounded(source, answer)
        self.assertFalse(result.grounded)

    def test_number_formatting_variants_pass(self):
        # ₹1,999 in the source, 1999 in the answer: same number.
        answer = "PostPilot costs 1999 per month."
        result = check_grounded(SOURCE, answer)
        self.assertTrue(result.grounded, result.to_dict())

    def test_negation_is_flagged(self):
        # Same words, opposite meaning: overlap alone passes this, so the
        # negation-flip check must catch it.
        answer = "PostPilot does not email posts for approval."
        result = check_grounded(SOURCE, answer)
        self.assertFalse(result.grounded)

    def test_antonym_swap_is_flagged(self):
        source = "PostPilot emails posts before approval."
        result = check_grounded(source, "PostPilot emails posts after approval.")
        self.assertFalse(result.grounded)

    def test_sentence_initial_invented_name_is_flagged(self):
        result = check_grounded(SOURCE, "Priya founded PostPilot in Bengaluru.")
        self.assertFalse(result.grounded)

    def test_same_date_different_format_passes(self):
        source = "The plan renews on 21 December 2026."
        result = check_grounded(source, "The plan renews on December 21, 2026.")
        self.assertTrue(result.grounded, result.to_dict())

    def test_decimal_formatting_variants_pass(self):
        result = check_grounded(SOURCE, "PostPilot costs 1999.00 per month.")
        self.assertTrue(result.grounded, result.to_dict())

    def test_empty_answer_is_not_grounded(self):
        result = check_grounded(SOURCE, "")
        self.assertFalse(result.grounded)
        self.assertEqual(result.verdict, "no_claims")
    def test_percent_is_not_a_plain_number(self):
        self.assertFalse(check_grounded("10 users joined.", "10% of users joined.").grounded)
        self.assertTrue(check_grounded("Discount is 10%.", "Discount is 10 percent.").grounded)

    def test_currency_swap_is_flagged(self):
        self.assertFalse(check_grounded("It costs $100.", "It costs ₹100.").grounded)

    def test_changed_link_is_flagged(self):
        self.assertFalse(check_grounded("See example.com for pricing.",
                                        "See example.org for pricing.").grounded)

    def test_invalid_date_is_flagged(self):
        self.assertFalse(check_grounded("Due 2026-02-28.", "Due 2026-02-30.").grounded)

    def test_k_suffix_matches_full_number(self):
        self.assertTrue(check_grounded("Price is 100000.", "Price is 100k.").grounded)

    def test_unsupported_promise_is_flagged(self):
        r = check_grounded("PostPilot costs \u20b91,999 per month.",
                           "PostPilot costs \u20b91,999 per month and is free forever.")
        self.assertFalse(r.grounded)
    def test_number_word_mismatch_is_flagged(self):
        r = check_grounded("The plan includes 5 posts.", "The plan includes six posts.")
        self.assertFalse(r.grounded)
    def test_number_word_match_passes(self):
        r = check_grounded("The plan includes 5 posts.", "The plan includes five posts.")
        self.assertTrue(r.grounded)

    def test_qualifier_flip_is_flagged(self):
        # "only" / "up to" / "more than" change the claim's meaning.
        self.assertFalse(check_grounded("Users get email support.",
                                        "Users only get email support.").grounded)
        self.assertFalse(check_grounded("Discount is 50 percent today.",
                                        "Discount is up to 50 percent today.").grounded)
        self.assertFalse(check_grounded("Call at 5 am today.",
                                        "Call at 5 pm today.").grounded)

    def test_negative_number_is_flagged(self):
        self.assertFalse(check_grounded("Temperature is 5 degrees.",
                                        "Temperature is -5 degrees.").grounded)

    def test_indian_units_match(self):
        self.assertTrue(check_grounded("Price is 100000 rupees.",
                                       "Price is 1 lakh rupees.").grounded)

    def test_currency_written_as_word_matches_symbol(self):
        self.assertTrue(check_grounded("Price is Rs. 999 per month.",
                                       "Price is ₹999 per month.").grounded)
        self.assertFalse(check_grounded("Price is Rs. 999 per month.",
                                        "Price is $999 per month.").grounded)

    def test_number_word_above_ten_is_checked(self):
        self.assertFalse(check_grounded("Discount is 20% today.",
                                        "Discount is thirty percent today.").grounded)

if __name__ == "__main__":
    unittest.main()
