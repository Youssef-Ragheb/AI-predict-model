"""Evidence gate: hand calculations, each condition alone, and simulated error rates."""

from dataclasses import replace
import math

import numpy as np
import pytest

from gate_simulation import BASE, first_pass, gain_paths
from rob_run.backtesting.simulators import biased_probabilities, sector_probabilities
from rob_run.domain.wheels import GameRuleConfig, SectorDefinition
from rob_run.evidence import EDGE, NO_EDGE, Integrity, PairEvidence, judge
from rob_run.evidence.effect import block_bootstrap_means, mean_interval
from rob_run.evidence.eprocess import e_bh, log_e_values
from rob_run.evidence.service import EvidenceService, key_for

EU = GameRuleConfig.default_european()
WHEEL = EU.to_wheel_spec()


def test_e_process_is_the_product_of_likelihood_ratios():
    p, q = np.array([0.5, 0.2, 0.3]), np.array([0.25, 0.25, 0.5])
    assert np.exp(log_e_values(np.log(p / q))) == pytest.approx(np.cumprod(p / q))


def test_e_bh_by_hand():
    def run(values, **kw):
        return e_bh({str(i): math.log(v) for i, v in enumerate(values)}, 0.01, **kw)

    assert run([99]) == set() and run([100]) == {"0"}
    assert run([299, 1, 1]) == set() and run([300, 1, 1]) == {"0"}
    assert run([150, 150, 1]) == {"0", "1"}  # two at 3 / (0.01 * 2) = 150
    assert run([149, 150, 1]) == set()
    assert run([100], family_size=2) == set()
    with pytest.raises(ValueError):
        run([1, 1], family_size=1)


def test_bootstrap_interval_covers_the_mean():
    rng = np.random.default_rng(0)
    x = rng.normal(0.1, 1.0, 2000)
    means = block_bootstrap_means(x)
    assert means.mean() == pytest.approx(x.mean(), abs=0.005)
    assert means.std() == pytest.approx(x.std() / math.sqrt(2000), rel=0.15)
    assert mean_interval(np.full(130, 0.5)) == (pytest.approx(0.5), pytest.approx(0.5))
    with pytest.raises(ValueError):
        block_bootstrap_means(np.array([]))


def test_bootstrap_is_wider_for_dependent_series():
    rng = np.random.default_rng(1)
    noise = rng.normal(size=4000)
    blocks = np.repeat(rng.normal(size=400), 10)
    widths = [np.diff(mean_interval(x / x.std()))[0] for x in (noise, blocks)]
    assert widths[1] > 2 * widths[0]


# --- each condition alone ----------------------------------------------------


def _good(**changes):
    gains = np.random.default_rng(2).normal(0.02, 0.05, 3000)
    return replace(PairEvidence(gains, gains, 6, 0, Integrity(3000, 10, 0)), **changes)


def test_good_evidence_passes():
    verdict = judge({"w": _good()})["w"]
    assert verdict.status == EDGE and verdict.failed == () and verdict.timing == "CAPTURE_VERIFIED"


def test_self_reported_timing_is_labelled():
    assert judge({"w": _good(self_reported=1)})["w"].timing == "SELF_REPORTED"


@pytest.mark.parametrize(
    "change",
    [
        {"gains": _good().gains[:1999], "original_gains": _good().gains[:1999]},
        {"sessions": 4},
        {"integrity": Integrity(3000, 16, 0)},
        {"integrity": Integrity(3000, 0, 1)},
        {"integrity": Integrity(3000, 0, 0, drift_alarm=True)},
        {"eligible": False},
        {"original_gains": np.zeros(3000)},
    ],
)
def test_each_condition_alone_blocks_the_verdict(change):
    verdict = judge({"w": _good(**change)})["w"]
    assert verdict.status == NO_EDGE and len(verdict.failed) == 1, verdict.failed


def test_small_effect_blocks():
    gains = np.full(60_000, 0.0015)
    verdict = judge({"w": _good(gains=gains, original_gains=gains)})["w"]
    assert verdict.status == NO_EDGE and verdict.failed == ("mean gain below 0.002 nats per spin",)


def test_lost_recent_gain_blocks():
    gains = np.concatenate([_good().gains, np.full(500, -0.001)])
    verdict = judge({"w": _good(gains=gains, original_gains=gains)})["w"]
    assert verdict.status == NO_EDGE and verdict.failed == ("no gain in the most recent 500 predictions",)


def test_uncertain_effect_blocks():
    rng = np.random.default_rng(3)
    gains = rng.normal(0.0, 1.0, 2500)
    gains += 0.0025 - gains.mean()
    gains[-500:] += 0.001 - min(0, gains[-500:].mean())
    verdict = judge({"w": _good(gains=gains, original_gains=gains)})["w"]
    assert verdict.status == NO_EDGE and "the 95% interval of the gain includes zero" in verdict.failed


def test_insignificant_e_value_blocks_with_many_registered_pairs():
    gains = np.full(2000, math.log(250) / 2000)  # e = 250: enough alone, not among three pairs
    pair = _good(gains=gains, original_gains=gains)
    assert judge({"w": pair})["w"].status == EDGE
    empty = PairEvidence(np.array([]), np.array([]), 0, 0, Integrity(0, 0, 0))
    verdicts = judge({"w": pair, "x": empty, "y": empty})
    assert verdicts["w"].status == NO_EDGE and "significance" in verdicts["w"].failed[0]
    assert verdicts["x"].status == NO_EDGE


# --- ledger ------------------------------------------------------------------


def test_service_reads_only_official_real_forecasts(ledger):
    s = ledger.start()
    for label, source in (("1", "manual"), ("2", "synthetic_test"), ("3", "manual")):
        ledger.predictions.generate(s.id)
        ledger.predictions.generate(s.id, role="SHADOW")
        ledger.sessions.record_outcome(s.id, label, source=source)
    service = EvidenceService(ledger.factory)
    verdicts = service.snapshot()
    assert set(verdicts) == {key_for(1, t) for t in ("NUMBER_DISTRIBUTION", "ODD_EVEN", "WHEEL_SECTOR")}
    assert {v.evaluated for v in verdicts.values()} == {2}
    assert {v.timing for v in verdicts.values()} == {"SELF_REPORTED"}
    assert service.verdict_text(1) == NO_EDGE
    assert ledger.rows("SELECT DISTINCT status FROM evidence_snapshots") == [(NO_EDGE,)]


def test_service_uses_corrected_scores_and_counts_misses(ledger):
    s = ledger.start()
    ledger.predictions.generate(s.id)
    o = ledger.sessions.record_manual_spin(s.id, "1")
    ledger.predictions.generate(s.id)
    ledger.sessions.record_missed(s.id, "m")
    ledger.predictions.generate(s.id)
    o2 = ledger.sessions.record_manual_spin(s.id, "1")
    service = EvidenceService(ledger.factory)
    before = service.verdicts()[key_for(1, "NUMBER_DISTRIBUTION")]
    assert any("33.33%" in f for f in before.failed)
    ledger.sessions.correct_outcome(o2.id, "2", reason="r", author="a")
    after = service.verdicts()[key_for(1, "NUMBER_DISTRIBUTION")]
    # the model had learned one "1", so correcting the second "1" away removes the gain
    assert before.log_e > 0 > after.log_e
    assert o.id != o2.id


def test_overlapping_sectors_cannot_support_an_edge(ledger):
    sectors = (SectorDefinition(name="a", labels=("0", "1")), SectorDefinition(name="b", labels=("1", "2")))
    s = ledger.start(config=EU.model_copy(update={"sectors": sectors}))
    ledger.predictions.generate(s.id)
    ledger.sessions.record_manual_spin(s.id, "5")
    verdict = EvidenceService(ledger.factory).verdicts()[key_for(1, "WHEEL_SECTOR")]
    assert "overlapping" in verdict.failed[0]


# --- simulated error rates ---------------------------------------------------


def _run(probabilities, runs, spins, seed):
    rng = np.random.default_rng(seed)
    x = rng.choice(37, size=(runs, spins), p=probabilities).astype(np.int8)
    return gain_paths(x)


def test_fair_wheels_pass_the_full_gate_at_most_one_percent():
    """2,000 fair wheels, 10,000 spins each, checked every 250 spins (repeated looking)."""
    passed = total = 0
    for part in range(4):
        gains = _run(BASE, 500, 10_000, 100 + part)
        passed += sum(first_pass(gains[:, r])["at"] is not None for r in range(500))
        total += 500
    print(f"fair wheels passing the full gate: {passed}/{total}")
    assert passed / total <= 0.01 + 3 * math.sqrt(0.01 * 0.99 / total)


@pytest.mark.parametrize(
    "name, probabilities, minimum",
    [
        ("one pocket x 2", biased_probabilities(WHEEL, {"17": 2.0}), 0.95),
        ("12-pocket sector x 1.2", sector_probabilities(WHEEL, EU.sectors[1].labels, 1.2), 0.90),
    ],
)
def test_biased_wheels_are_detected(name, probabilities, minimum):
    gains = _run(probabilities, 100, 10_000, 7)
    results = [first_pass(gains[:, r])["at"] for r in range(100)]
    found = [r for r in results if r is not None]
    print(f"{name}: detected {len(found)}/100 by 10,000 spins, median at {np.median(found) if found else None}")
    assert len(found) / 100 >= minimum


def test_weak_bias_matches_the_planned_e_value_table():
    """Plan section 6.3: one pocket x 1.5 reaches e = 100 in 80.0% of runs by 10,000 spins.

    The complete gate is far stricter (its effect floor is close to this bias's whole gain); that
    detection rate is printed and recorded in TESTING.md, not asserted.
    """
    gains = _run(biased_probabilities(WHEEL, {"17": 1.5}), 100, 10_000, 7)
    reached = (np.cumsum(gains[0], axis=1, dtype=float).max(axis=1) >= math.log(100)).mean()
    assert abs(reached - 0.80) <= 3 * math.sqrt(0.8 * 0.2 / 100)
    passed = sum(first_pass(gains[:, r])["at"] is not None for r in range(100))
    print(f"one pocket x 1.5: e-value alone {reached:.0%}, complete gate {passed}/100 by 10,000 spins")


def test_reader_that_drops_one_number_gives_no_verdict():
    """A fair wheel whose '17' is always missed looks biased; the declared misses must block it."""
    rng = np.random.default_rng(8)
    x = rng.integers(0, 37, size=(20, 10_500))
    seen = np.array([row[row != 17][:10_000] for row in x], dtype=np.int8)
    gains = gain_paths(seen)
    missed = int((x == 17).sum(axis=1).mean())
    imitation = [first_pass(gains[:, r])["at"] for r in range(20)]
    assert any(imitation)  # without the integrity condition the gate would be fooled
    blocked = [first_pass(gains[:, r], integrity=Integrity(10_500, missed, 0))["at"] for r in range(20)]
    assert not any(blocked)
