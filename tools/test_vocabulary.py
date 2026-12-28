"""Unit tests for the daemon's vocabulary policy: the app sends every term, this decides the hint.

Run: python3 -m unittest tools.test_vocabulary -v
No model, no network, no port.

The app emits one term per line (Ling.swift vocabularyPrompt) and bounds only the payload
(vocabularyPayloadLimit = 32_768 bytes); a term may contain spaces and commas inside parentheses
(`Morpho (heard as 莫拉, 莫法)`). The hint budget is adaptive, derived from the segment duration so
the hint's latency stays a small share of the segment; whole-term truncation still governs every
budget. At 8 s the added hint latency over the old 198-char daemon must stay under 300 ms (measured
0.288 ms per char), and every duration must stay under 20% of the segment (conservative 0.60).
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from asr_service import vocabulary


def realistic_terms(n):
    return ["Word%03d (heard as 词%03d)" % (i, i) for i in range(n)]


def two_heard_form_terms(n):
    return ["Morpho%03d (heard as 莫拉, 莫法)" % i for i in range(n)]


def latency_share(budget, seconds):
    return vocabulary.hint_ms(budget) / (seconds * 1000.0)


class Terms(unittest.TestCase):
    def test_a_comma_inside_parentheses_stays_one_term(self):
        prompt = "Morpho (heard as 莫拉, 莫法)\nPendle"
        self.assertEqual(vocabulary.terms(prompt), ["Morpho (heard as 莫拉, 莫法)", "Pendle"])
        ctx, offered, used = vocabulary.context(prompt)
        self.assertEqual(ctx, "Morpho (heard as 莫拉, 莫法) Pendle")
        self.assertEqual((offered, used), (2, 2))

    def test_blank_lines_are_not_offered_and_edges_are_trimmed(self):
        # A wrong count here (counting blank lines as terms, or splitting on the space inside a
        # term) changes the numbers the daemon reports to the app.
        prompt = "\n  Aave  \n\n\r\n  Morpho (heard as 莫拉, 莫法) \n\n"
        self.assertEqual(vocabulary.terms(prompt), ["Aave", "Morpho (heard as 莫拉, 莫法)"])
        ctx, offered, used = vocabulary.context(prompt)
        self.assertEqual((ctx, offered, used), ("Aave Morpho (heard as 莫拉, 莫法)", 2, 2))
        self.assertEqual(vocabulary.context(None), (None, 0, 0))
        self.assertEqual(vocabulary.context("   \n\n"), (None, 0, 0))


class AdaptiveBudget(unittest.TestCase):
    def test_budget_for_8s_lands_in_the_target_range(self):
        # The 8 s target: enough whole terms to be useful (at least ~40 two-heard-form terms) while
        # the measured hint delta over the old 198-char daemon stays under the 300 ms bar.
        budget = vocabulary.budget_for(8)
        self.assertEqual(budget, vocabulary.budget_for(vocabulary.DEFAULT_SEGMENT_SECONDS))
        terms = two_heard_form_terms(300)
        _, _, used = vocabulary.context("\n".join(terms), segment_seconds=8)
        self.assertGreaterEqual(used, 40)
        self.assertLessEqual(budget, vocabulary.BASELINE_HINT_CHARS
                             + vocabulary.HINT_DELTA_BAR_MS / vocabulary.HINT_MS_PER_CHAR_MEASURED)

    def test_budget_for_30s_is_larger_than_8s_and_capped(self):
        self.assertGreater(vocabulary.budget_for(30), vocabulary.budget_for(8))
        self.assertLessEqual(vocabulary.budget_for(30), vocabulary.CEILING)
        self.assertEqual(vocabulary.budget_for(30), vocabulary.CEILING)

    def test_hint_delta_at_8s_stays_under_the_300ms_bar(self):
        # The bar that matters: the new daemon's hint may add at most 300 ms over the old 200-char
        # cut at the app's 8 s segment, using the calibrated slope (0.288 ms/char).
        budget = vocabulary.budget_for(8)
        self.assertLessEqual(vocabulary.hint_delta_ms(budget), vocabulary.HINT_DELTA_BAR_MS)
        # A regression to the old 0.17 share (2,080 chars at 8 s) is over the bar, so raising the
        # share back fails the assertion above.
        old_share_budget = int((8000 * 0.17 - vocabulary.HINT_FIXED_MS) // vocabulary.HINT_MS_PER_CHAR)
        self.assertEqual(old_share_budget, 2080)
        self.assertGreater(vocabulary.hint_delta_ms(old_share_budget), vocabulary.HINT_DELTA_BAR_MS)

    def test_latency_guard_stays_under_20_percent_of_the_segment(self):
        # The guard: the estimated hint latency must stay <= 20% of the segment at every duration,
        # using the conservative 0.60 ms/char slope.
        # Raising CEILING far past the target fails this at 30 s (10,000 chars -> 6,112 ms > 6,000).
        for seconds in (2, 4, 8, 15, 30):
            budget = vocabulary.budget_for(seconds)
            estimated = vocabulary.HINT_FIXED_MS + vocabulary.HINT_MS_PER_CHAR * budget
            self.assertLessEqual(
                estimated, 0.20 * seconds * 1000,
                "s=%s budget=%s estimated=%.1f ms exceeds 20%% of %.0f ms" % (
                    seconds, budget, estimated, seconds * 1000))

    def test_floor_applies_to_very_short_segments(self):
        self.assertEqual(vocabulary.budget_for(0.5), vocabulary.FLOOR)
        self.assertEqual(vocabulary.budget_for(0), vocabulary.FLOOR)
        self.assertEqual(vocabulary.budget_for(2), vocabulary.FLOOR)

    def test_context_defaults_to_the_8s_budget(self):
        terms = two_heard_form_terms(300)
        payload = "\n".join(terms)
        self.assertEqual(vocabulary.context(payload), vocabulary.context(payload, segment_seconds=8))

    def test_explicit_budget_still_overrides_the_duration(self):
        self.assertEqual(vocabulary.context("x" * 40, budget=40), ("x" * 40, 1, 1))
        self.assertEqual(vocabulary.context("x" * 41, budget=40), (None, 1, 0))


class AdaptiveDelivery(unittest.TestCase):
    """The 300-term list is cut to the segment's budget, whole terms only, latency under 20%."""

    def test_300_terms_on_8s_degrades_to_the_budget(self):
        terms = two_heard_form_terms(300)
        payload = "\n".join(terms)
        self.assertEqual(len(payload), 8399)
        budget = vocabulary.budget_for(8)
        ctx, offered, used = vocabulary.context(payload, segment_seconds=8)
        self.assertEqual(offered, 300)
        self.assertLess(used, offered)
        self.assertEqual(ctx, " ".join(terms[:used]))
        # Used characters land within one term of the budget, never a fragment.
        self.assertLessEqual(len(ctx), budget)
        self.assertGreater(len(ctx) + len(terms[used]), budget)  # the next whole term would not fit
        self.assertLessEqual(budget - len(ctx), len(terms[used]))
        # A useful number of terms still fits, and the measured hint delta over the old 198-char
        # daemon stays under the 300 ms bar at 8 s.
        self.assertGreaterEqual(used, 40)
        self.assertLessEqual(vocabulary.hint_delta_ms(budget), vocabulary.HINT_DELTA_BAR_MS)
        # Latency stays under 20% of the 8 s segment (not the ~4.2 s a 32,768-char budget cost).
        self.assertLessEqual(vocabulary.hint_ms(len(ctx)), 0.20 * 8 * 1000)

    def test_300_terms_on_30s_uses_more_characters_than_on_8s(self):
        payload = "\n".join(two_heard_form_terms(300))
        ctx8, _, used8 = vocabulary.context(payload, segment_seconds=8)
        ctx30, _, used30 = vocabulary.context(payload, segment_seconds=30)
        self.assertGreater(len(ctx30), len(ctx8))
        self.assertGreater(used30, used8)

    def test_whole_term_cut_holds_at_every_computed_budget(self):
        terms = two_heard_form_terms(300)
        payload = "\n".join(terms)
        for seconds in (2, 4, 8, 15, 30):
            budget = vocabulary.budget_for(seconds)
            ctx, offered, used = vocabulary.context(payload, segment_seconds=seconds)
            self.assertEqual(offered, 300)
            self.assertLessEqual(len(ctx), budget)
            # Exact reconstruction from whole terms proves no fragment of the next term leaked in.
            self.assertEqual(ctx, " ".join(terms[:used]))
            self.assertTrue(ctx.endswith(terms[used - 1]))
            if used < 300:
                self.assertGreater(len(ctx) + len(terms[used]), budget)

    def test_offered_and_used_differ_only_when_terms_are_dropped(self):
        terms = ["词%03d" % i for i in range(400)]
        ctx, offered, used = vocabulary.context("\n".join(terms), budget=200)
        self.assertEqual(offered, 400)
        self.assertEqual(ctx, " ".join(terms[:used]))
        self.assertLess(used, offered)


class Truncation(unittest.TestCase):
    """Above the budget, the cut lands on a whole term and the counts say what happened."""

    def test_a_long_list_is_cut_at_a_whole_term_never_mid_term(self):
        # Small explicit budget: each term is 10 characters, the budget holds three of them plus two
        # separators (32 <= 35), and the fourth would end at 43. A character cut would leave a
        # fragment of the fourth term.
        terms = ["term-%02d-%s" % (i, "x" * 2) for i in range(30)]
        for term in terms:
            self.assertEqual(len(term), 10)
        ctx, offered, used = vocabulary.context("\n".join(terms), budget=35)
        self.assertEqual((offered, used), (30, 3))
        self.assertEqual(ctx, " ".join(terms[:3]))
        self.assertLessEqual(len(ctx), 35)
        self.assertEqual(ctx.split(" "), terms[:3])  # every kept piece is a whole term

    def test_a_term_longer_than_the_budget_is_dropped_not_split(self):
        # Dropped alone: the term that cannot fit is skipped, and the rest of the list still goes.
        # This used to `break`, so one over-long term at the head (the app sends most-recently-used
        # first) discarded every other term the user had.
        long_term = "长" * 41
        ctx, offered, used = vocabulary.context(long_term + "\nPendle", budget=40)
        self.assertEqual((ctx, offered, used), ("Pendle", 2, 1))
        # Order-independent: the same two terms either way round keep the one that fits.
        self.assertEqual(vocabulary.context("Pendle\n" + long_term, budget=40), ("Pendle", 2, 1))
        # The real 8 s budget with a term far over it.
        self.assertEqual(vocabulary.context("x" * 3000 + "\nPendle", segment_seconds=8),
                         ("Pendle", 2, 1))
        # Nothing fits at all: still no fragment, and no crash.
        self.assertEqual(vocabulary.context("x" * 3000 + "\ny" * 0, segment_seconds=8),
                         (None, 1, 0))

    def test_exact_budget_edge_keeps_the_term_and_one_over_drops_it(self):
        term = "x" * 40
        self.assertEqual(vocabulary.context(term, budget=40), (term, 1, 1))
        self.assertEqual(vocabulary.context("x" * 41, budget=40), (None, 1, 0))
        self.assertEqual(vocabulary.context("x" * (vocabulary.CEILING + 1), segment_seconds=30),
                         (None, 1, 0))

    def test_the_budget_boundary_counts_the_space_between_terms(self):
        first, second = "a" * 199, "b"
        # 199 + 1 space + 1 = 201 > 200: the second term does not fit and nothing is split.
        self.assertEqual(vocabulary.context(first + "\n" + second, budget=200), (first, 2, 1))
        # 198 + 1 + 1 = 200: exactly the budget, both kept.
        first = "a" * 198
        self.assertEqual(vocabulary.context(first + "\n" + second, budget=200), (first + " " + second, 2, 2))

    def test_offered_counts_terms_never_split_pieces(self):
        prompt = "Morpho (heard as 莫拉, 莫法)\nAave,Curve、Uniswap;Pendle\nUniswap"
        ctx, offered, used = vocabulary.context(prompt)
        self.assertEqual(offered, 3)  # not 3 + 4 split pieces
        self.assertEqual(used, 3)
        self.assertEqual(ctx, "Morpho (heard as 莫拉, 莫法) Aave,Curve、Uniswap;Pendle Uniswap")


if __name__ == "__main__":
    unittest.main()
