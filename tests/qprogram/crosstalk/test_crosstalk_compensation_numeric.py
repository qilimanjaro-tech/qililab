"""Numeric checks for QProgram.with_crosstalk_qblox (linear path).

Each case compares the compensated program with ``flux_to_bias`` of the original program at every checkpoint (see
``tests/qprogram/crosstalk/crosstalk_simulation.py``), so it checks the values the hardware gets, not only the structure.
"""

import numpy as np
import pytest
from qprogram.blocks import Parallel
from qprogram.operations import Play, SetGain
from qprogram.waveforms import Square

from qililab.qprogram import QProgram
from qililab.qprogram.crosstalk.crosstalk_matrix import CrosstalkMatrix
from qililab.qprogram.compilers.qblox_compiler import QbloxCompiler
from tests.qprogram.crosstalk.crosstalk_simulation import assert_compensated, simulate

BUSES = ["flux1", "flux2"]
COUPLED = [[1, 0.5], [0.5, 1]]
OFFSETS = {"flux1": 0.1, "flux2": 0.2}


def make_crosstalk(matrix, flux_offsets=None, buses=None) -> CrosstalkMatrix:
    crosstalk = CrosstalkMatrix.from_array(buses or BUSES, np.array(matrix, dtype=float))
    if flux_offsets:
        crosstalk.flux_offsets = flux_offsets
    return crosstalk


def check(build, crosstalk, quantity="offset"):
    compensated = build().with_crosstalk_qblox(crosstalk)
    assert_compensated(build(), compensated, crosstalk, quantity)
    QbloxCompiler().compile(compensated)


def single_sweep_with_fixed_flux():
    qp = QProgram()
    x = qp.variable("x")
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux1", x)
        qp.set_offset("flux2", 0.05)
        qp.wait("flux1", 100)
    return qp


def flux_vs_flux_at_different_levels():
    qp = QProgram()
    x = qp.variable("x")
    y = qp.variable("y")
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux1", x)
        with qp.sweep(y).from_linspace(0, 0.2, 3):
            qp.set_offset("flux2", y)
            qp.wait("flux1", 100)
    return qp


def flux_vs_flux_in_the_inner_loop():
    qp = QProgram()
    x = qp.variable("x")
    y = qp.variable("y")
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        with qp.sweep(y).from_linspace(0, 0.2, 3):
            qp.set_offset("flux1", x)
            qp.set_offset("flux2", y)
            qp.wait("flux1", 100)
    return qp


def fixed_flux_next_to_a_sweep():
    qp = QProgram()
    x = qp.variable("x")
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux1", x)
        qp.set_offset("flux2", 0.3)
        qp.wait("flux1", 100)
    return qp


def park_then_sweep_the_same_bus():
    qp = QProgram()
    x = qp.variable("x")
    qp.set_offset("flux1", 0.2)
    qp.wait("flux1", 100)
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux1", x)
        qp.wait("flux1", 100)
    return qp


def fixed_flux_on_another_bus_then_sweep():
    qp = QProgram()
    x = qp.variable("x")
    qp.set_offset("flux2", 0.05)
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux1", x)
        qp.wait("flux1", 100)
    return qp


def reset_after_a_sweep():
    qp = QProgram()
    x = qp.variable("x")
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux1", x)
        qp.wait("flux1", 100)
    qp.set_offset("flux1", 0.0)
    qp.wait("flux1", 100)
    return qp


def inner_loop_sweeps_the_same_bus_again():
    qp = QProgram()
    x = qp.variable("x")
    y = qp.variable("y")
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux1", x)
        with qp.sweep(y).from_linspace(0, 0.2, 3):
            qp.set_offset("flux1", y)
            qp.wait("flux1", 100)
    return qp


def inner_loop_sweeps_the_same_bus_again_with_more_points():
    qp = QProgram()
    x = qp.variable("x")
    y = qp.variable("y")
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux1", x)
        with qp.sweep(y).from_linspace(0, 0.5, 6):
            qp.set_offset("flux1", y)
            qp.wait("flux1", 100)
    return qp


def inner_loop_sweeps_the_same_bus_again_with_fewer_points():
    qp = QProgram()
    x = qp.variable("x")
    y = qp.variable("y")
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux1", x)
        with qp.sweep(y).from_linspace(0, 0.1, 2):
            qp.set_offset("flux1", y)
            qp.wait("flux1", 100)
    return qp


def inner_parallel_sweeps_the_same_bus_again_with_more_points():
    qp = QProgram()
    x = qp.variable("x")
    y = qp.variable("y")
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux1", x)
        with qp.sweep(y).from_linspace(0, 0.5, 6):
            qp.set_offset("flux1", y)
            qp.wait("flux1", 100)
    return qp


def inner_parallel_of_two_loops_sweeps_both_buses_again():
    qp = QProgram()
    x = qp.variable("x")
    y = qp.variable("y")
    z = qp.variable("z")
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux1", x)
        with qp.sweep(y).from_linspace(0, 0.5, 6) | qp.sweep(z).from_linspace(-0.1, 0.4, 6):
            qp.set_offset("flux1", y)
            qp.set_offset("flux2", z)
            qp.wait("flux1", 100)
    return qp


def park_then_nested_sweep():
    qp = QProgram()
    x = qp.variable("x")
    y = qp.variable("y")
    qp.set_offset("flux1", 0.2)
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux2", x)
        with qp.sweep(y).from_linspace(0, 0.2, 3):
            qp.set_offset("flux1", y)
            qp.wait("flux1", 100)
    return qp


def two_sweeps(nested: bool):
    qp = QProgram()
    x = qp.variable("x")
    y = qp.variable("y")
    with qp.sweep(x).from_linspace(0, 0.1, 3):
        qp.set_offset("flux1", x)
        qp.wait("flux1", 100)
        if nested:
            with qp.sweep(y).from_linspace(0, 0.1, 3):
                qp.set_offset("flux2", y)
                qp.wait("flux1", 100)
    if not nested:
        with qp.sweep(y).from_linspace(0, 0.1, 3):
            qp.set_offset("flux2", y)
            qp.wait("flux1", 100)
    return qp


def loop_reads_a_bus_before_sweeping_it():
    qp = QProgram()
    x = qp.variable("x")
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux2", 0.05)
        qp.wait("flux1", 100)
        qp.set_offset("flux1", x)
        qp.wait("flux1", 100)
    return qp


def inner_loop_sets_again_the_bus_the_outer_loop_sweeps():
    qp = QProgram()
    x = qp.variable("x")
    y = qp.variable("y")
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux1", x)
        qp.wait("flux1", 100)
        with qp.sweep(y).from_linspace(0, 0.2, 3):
            qp.set_offset("flux2", y)
            qp.wait("flux1", 100)
            qp.set_offset("flux1", 0.3)
            qp.wait("flux1", 100)
    return qp


def inner_head_followed_by_a_block():
    qp = QProgram()
    x = qp.variable("x")
    y = qp.variable("y")
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux1", x)
        qp.wait("flux1", 100)
        with qp.sweep(y).from_linspace(0, 0.2, 3):
            qp.set_offset("flux2", y)
            with qp.block():
                qp.wait("flux1", 100)
            qp.set_offset("flux1", 0.3)
            qp.wait("flux1", 100)
    return qp


def inner_loop_between_offsets_without_a_wait():
    qp = QProgram()
    x = qp.variable("x")
    y = qp.variable("y")
    with qp.sweep(x).from_linspace(0, 0.1, 3):
        qp.set_offset("flux1", x)
        with qp.sweep(y).from_linspace(0, 0.1, 3):
            qp.set_offset("flux2", y)
            qp.wait("flux1", 100)
        qp.set_offset("flux2", 0.0)
        qp.wait("flux1", 100)
    return qp


def offsets_on_both_sides_of_a_loop():
    qp = QProgram()
    x = qp.variable("x")
    qp.set_offset("flux1", 0.1)
    with qp.sweep(x).from_linspace(0, 0.1, 3):
        qp.set_offset("flux1", x)
        qp.wait("flux1", 100)
    qp.set_offset("flux2", 0.2)
    qp.wait("flux1", 100)
    return qp


@pytest.mark.parametrize(
    "build",
    [
        inner_loop_between_offsets_without_a_wait,
        offsets_on_both_sides_of_a_loop,
        single_sweep_with_fixed_flux,
        flux_vs_flux_at_different_levels,
        flux_vs_flux_in_the_inner_loop,
        fixed_flux_next_to_a_sweep,
        park_then_sweep_the_same_bus,
        fixed_flux_on_another_bus_then_sweep,
        reset_after_a_sweep,
        inner_loop_sweeps_the_same_bus_again,
        inner_loop_sweeps_the_same_bus_again_with_more_points,
        inner_loop_sweeps_the_same_bus_again_with_fewer_points,
        inner_parallel_sweeps_the_same_bus_again_with_more_points,
        inner_parallel_of_two_loops_sweeps_both_buses_again,
        park_then_nested_sweep,
        loop_reads_a_bus_before_sweeping_it,
        inner_loop_sets_again_the_bus_the_outer_loop_sweeps,
        inner_head_followed_by_a_block,
    ],
)
@pytest.mark.parametrize(
    "matrix, flux_offsets",
    [
        (np.eye(2), None),
        (np.eye(2), OFFSETS),
        ([[1, 0], [0, 2]], OFFSETS),
        ([[1, 0.2], [0, 1]], None),
        (COUPLED, None),
        (COUPLED, OFFSETS),
        (np.linalg.inv([[1, 0.001], [0.001, 1]]), OFFSETS),
    ],
    ids=[
        "identity",
        "identity-offsets",
        "diagonal-offsets",
        "triangular",
        "coupled",
        "coupled-offsets",
        "near-diagonal",
    ],
)
def test_offsets_match_flux_to_bias(build, matrix, flux_offsets):
    check(build, make_crosstalk(matrix, flux_offsets))


@pytest.mark.parametrize("quantity", ["offset", "gain"])
def test_gain_before_a_sweep_is_kept_apart_from_the_offsets(quantity):
    def build():
        qp = QProgram()
        x = qp.variable("x")
        qp.set_gain("flux1", 0.5)
        with qp.sweep(x).from_linspace(0, 0.2, 3):
            qp.set_offset("flux1", x)
            qp.play("flux1", Square(-0.2, 100))
            qp.wait("flux1", 50)
        return qp

    check(build, make_crosstalk(np.eye(2)), quantity)


def test_gains_on_both_sides_of_a_loop_are_compensated_apart():
    def build():
        qp = QProgram()
        x = qp.variable("x")
        qp.set_gain("flux1", 0.5)
        with qp.sweep(x).from_linspace(0, 0.1, 3):
            qp.set_offset("flux1", x)
            qp.wait("flux1", 100)
        qp.set_gain("flux2", 0.3)
        qp.wait("flux1", 100)
        return qp

    check(build, make_crosstalk(COUPLED), "gain")


@pytest.mark.parametrize("play_inside_the_loop", [False, True])
def test_plays_on_both_sides_of_a_loop_are_compensated_apart(play_inside_the_loop):
    """Each play gets M^-1 of its own pulse on every bus, not a merge with the play on the other side of the loop."""

    def build():
        qp = QProgram()
        x = qp.variable("x")
        qp.play("flux1", Square(0.1, 100))
        with qp.sweep(x).from_linspace(0, 0.1, 3):
            qp.set_offset("flux1", x)
            if play_inside_the_loop:
                qp.play("flux2", Square(0.2, 100))
            qp.wait("flux1", 100)
        if not play_inside_the_loop:
            qp.play("flux2", Square(0.2, 100))
        qp.wait("flux1", 100)
        return qp

    compensated = build().with_crosstalk_qblox(make_crosstalk(COUPLED))
    plays = [node for node in compensated.body.walk() if isinstance(node, Play)]
    first_plays = {play.bus: play.waveform.amplitude for play in plays[:2]}
    second_plays = {play.bus: play.waveform.amplitude for play in plays[2:]}
    inverse = np.linalg.inv(COUPLED)
    assert first_plays == pytest.approx(dict(zip(BUSES, inverse @ [0.1, 0])))
    assert second_plays == pytest.approx(dict(zip(BUSES, inverse @ [0, 0.2])))
    QbloxCompiler().compile(compensated)


def compensated_play_amplitudes(qp: QProgram) -> dict[str, float]:
    return {node.bus: node.waveform.amplitude for node in qp.body.walk() if isinstance(node, Play)}


def test_play_is_compensated_without_the_flux_offsets():
    """Offset + pulse is flux_to_bias of the total flux: the flux offsets are subtracted once, by the offset."""
    crosstalk = make_crosstalk([[1, 0.2], [0.1, 1]], {"flux1": 0.05, "flux2": -0.03})
    qp = QProgram()
    qp.set_offset("flux1", 0.02)
    qp.play("flux1", Square(0.1, 40))
    qp.wait("flux1", 100)

    compensated = qp.with_crosstalk_qblox(crosstalk)
    offsets = simulate(compensated, BUSES)[0]["offset"]
    amplitudes = compensated_play_amplitudes(compensated)
    during_play = {bus: offsets[bus] + amplitudes[bus] for bus in BUSES}

    assert during_play == pytest.approx(crosstalk.flux_to_bias({"flux1": 0.12, "flux2": 0.0}))
    QbloxCompiler().compile(compensated)


@pytest.mark.parametrize("matrix", [COUPLED, np.eye(2)], ids=["coupled", "identity"])
def test_gain_times_play_amplitude_is_compensated_together(matrix):
    crosstalk = make_crosstalk(matrix)
    qp = QProgram()
    qp.set_gain("flux1", 0.5)
    qp.play("flux1", Square(0.2, 100))
    qp.wait("flux1", 100)

    compensated = qp.with_crosstalk_qblox(crosstalk)
    gains = simulate(compensated, BUSES)[0]["gain"]
    amplitudes = compensated_play_amplitudes(compensated)
    products = {bus: gains[bus] * amplitudes[bus] for bus in BUSES}

    assert all(np.isfinite(amplitude) for amplitude in amplitudes.values())
    assert products == pytest.approx(dict(zip(BUSES, np.linalg.inv(matrix) @ [0.1, 0.0])))
    QbloxCompiler().compile(compensated)


def test_play_on_a_bus_whose_compensated_gain_is_zero_runs_with_gain_one():
    """Gains (0.4, 0.2) compensate to (0.4, 0) with the coupled matrix, but a pulse on flux2 needs flux2 to play: flux2
    plays with gain 1 and its compensated gain is set back after the play."""
    crosstalk = make_crosstalk(COUPLED)
    qp = QProgram()
    qp.set_gain("flux1", 0.4)
    qp.set_gain("flux2", 0.2)
    qp.play("flux2", Square(0.1, 100))
    qp.wait("flux1", 100)

    compensated = qp.with_crosstalk_qblox(crosstalk)
    flux2_operations = [
        (type(node).__name__, node.gain if isinstance(node, SetGain) else node.waveform.amplitude)
        for node in compensated.body.walk()
        if isinstance(node, (SetGain, Play)) and node.bus == "flux2"
    ]
    target = np.linalg.inv(COUPLED) @ [0.0, 0.02]
    assert [name for name, _ in flux2_operations] == ["SetGain", "SetGain", "Play", "SetGain"]
    assert flux2_operations[1][1] == 1.0
    assert flux2_operations[2][1] == pytest.approx(target[1])
    assert flux2_operations[3][1] == pytest.approx(0.0, abs=1e-12)

    flux1_gain = crosstalk.flux_to_bias({"flux1": 0.4, "flux2": 0.2})["flux1"]
    assert flux1_gain * compensated_play_amplitudes(compensated)["flux1"] == pytest.approx(target[0])
    assert simulate(compensated, BUSES)[0]["gain"]["flux2"] == pytest.approx(0.0, abs=1e-12)
    QbloxCompiler().compile(compensated)


def test_play_with_a_swept_gain_keeps_its_amplitude():
    """Sweeping the gain of the only bus that plays scales the compensated pulse: one envelope fits every point."""
    qp = QProgram()
    x = qp.variable("x")
    with qp.sweep(x).from_linspace(0.1, 0.5, 3):
        qp.set_gain("flux1", x)
        qp.play("flux1", Square(0.2, 100))
        qp.wait("flux1", 100)

    compensated = qp.with_crosstalk_qblox(make_crosstalk(COUPLED))
    amplitudes = compensated_play_amplitudes(compensated)
    for gains, gain in zip((snapshot["gain"] for snapshot in simulate(compensated, BUSES)), (0.1, 0.3, 0.5)):
        products = {bus: gains[bus] * amplitudes[bus] for bus in BUSES}
        assert products == pytest.approx(dict(zip(BUSES, np.linalg.inv(COUPLED) @ [0.2 * gain, 0.0])))
    QbloxCompiler().compile(compensated)


def test_play_with_a_gain_swept_on_another_bus_is_normalised():
    """flux2's gain changes the compensated gains but not what flux1 plays, so no single pulse fits every point:
    the compensated gains carry the flux and each pulse is normalised to 1, without NaN."""
    qp = QProgram()
    x = qp.variable("x")
    qp.set_gain("flux1", 0.5)
    with qp.sweep(x).from_linspace(0.1, 0.5, 3):
        qp.set_gain("flux2", x)
        qp.play("flux1", Square(0.2, 100))
        qp.wait("flux1", 100)

    compensated = qp.with_crosstalk_qblox(make_crosstalk(COUPLED))
    assert compensated_play_amplitudes(compensated) == pytest.approx({"flux1": 1.0, "flux2": 1.0})
    QbloxCompiler().compile(compensated)


def play_then_gain_in_a_loop(gain_before_the_loop: float | None, gain_before_the_play: bool):
    qp = QProgram()
    x = qp.variable("x")
    if gain_before_the_loop is not None:
        qp.set_gain("flux1", gain_before_the_loop)
    with qp.sweep(x).from_linspace(0, 0.1, 3):
        if gain_before_the_play:
            qp.set_gain("flux1", 0.5)
        qp.play("flux1", Square(0.2, 100))
        qp.wait("flux1", 100)
        qp.set_offset("flux1", x)
        qp.set_gain("flux1", 0.5)
        qp.wait("flux1", 100)
    return qp


@pytest.mark.parametrize(
    "gain_before_the_loop, gain_before_the_play",
    [(None, False), (0.3, False), (0.5, False), (None, True)],
    ids=["no-gain-before-loop", "other-gain-before-loop", "same-gain-before-loop", "gain-set-first"],
)
def test_play_before_its_loop_sets_the_gain(gain_before_the_loop, gain_before_the_play):
    """From the second iteration on, the play runs with the gain the previous iteration set: gain × amplitude is
    M⁻¹ (0.5 · 0.2, 0). With a gain set before the loop, the first iteration is exact too."""
    crosstalk = make_crosstalk(COUPLED)
    qp = play_then_gain_in_a_loop(gain_before_the_loop, gain_before_the_play)
    compensated = qp.with_crosstalk_qblox(crosstalk)
    amplitudes = compensated_play_amplitudes(compensated)
    inverse = np.linalg.inv(COUPLED)

    loop_gains = crosstalk.flux_to_bias({"flux1": 0.5, "flux2": 0.0})
    assert {bus: loop_gains[bus] * amplitudes[bus] for bus in BUSES} == pytest.approx(
        dict(zip(BUSES, inverse @ [0.1, 0.0]))
    )
    if gain_before_the_loop is not None:
        first_gains = crosstalk.flux_to_bias({"flux1": gain_before_the_loop, "flux2": 0.0})
        assert {bus: first_gains[bus] * amplitudes[bus] for bus in BUSES} == pytest.approx(
            dict(zip(BUSES, inverse @ [gain_before_the_loop * 0.2, 0.0]))
        )
    QbloxCompiler().compile(compensated)


def test_play_before_its_loop_sweeps_the_gain_raises():
    qp = QProgram()
    x = qp.variable("x")
    with qp.sweep(x).from_linspace(0.1, 0.5, 3):
        qp.play("flux1", Square(0.2, 100))
        qp.wait("flux1", 100)
        qp.set_gain("flux1", x)
        qp.wait("flux1", 100)
    with pytest.raises(NotImplementedError, match="play before its loop sweeps the gain of flux1"):
        qp.with_crosstalk_qblox(make_crosstalk(COUPLED))


def test_constant_folded_into_a_shifted_loop_compiles_with_the_same_iteration_count():
    """Two loop terms plus a constant can't be one VariableExpression, so the constant moves into a shifted copy of
    the innermost compensated loop. The copy must run as many iterations as the loop it shadows."""
    crosstalk = make_crosstalk(COUPLED, OFFSETS)
    compensated = flux_vs_flux_at_different_levels().with_crosstalk_qblox(crosstalk)
    inner = compensated.body.elements[0].elements[-1]

    counts = {loop.num_iterations() for loop in inner.loops}
    assert counts == {3}
    assert len(inner.loops) > 2
    QbloxCompiler().compile(compensated)


def test_shifted_copy_of_a_loop_alone_in_its_block_runs_with_it_in_lockstep():
    """With a one-way coupling, the inner loop is the only compensated loop of its block: the shifted copy that takes
    the constant turns it into a parallel loop, both running the same iterations."""
    crosstalk = make_crosstalk([[1, 0], [0.5, 1]], OFFSETS)
    compensated = flux_vs_flux_at_different_levels().with_crosstalk_qblox(crosstalk)
    inner = compensated.body.elements[0].elements[-1]

    assert isinstance(inner, Parallel)
    assert {loop.num_iterations() for loop in inner.loops} == {3}
    check(flux_vs_flux_at_different_levels, crosstalk)


def test_single_iteration_loop_raises_a_clear_error():
    qp = QProgram()
    x = qp.variable("x")
    # A for_loop rounds its point count down: this one has a single point.
    with pytest.warns(FutureWarning):
        loop = qp.for_loop(x, 0.2, 0.25, 0.051)
    with loop:
        qp.set_offset("flux1", x)
        qp.wait("flux1", 100)
    crosstalk = make_crosstalk(COUPLED)
    with pytest.raises(NotImplementedError, match="Single point loops"):
        qp.with_crosstalk_qblox(crosstalk)


def test_inner_loop_setting_only_some_of_the_buses_an_outer_loop_sweeps_raises():
    qp = QProgram()
    x = qp.variable("x")
    y = qp.variable("y")
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux1", x)
        qp.set_offset("flux2", x)
        qp.wait("flux2", 75)
        with qp.sweep(y).from_linspace(0, 0.2, 3):
            qp.set_offset("flux2", y)
            qp.wait("flux2", 50)
    crosstalk = make_crosstalk(np.eye(2))
    with pytest.raises(NotImplementedError, match="only some of the buses an outer loop sweeps"):
        qp.with_crosstalk_qblox(crosstalk)


def test_three_loops_on_one_bus_raise_a_clear_error():
    buses = ["flux1", "flux2", "flux3"]
    qp = QProgram()
    x = qp.variable("x")
    y = qp.variable("y")
    z = qp.variable("z")
    with qp.sweep(x).from_linspace(0, 0.2, 3):
        qp.set_offset("flux1", x)
        with qp.sweep(y).from_linspace(0, 0.2, 3):
            qp.set_offset("flux2", y)
            with qp.sweep(z).from_linspace(0, 0.2, 3):
                qp.set_offset("flux3", z)
                qp.wait("flux1", 100)
    dense = [[1, 0.2, 0.05], [0.1, 1, 0.15], [0.03, 0.12, 1]]
    crosstalk = make_crosstalk(dense, buses=buses)
    with pytest.raises(NotImplementedError, match="at most two loops"):
        qp.with_crosstalk_qblox(crosstalk)


def test_flux_state_carries_to_the_next_block():
    """The flux a loop leaves behind is used by the block after it."""
    crosstalk = make_crosstalk([[1, 0.2], [0.1, 1]])
    check(lambda: two_sweeps(nested=False), crosstalk)
    first_wait_of_second_loop = simulate(two_sweeps(nested=False).with_crosstalk_qblox(crosstalk), BUSES)[3]
    assert first_wait_of_second_loop["offset"]["flux1"] == pytest.approx(0.1 / 0.98)


def test_outer_loop_sees_the_inner_loop_flux_state():
    """Outer-loop iterations start from the flux the inner loop leaves behind, and the first one from the flux
    before the loop."""
    crosstalk = make_crosstalk([[1, 0.2], [0.1, 1]])
    check(lambda: two_sweeps(nested=True), crosstalk)
    snapshots = simulate(two_sweeps(nested=True).with_crosstalk_qblox(crosstalk), BUSES)
    assert (snapshots[0]["offset"]["flux1"], snapshots[0]["offset"]["flux2"]) == pytest.approx((0.0, 0.0))
    assert snapshots[4]["offset"]["flux1"] == pytest.approx(0.03 / 0.98)
    assert snapshots[4]["offset"]["flux2"] == pytest.approx(0.095 / 0.98)


def test_first_iteration_of_an_average():
    def build():
        qp = QProgram()
        with qp.average(3):
            qp.set_offset("flux1", 0.1)
            qp.wait("flux1", 100)
            qp.set_offset("flux2", 0.2)
            qp.wait("flux1", 100)
        return qp

    check(build, make_crosstalk(np.linalg.inv(COUPLED)))


@pytest.mark.parametrize("operation", ["set_offset", "set_gain"])
def test_constant_flux_after_a_loop_flux(operation):
    """A constant flux set after a flux swept by the loop keeps that loop's contribution."""

    def build():
        qp = QProgram()
        x = qp.variable("x")
        with qp.sweep(x).from_linspace(0, 0.1, 3):
            getattr(qp, operation)("flux1", x)
            qp.wait("flux1", 100)
            with qp.block():
                getattr(qp, operation)("flux2", 0.3)
                qp.wait("flux1", 100)
        return qp

    crosstalk = make_crosstalk(np.linalg.inv(COUPLED))
    quantity = "gain" if operation == "set_gain" else "offset"
    assert_compensated(build(), build().with_crosstalk_qblox(crosstalk), crosstalk, quantity)


@pytest.mark.parametrize("operation", ["set_offset", "set_gain", "play"])
def test_flux_inside_an_if_trigger_raises(operation):
    qp = QProgram()
    with qp.if_trigger(expected_wait_time_ns=1000):
        getattr(qp, operation)("flux1", Square(0.1, 100) if operation == "play" else 0.1)
        qp.wait("flux1", 100)
    crosstalk = make_crosstalk(np.linalg.inv(COUPLED))
    with pytest.raises(NotImplementedError, match="inside a conditional block"):
        qp.with_crosstalk_qblox(crosstalk)


@pytest.mark.parametrize("sweep", ["from_values", "from_range"])
def test_flux_swept_without_linspace_raises(sweep):
    qp = QProgram()
    x = qp.variable("x")
    with getattr(qp.sweep(x), sweep)(*([[0, 0.02, 0.1]] if sweep == "from_values" else [0, 0.2, 0.1])):
        qp.set_offset("flux1", x)
        qp.wait("flux1", 100)
    crosstalk = make_crosstalk(np.linalg.inv(COUPLED))
    with pytest.raises(NotImplementedError, match="from_linspace"):
        qp.with_crosstalk_qblox(crosstalk)


def test_flux_variable_without_a_loop_raises():
    qp = QProgram()
    x = qp.variable("x")
    qp.set_offset("flux1", x)
    qp.wait("flux1", 100)
    crosstalk = make_crosstalk(np.linalg.inv(COUPLED))
    with pytest.raises(NotImplementedError, match="enclosing from_linspace loop: 'x'"):
        qp.with_crosstalk_qblox(crosstalk)


def test_flux_read_stale_in_the_first_iteration_raises():
    qp = QProgram()
    a, b = qp.variable("a"), qp.variable("b")
    with qp.sweep(a).from_linspace(0, 0.1, 3):
        qp.wait("flux1", 100)
        with qp.sweep(b).from_linspace(0, 0.1, 3):
            qp.set_offset("flux1", b)
            qp.wait("flux1", 100)
            qp.set_offset("flux2", 0.3)
            qp.wait("flux1", 100)
    crosstalk = make_crosstalk(np.linalg.inv(COUPLED))
    with pytest.raises(
        NotImplementedError, match="non-linear loops with linear crosstalk: rewrite the QProgram so the loop sets flux2"
    ):
        qp.with_crosstalk_qblox(crosstalk)
