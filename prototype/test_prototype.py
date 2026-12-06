# -*- coding: utf-8 -*-
"""
Unit tests for the RC-PDG enumeration-based verification prototype.

Run:

    python test_prototype.py            # or: python -m unittest -v

Takes about 30 s; almost all of it is the multirate soundness test,
which enumerates 177,147 executions. Everything else finishes in a
few seconds.
"""

import unittest

import rcpdg_prototype as P

# (baseline candidates, retained) per benchmark, matching Table IV of
# the paper and the measured-results table in this directory's README.
COUNTS = {
    "pc_basic": (6, 5),
    "multirate": (15, 6),
    "sample_race": (6, 5),
    "double_buf": (6, 2),
    "stale_read": (7, 3),
    "freshness_check": (7, 2),
    "mode_residual": (6, 1),
    "mode_clear": (6, 0),
    "queue_backlog": (9, 5),
}


class TestStaticCounts(unittest.TestCase):
    """Static pruning must reproduce the published per-benchmark counts."""

    def test_base_and_kept_counts(self):
        for mk in P.BENCHMARKS:
            sc = mk()
            base, feasible, _ = P.static_analysis(sc)
            self.assertEqual((len(base), len(feasible)), COUNTS[sc.name],
                             sc.name)


class TestPairedSemantics(unittest.TestCase):
    """The paired benchmarks isolate one semantic each (Table IV)."""

    def test_race_retained_only_under_sampling(self):
        """SR vs DB: the same-time write/read edge lives only under
        sampling semantics; double buffering makes writes visible
        strictly after completion, so the edge is provably dead."""
        _, f_sr, _ = P.static_analysis(P.bench_sample_race())
        _, f_db, _ = P.static_analysis(P.bench_double_buf())
        race = ("Tp#0", "Tc#0", "b")
        self.assertIn(race, f_sr)
        self.assertNotIn(race, f_db)

    def test_freshness_prunes_exactly_the_stale_edge(self):
        """StR vs FrC: the enforced age check removes exactly one edge,
        the read of a one-producer-period-old value; payload rejection
        itself is outside the dependence."""
        _, f_str, _ = P.static_analysis(P.bench_stale_read())
        _, f_frc, _ = P.static_analysis(P.bench_freshness_check())
        killed = f_str - f_frc
        self.assertEqual(len(killed), 1)
        (w, r, b), = killed
        self.assertTrue(w.startswith("Tp#"))
        self.assertTrue(r.startswith("Tc#"))
        self.assertEqual(b, "b")

    def test_clear_on_switch_prunes_cross_mode_edge(self):
        """MoR vs MoC: without clearing, the pre-switch residual value
        persists into the next mode; with clear-on-switch nothing
        survives."""
        _, f_mor, _ = P.static_analysis(P.bench_mode_residual())
        _, f_moc, _ = P.static_analysis(P.bench_mode_clear())
        self.assertEqual(len(f_mor), 1)
        self.assertEqual(f_moc, set())


class TestSoundnessFast(unittest.TestCase):
    """Edge-level invariant (Eq. 1): zero misses on the eight small
    benchmarks (multirate is covered separately below)."""

    def test_zero_misses(self):
        for mk in P.BENCHMARKS:
            if mk is P.bench_multirate:
                continue
            res = P.verify(mk(), verbose=False)
            self.assertEqual(res["soundness_misses"], 0, res["scenario"])


class TestSoundnessMultirate(unittest.TestCase):
    """Slow (~25 s): enumerates 177,147 executions of the paper's
    running example and checks the edge-level invariant at all
    40 contexts."""

    def test_zero_misses_multirate(self):
        res = P.verify(P.bench_multirate(), verbose=False)
        self.assertEqual(res["soundness_misses"], 0)


class TestQueryLevel(unittest.TestCase):
    """Query-level obligation (Eq. 2): realized contamination inside the
    horizon must be contained in the predicted impact set."""

    def test_zero_misses_small(self):
        for mk in (P.bench_sample_race, P.bench_double_buf,
                   P.bench_stale_read, P.bench_mode_clear):
            res = P.query_level_check(mk(), verbose=False)
            self.assertEqual(res["query_misses"], 0, res["scenario"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
