import re
from unittest.mock import MagicMock, patch

import numpy as np
from qililab.qprogram.crosstalk_matrix import CrosstalkMatrix, NonLinearCrosstalkMatrix
from qililab.pulse_distortion import ExponentialCorrection
from qililab.waveforms.arbitrary import Arbitrary
import pytest
import qpysequence as QPy
import qpysequence.program.instructions as QPyInstructions
from qililab.qprogram.operations import SetFrequency, SetPhase, SetGain, SetOffset, Wait, ResetPhase
from qililab import Calibration, Domain, FlatTop, Gaussian, IQPair, IQDrag, QProgram, Square, SuddenNetZero
from qililab.qprogram.blocks import ForLoop
from qililab.qprogram import QbloxCompiler
from tests.test_utils import is_q1asm_equal
import logging


def setup_q1asm(marker: str):
    return f"""
        setup:
                wait_sync        4
                set_mrk          {marker}
                upd_param        4
    """


@pytest.fixture(name="calibration")
def fixture_calibration() -> Calibration:
    calibration = Calibration()
    calibration.add_waveform(bus="drive_q0", name="Xpi", waveform=Square(1.0, 100))
    calibration.add_waveform(bus="drive_q1", name="Xpi", waveform=Square(1.0, 150))
    calibration.add_waveform(bus="drive_q2", name="Xpi", waveform=Square(1.0, 200))

    return calibration


@pytest.fixture(name="play_named_operation")
def fixture_play_named_operation() -> QProgram:
    drag_wf = IQDrag(amplitude=1.0, duration=100, num_sigmas=5, drag_coefficient=1.5)
    qp = QProgram()
    qp.play(bus="drive", waveform="Xpi")
    qp.play(bus="drive", waveform=drag_wf)

    return qp


@pytest.fixture(name="run_qdac_buses")
def fixture_run_qdac_buses() -> QProgram:
    wf = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    qp = QProgram()
    qp.play(bus="drive", waveform=wf)

    qp.set_frequency(bus="qdac_flux", frequency=1e6)
    qp.set_phase(bus="qdac_flux", phase=0.1)
    qp.reset_phase(bus="qdac_flux")
    qp.set_gain(bus="qdac_flux", gain=0.1)
    qp.qblox.set_markers(bus="qdac_flux", mask="0000")
    qp.set_trigger(bus="qdac_flux", duration=100)
    qp.wait(bus="qdac_flux", duration=100)
    qp.wait_trigger(bus="qdac_flux", duration=100)
    qp.measure(bus="qdac_flux", waveform=wf, weights=wf)
    qp.play(bus="qdac_flux", waveform=wf)
    qp.qblox.acquire(bus="qdac_flux", weights=wf)

    return qp


@pytest.fixture(name="run_qdac_sync")
def fixture_run_qdac_sync() -> QProgram:
    wf = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    qp = QProgram()
    qp.play(bus="drive", waveform=wf)

    qp.sync(buses=["qdac_flux"])

    return qp


@pytest.fixture(name="measurement_blocked_operation")
def fixture_measurement_blocked_operation() -> QProgram:
    drag_wf = IQDrag(amplitude=1.0, duration=100, num_sigmas=5, drag_coefficient=1.5)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    with qp.block():
        qp.play(bus="drive", waveform=drag_wf)
        qp.measure(bus="readout", waveform=readout_pair, weights=weights_pair)

    return qp


@pytest.fixture(name="no_loops_all_operations")
def fixture_no_loops_all_operations() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    qp.set_frequency(bus="drive", frequency=300)
    qp.set_phase(bus="drive", phase=np.pi / 2)
    qp.reset_phase(bus="drive")
    qp.set_gain(bus="drive", gain=0.5)
    qp.set_offset(bus="drive", offset_path0=0.5, offset_path1=0.5)
    qp.play(bus="drive", waveform=drag_pair)
    qp.sync()
    qp.wait(bus="readout", duration=100)
    qp.play(bus="readout", waveform=readout_pair)
    qp.qblox.set_markers(bus="readout", mask="0111")
    qp.qblox.play(bus="readout", waveform=readout_pair, wait_time=4)
    qp.qblox.acquire(bus="readout", weights=weights_pair)
    return qp


@pytest.fixture(name="offset_no_path1")
def fixture_offset_no_path1() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    qp = QProgram()
    qp.set_offset(bus="drive", offset_path0=0.5)
    qp.play(bus="drive", waveform=drag_pair)
    return qp


@pytest.fixture(name="offset_loop")
def fixture_offset_loop() -> QProgram:
    qp = QProgram()
    variable_offset = qp.variable(label="offset", domain=Domain.Voltage)
    with qp.for_loop(variable=variable_offset, start=0.0, stop=0.2, step=0.1):
        qp.set_offset(bus="drive", offset_path0=variable_offset, offset_path1=0.2)
    with qp.for_loop(variable=variable_offset, start=0.0, stop=0.2, step=0.1):
        qp.set_offset(bus="drive", offset_path0=0.2, offset_path1=variable_offset)
    return qp


@pytest.fixture(name="offset_loop_negative")
def fixture_offset_loop_negative() -> QProgram:
    qp = QProgram()
    variable_offset = qp.variable(label="offset", domain=Domain.Voltage)
    with qp.for_loop(variable=variable_offset, start=0.0, stop=0.2, step=0.1):
        qp.set_offset(bus="drive", offset_path0=variable_offset, offset_path1=-0.5)
    with qp.for_loop(variable=variable_offset, start=0.0, stop=0.2, step=0.1):
        qp.set_offset(bus="drive", offset_path0=-0.5, offset_path1=variable_offset)
    return qp


@pytest.fixture(name="offset_loop_two_variables")
def fixture_offset_loop_two_variables() -> QProgram:
    qp = QProgram()
    offset_a = qp.variable(label="offset_a", domain=Domain.Voltage)
    offset_b = qp.variable(label="offset_b", domain=Domain.Voltage)
    with qp.for_loop(variable=offset_a, start=0.0, stop=0.2, step=0.1):
        with qp.for_loop(variable=offset_b, start=0.0, stop=0.3, step=0.1):
            qp.set_offset(bus="drive", offset_path0=offset_a, offset_path1=offset_b)
    return qp


@pytest.fixture(name="dynamic_wait")
def fixture_dynamic_wait() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    qp = QProgram()
    duration = qp.variable(label="time", domain=Domain.Time)
    with qp.for_loop(variable=duration, start=100, stop=200, step=10):
        qp.play(bus="drive", waveform=drag_pair)
        qp.wait(bus="drive", duration=duration)
    return qp


@pytest.fixture(name="dynamic_wait_multiple_buses")
def fixture_dynamic_wait_multiple_buses() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    qp = QProgram()
    duration = qp.variable(label="time", domain=Domain.Time)
    with qp.for_loop(variable=duration, start=100, stop=200, step=10):
        qp.play(bus="drive", waveform=drag_pair)
        qp.wait(bus="readout", duration=duration)
        qp.play(bus="readout", waveform=drag_pair)
    return qp


@pytest.fixture(name="dynamic_wait_multiple_buses_with_disable_autosync")
def fixture_dynamic_wait_multiple_buses_with_disable_autosync() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    qp = QProgram()
    qp.qblox.disable_autosync = True
    duration = qp.variable(label="time", domain=Domain.Time)
    with qp.for_loop(variable=duration, start=100, stop=200, step=10):
        qp.play(bus="drive", waveform=drag_pair)
        qp.wait(bus="readout", duration=duration)
        qp.play(bus="readout", waveform=drag_pair)
    return qp


@pytest.fixture(name="sync_with_dynamic_wait")
def fixture_sync_with_dynamic_wait() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    qp = QProgram()
    duration = qp.variable(label="time", domain=Domain.Time)
    with qp.for_loop(variable=duration, start=100, stop=200, step=10):
        qp.play(bus="drive", waveform=drag_pair)
        qp.wait(bus="drive", duration=duration)
        qp.sync()
        qp.play(bus="readout", waveform=drag_pair)
    return qp


@pytest.fixture(name="infinite_loop")
def fixture_infinite_loop() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    qp = QProgram()
    with qp.infinite_loop():
        qp.play(bus="drive", waveform=drag_pair)
    return qp


@pytest.fixture(name="average_loop")
def fixture_average_loop() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights = IQPair(
        I=Gaussian(amplitude=1.0, duration=1000, num_sigmas=2.5),
        Q=Gaussian(amplitude=1.0, duration=1000, num_sigmas=2.5),
    )
    qp = QProgram()
    with qp.average(shots=1000):
        qp.play(bus="drive", waveform=drag_pair)
        qp.sync()
        qp.wait(bus="readout", duration=100)
        qp.play(bus="readout", waveform=readout_pair)
        qp.qblox.acquire(bus="readout", weights=weights)
    return qp


@pytest.fixture(name="average_loop_long_wait")
def fixture_average_loop_long_wait() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights = IQPair(
        I=Gaussian(amplitude=1.0, duration=1000, num_sigmas=2.5),
        Q=Gaussian(amplitude=1.0, duration=1000, num_sigmas=2.5),
    )
    qp = QProgram()
    with qp.average(shots=1000):
        qp.play(bus="drive", waveform=drag_pair)
        qp.wait(bus="drive", duration=100_000)
        qp.sync()
        qp.play(bus="readout", waveform=readout_pair)
        qp.qblox.acquire(bus="readout", weights=weights)
    return qp


@pytest.fixture(name="acquire_with_weights_of_different_length")
def fixture_acquire_with_weights_of_different_lengths() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights = IQPair(
        I=Gaussian(amplitude=1.0, duration=1000, num_sigmas=2.5),
        Q=Gaussian(amplitude=1.0, duration=500, num_sigmas=2.5),
    )
    qp = QProgram()
    with qp.average(shots=1000):
        qp.play(bus="drive", waveform=drag_pair)
        qp.sync()
        qp.wait(bus="readout", duration=100)
        qp.play(bus="readout", waveform=readout_pair)
        qp.qblox.acquire(bus="readout", weights=weights)
    return qp


@pytest.fixture(name="average_with_for_loop")
def fixture_average_with_for_loop() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    gain = qp.variable(label="gain", domain=Domain.Voltage)
    with qp.average(shots=1000):
        with qp.for_loop(variable=gain, start=0, stop=1.0, step=0.1):
            qp.play(bus="drive", waveform=drag_pair)
            qp.set_gain(bus="readout", gain=gain)
            qp.play(bus="readout", waveform=readout_pair)
            qp.qblox.acquire(bus="readout", weights=weights_pair)
    return qp


@pytest.fixture(name="average_with_for_loop_nshots")
def fixture_average_with_for_loop_nshots() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    nshots = qp.variable(label="nshots", domain=Domain.Scalar, type=int)
    with qp.average(shots=1000):
        with qp.for_loop(variable=nshots, start=0, stop=2, step=1):
            qp.play(bus="drive", waveform=drag_pair)
            qp.play(bus="readout", waveform=readout_pair)
            qp.qblox.acquire(bus="readout", weights=weights_pair)
    return qp


@pytest.fixture(name="acquire_loop_with_for_loop_with_weights_of_same_waveform")
def fixture_acquire_loop_with_for_loop_with_weights_of_same_waveform() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights = IQPair(
        I=Gaussian(amplitude=1.0, duration=1000, num_sigmas=2.5),
        Q=Gaussian(amplitude=1.0, duration=1000, num_sigmas=2.5),
    )
    qp = QProgram()
    gain = qp.variable(label="gain", domain=Domain.Voltage)
    with qp.average(shots=1000):
        with qp.for_loop(variable=gain, start=0, stop=1.0, step=0.1):
            qp.play(bus="drive", waveform=drag_pair)
            qp.set_gain(bus="readout", gain=gain)
            qp.play(bus="readout", waveform=readout_pair)
            qp.qblox.acquire(bus="readout", weights=weights)
    return qp


@pytest.fixture(name="average_with_multiple_for_loops_and_acquires")
def fixture_average_with_multiple_for_loops_and_acquires() -> QProgram:
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair_0 = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    weights_pair_1 = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair_2 = IQPair(I=Square(amplitude=1.0, duration=500), Q=Square(amplitude=0.0, duration=500))
    qp = QProgram()
    frequency = qp.variable(label="frequency", domain=Domain.Frequency)
    gain = qp.variable(label="gain", domain=Domain.Voltage)
    with qp.average(shots=1000):
        with qp.for_loop(variable=frequency, start=0, stop=500, step=10):
            qp.set_frequency(bus="readout", frequency=frequency)
            qp.play(bus="readout", waveform=readout_pair)
            qp.qblox.acquire(bus="readout", weights=weights_pair_0)
        qp.qblox.acquire(bus="readout", weights=weights_pair_1)
        with qp.for_loop(variable=gain, start=0.0, stop=1.0, step=0.1):
            qp.set_gain(bus="readout", gain=gain)
            qp.play(bus="readout", waveform=readout_pair)
            qp.qblox.acquire(bus="readout", weights=weights_pair_2)
    return qp


@pytest.fixture(name="multiple_separate_average_blocks")
def fixture_multiple_separate_average_blocks() -> QProgram:
    """3 separate average blocks each with 1 acquire — per-depth path, one acquisition index per block."""
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=20), Q=Square(amplitude=0.0, duration=20))
    weights = IQPair(I=Square(amplitude=1.0, duration=20), Q=Square(amplitude=0.0, duration=20))
    qp = QProgram()
    for _ in range(3):
        with qp.average(shots=10):
            qp.play(bus="readout", waveform=readout_pair)
            qp.qblox.acquire(bus="readout", weights=weights)
    return qp


@pytest.fixture(name="exceeds_depth_basic")
def fixture_exceeds_depth_basic() -> QProgram:
    """33 separate average blocks each with 1 acquire — triggers the exceeds-depth path."""
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=20), Q=Square(amplitude=0.0, duration=20))
    weights = IQPair(I=Square(amplitude=1.0, duration=20), Q=Square(amplitude=0.0, duration=20))
    qp = QProgram()
    for _ in range(33):
        with qp.average(shots=10):
            qp.play(bus="readout", waveform=readout_pair)
            qp.qblox.acquire(bus="readout", weights=weights)
    return qp


@pytest.fixture(name="exceeds_depth_multiple_per_block")
def fixture_exceeds_depth_multiple_per_block() -> QProgram:
    """2 average blocks × 17 acquires each (total 34 > 32, but >1 acquire per block) — must raise."""
    weights = IQPair(I=Square(amplitude=1.0, duration=20), Q=Square(amplitude=0.0, duration=20))
    qp = QProgram()
    for _ in range(2):
        with qp.average(shots=10):
            for _ in range(17):
                qp.qblox.acquire(bus="readout", weights=weights)
    return qp


@pytest.fixture(name="exceeds_depth_for_loop_blocks")
def fixture_exceeds_depth_for_loop_blocks() -> QProgram:
    """33 separate for_loop blocks each with 1 acquire — must raise because only average blocks are supported."""
    weights = IQPair(I=Square(amplitude=1.0, duration=20), Q=Square(amplitude=0.0, duration=20))
    qp = QProgram()
    bins = qp.variable("bins", Domain.Scalar, int)
    for _ in range(33):
        with qp.for_loop(bins, 0, 10, 1):
            qp.qblox.acquire(bus="readout", weights=weights)
    return qp


@pytest.fixture(name="exceeds_depth_boundary")
def fixture_exceeds_depth_boundary() -> QProgram:
    """33 separate average blocks — exactly at the exceeds-depth threshold (total=33 > 32)."""
    weights = IQPair(I=Square(amplitude=1.0, duration=20), Q=Square(amplitude=0.0, duration=20))
    qp = QProgram()
    for _ in range(33):
        with qp.average(shots=10):
            qp.qblox.acquire(bus="readout", weights=weights)
    return qp


@pytest.fixture(name="exceeds_depth_two_buses")
def fixture_exceeds_depth_two_buses() -> QProgram:
    """33 avg blocks on 'readout' (exceeds-depth) alongside 1 avg block on 'drive' (per-depth).

    Used to verify that the exceeds_depth flag is scoped per bus and does not bleed across buses.
    """
    weights = IQPair(I=Square(amplitude=1.0, duration=20), Q=Square(amplitude=0.0, duration=20))
    qp = QProgram()
    for _ in range(33):
        with qp.average(shots=10):
            qp.qblox.acquire(bus="readout", weights=weights)
    with qp.average(shots=10):
        qp.qblox.acquire(bus="drive", weights=weights)
    return qp


@pytest.fixture(name="single_average_single_acquire")
def fixture_single_average_single_acquire() -> QProgram:
    """1 average block with 1 acquire — baseline single-bin per-depth case."""
    weights = IQPair(I=Square(amplitude=1.0, duration=20), Q=Square(amplitude=0.0, duration=20))
    qp = QProgram()
    with qp.average(shots=10):
        qp.qblox.acquire(bus="readout", weights=weights)
    return qp


@pytest.fixture(name="single_average_two_acquires")
def fixture_single_average_two_acquires() -> QProgram:
    """1 average block with 2 acquires — both share hardware slot 0 with bin indices 0 and 1."""
    weights = IQPair(I=Square(amplitude=1.0, duration=20), Q=Square(amplitude=0.0, duration=20))
    qp = QProgram()
    with qp.average(shots=10):
        qp.qblox.acquire(bus="readout", weights=weights)
        qp.qblox.acquire(bus="readout", weights=weights)
    return qp


@pytest.fixture(name="single_average_33_acquires")
def fixture_single_average_33_acquires() -> QProgram:
    """1 average block with 33 acquires — total > 32 but single block, stays in per-depth path."""
    weights = IQPair(I=Square(amplitude=1.0, duration=20), Q=Square(amplitude=0.0, duration=20))
    qp = QProgram()
    with qp.average(shots=10):
        for _ in range(33):
            qp.qblox.acquire(bus="readout", weights=weights)
    return qp


@pytest.fixture(name="mixed_depth_exceeds_limit")
def fixture_mixed_depth_exceeds_limit() -> QProgram:
    """32 acquires inside an average block + 1 bare acquire — mixed depths with total > 32, must raise."""
    weights = IQPair(I=Square(amplitude=1.0, duration=20), Q=Square(amplitude=0.0, duration=20))
    qp = QProgram()
    with qp.average(shots=10):
        for _ in range(32):
            qp.qblox.acquire(bus="readout", weights=weights)
    qp.qblox.acquire(bus="readout", weights=weights)
    return qp


@pytest.fixture(name="average_with_nested_for_loops")
def fixture_average_with_nested_for_loops() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    frequency = qp.variable(label="frequency", domain=Domain.Frequency)
    gain = qp.variable(label="gain", domain=Domain.Voltage)
    with qp.average(shots=1000):
        with qp.for_loop(variable=gain, start=0, stop=1, step=0.1):
            qp.set_gain(bus="drive", gain=gain)
            with qp.for_loop(variable=frequency, start=0, stop=500, step=10):
                qp.play(bus="drive", waveform=drag_pair)
                qp.sync()
                qp.set_frequency(bus="readout", frequency=frequency)
                qp.play(bus="readout", waveform=readout_pair)
                qp.qblox.acquire(bus="readout", weights=weights_pair)
    return qp


@pytest.fixture(name="measure_program")
def fixture_measure_program() -> QProgram:
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    qp.measure(bus="readout", waveform=readout_pair, weights=weights_pair)
    return qp


@pytest.fixture(name="average_with_parallel_for_loops")
def fixture_average_with_parallel_for_loops() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    frequency = qp.variable(label="frequency", domain=Domain.Frequency)
    gain = qp.variable(label="gain", domain=Domain.Voltage)
    with qp.average(shots=1000):
        with qp.parallel(
            loops=[
                ForLoop(variable=frequency, start=100, stop=200, step=10),
                ForLoop(variable=gain, start=0, stop=1, step=0.1),
            ]
        ):
            qp.set_gain(bus="drive", gain=gain)
            qp.set_frequency(bus="readout", frequency=frequency)
            qp.play(bus="drive", waveform=drag_pair)
            qp.sync()
            qp.play(bus="readout", waveform=readout_pair)
            qp.qblox.acquire(bus="readout", weights=weights_pair)
    return qp


@pytest.fixture(name="for_loop_variable_with_no_target")
def fixture_for_loop_variable_with_no_target() -> QProgram:
    qp = QProgram()
    variable = qp.variable(label="float_scalar", domain=Domain.Scalar, type=float)
    with qp.average(shots=1000):
        with qp.for_loop(variable=variable, start=0, stop=100, step=4):
            qp.set_frequency(bus="drive", frequency=100)
            qp.set_phase(bus="drive", phase=90)
    return qp


@pytest.fixture(name="play_operation_with_waveforms_of_different_length")
def fixture_play_operation_with_waveforms_of_different_length() -> QProgram:
    qp = QProgram()
    waveform_pair = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=1.0, duration=80))
    qp.play(bus="drive", waveform=waveform_pair)
    return qp


@pytest.fixture(name="multiple_play_operations_with_same_waveform")
def fixture_multiple_play_operations_with_same_waveform() -> QProgram:
    qp = QProgram()
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    qp.play(bus="drive", waveform=drag_pair)
    qp.play(bus="drive", waveform=drag_pair)
    qp.play(bus="drive", waveform=IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2))
    return qp


@pytest.fixture(name="set_trigger")
def fixture_set_trigger() -> QProgram:
    qp = QProgram()
    qp.set_trigger(bus="drive", duration=100, outputs=1)
    qp.wait(bus="drive", duration=100)
    return qp


@pytest.fixture(name="wait_trigger")
def fixture_wait_trigger() -> QProgram:
    qp = QProgram()
    # With update parameter pending
    qp.set_frequency(bus="drive", frequency=1e6)
    qp.set_frequency(bus="readout", frequency=1e6)
    qp.wait_trigger(bus="drive", duration=4)
    qp.set_frequency(bus="drive", frequency=1e6)
    # A non-default port is passed, but on Qblox every wait_trigger must resolve to the external
    # trigger address (EXT_TRIGGER_ADDRESS = 15); the port argument is ignored (see QHC-1593).
    qp.wait_trigger(bus="drive", duration=1000, port=7)
    qp.set_frequency(bus="drive", frequency=1e6)
    qp.wait_trigger(bus="drive", duration=70000, port=7)

    # No instructions pending
    qp.wait_trigger(bus="drive", duration=1000, port=7)
    qp.wait_trigger(bus="drive", duration=70000, port=7)
    return qp


@pytest.fixture(name="wait_trigger_upd_param_extension")
def fixture_wait_trigger_upd_param_extension() -> QProgram:
    qp = QProgram()
    qp.wait(bus="drive", duration=100)
    qp.wait(bus="readout", duration=100)
    # With update parameter pending, on drive only
    qp.set_frequency(bus="drive", frequency=1e6)
    qp.wait_trigger(bus="drive", duration=4)
    return qp


@pytest.fixture(name="multiple_play_operations_with_no_Q_waveform")
def fixture_multiple_play_operations_with_no_Q_waveform() -> QProgram:
    qp = QProgram()
    gaussian = Gaussian(amplitude=1.0, duration=40, num_sigmas=4)
    qp.play(bus="drive", waveform=gaussian)
    qp.play(bus="drive", waveform=gaussian)
    qp.play(bus="drive", waveform=Gaussian(amplitude=1.0, duration=40, num_sigmas=4))
    return qp


@pytest.fixture(name="play_square_waveforms_with_optimization")
def fixture_play_square_waveforms_with_optimization() -> QProgram:
    qp = QProgram()
    qp.play(bus="drive", waveform=IQPair(I=Square(1.0, duration=25), Q=Square(0.5, duration=25)))
    qp.play(bus="drive", waveform=Square(1.0, duration=50))
    qp.play(bus="drive", waveform=Square(1.0, duration=500))
    qp.play(bus="drive", waveform=IQPair(I=Square(1.0, duration=500), Q=Square(0.0, duration=500)))
    qp.play(bus="drive", waveform=Square(1.0, duration=50_000))
    qp.play(bus="drive", waveform=Square(1.0, duration=9790223))
    qp.play(bus="drive", waveform=IQPair(I=Square(1.0, duration=9790223), Q=Square(1.0, duration=9790223)))
    qp.play(bus="drive", waveform=Square(0.5, duration=1234567))
    return qp


@pytest.fixture(name="play_square_smooth_waveforms_with_optimization")
def fixture_play_square_smooth_waveforms_with_optimization() -> QProgram:
    qp = QProgram()
    qp.play(
        bus="drive",
        waveform=IQPair(
            I=FlatTop(1.0, duration=25, smooth_duration=10), Q=FlatTop(0.5, duration=25, smooth_duration=10)
        ),
    )
    qp.play(bus="drive", waveform=FlatTop(1.0, duration=50, smooth_duration=10))
    qp.play(bus="drive", waveform=FlatTop(1.0, duration=500, smooth_duration=10))
    qp.play(
        bus="drive",
        waveform=IQPair(
            I=FlatTop(1.0, duration=25, smooth_duration=1, buffer=1),
            Q=FlatTop(0.5, duration=25, smooth_duration=1, buffer=1),
        ),
    )
    qp.play(bus="drive", waveform=FlatTop(1.0, duration=50, smooth_duration=1, buffer=1))
    qp.play(bus="drive", waveform=FlatTop(1.0, duration=104, smooth_duration=1, buffer=1))
    qp.play(bus="drive", waveform=FlatTop(1.0, duration=500, smooth_duration=1, buffer=1))
    qp.play(
        bus="drive",
        waveform=IQPair(
            I=FlatTop(1.0, duration=500, smooth_duration=10), Q=FlatTop(0.5, duration=500, smooth_duration=10)
        ),
    )
    qp.play(bus="drive", waveform=FlatTop(1.0, duration=50_000, smooth_duration=10))
    qp.play(bus="drive", waveform=FlatTop(1.0, duration=9790223, smooth_duration=10))
    qp.play(
        bus="drive",
        waveform=IQPair(
            I=FlatTop(1.0, duration=9790223, smooth_duration=10), Q=FlatTop(1.0, duration=9790223, smooth_duration=10)
        ),
    )
    qp.play(bus="drive", waveform=FlatTop(0.5, duration=1234567, smooth_duration=10))
    qp.play(
        bus="drive",
        waveform=IQPair(
            I=FlatTop(1.0, duration=1234567, smooth_duration=10), Q=FlatTop(1.0, duration=1234567, smooth_duration=10)
        ),
    )
    return qp


@pytest.fixture(name="play_operation_with_variable_in_waveform")
def fixture_play_operation_with_variable_in_waveform() -> QProgram:
    qp = QProgram()
    amplitude = qp.variable(label="amplitude", domain=Domain.Voltage)
    qp.play(bus="drive", waveform=Square(amplitude=amplitude, duration=100))
    return qp


@pytest.fixture(name="update_latched_param")
def update_latched_param() -> QProgram:
    qp = QProgram()
    qp.set_offset("drive", 1, 0)
    qp.play(bus="drive", waveform=Square(amplitude=1, duration=100))
    qp.set_phase("drive", 1)
    qp.wait(bus="drive", duration=4)
    qp.play(bus="drive", waveform=Square(amplitude=1, duration=100))
    qp.set_gain("drive", 1)
    qp.wait(bus="drive", duration=100)
    qp.play(bus="drive", waveform=Square(amplitude=1, duration=5))
    qp.set_frequency("drive", 1e6)
    qp.wait(bus="drive", duration=100000)
    qp.play(bus="drive", waveform=Square(amplitude=1, duration=5))
    qp.set_gain("drive", 1)
    qp.wait(bus="drive", duration=4)
    qp.play(bus="drive", waveform=Square(amplitude=1, duration=5))
    qp.set_offset("drive", 1, 0)
    qp.wait(bus="drive", duration=6)
    return qp

@pytest.fixture(name="dynamic_sync")
def fixture_dynamic_sync() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    duration = qp.variable(label="time", domain=Domain.Time)
    with qp.for_loop(variable=duration, start=100, stop=200, step=10):
        qp.play(bus="drive", waveform=drag_pair)
        qp.wait(bus="drive", duration=duration)
        qp.sync()
        qp.wait(bus="drive", duration=duration-30)
        qp.measure(bus="readout", waveform=readout_pair, weights=weights_pair)
    return qp

@pytest.fixture(name="dynamic_sync_long_wait")
def fixture_dynamic_sync_long_wait() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    qp = QProgram()
    duration = qp.variable(label="time", domain=Domain.Time)
    with qp.for_loop(variable=duration, start=0, stop=200_000, step=10):
        qp.play(bus="drive", waveform=drag_pair)
        qp.wait(bus="drive", duration=duration)
        qp.sync()
        qp.measure(bus="readout", waveform=readout_pair, weights=weights_pair)
        qp.sync()
    return qp

@pytest.fixture(name="dynamic_sync_variable_expression_difference")
def fixture_dynamic_sync_variable_expression_difference() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    duration = qp.variable(label="time", domain=Domain.Time)
    with qp.for_loop(variable=duration, start=100, stop=200, step=10):
        qp.play(bus="drive", waveform=drag_pair)
        qp.wait(bus="drive", duration=duration-50)
        qp.sync()
        qp.wait(bus="drive", duration=50-duration)
        qp.sync() 
        qp.measure(bus="readout", waveform=readout_pair, weights=weights_pair)
        qp.sync()
    return qp

@pytest.fixture(name="dynamic_sync_variable_expression_sum")
def fixture_dynamic_sync_variable_expression_sum() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    duration = qp.variable(label="time", domain=Domain.Time)
    with qp.for_loop(variable=duration, start=100, stop=50_000, step=10):
        qp.play(bus="drive", waveform=drag_pair)
        qp.wait(bus="drive", duration=duration+500)
        qp.sync()
        qp.wait(bus="drive", duration=duration+20_000)
        qp.sync()
        qp.measure(bus="readout", waveform=readout_pair, weights=weights_pair)
        qp.sync()
    return qp

@pytest.fixture(name="dynamic_sync_delay")
def fixture_dynamic_sync_delay() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    duration = qp.variable(label="time", domain=Domain.Time)
    with qp.for_loop(variable=duration, start=100, stop=200, step=10):
        qp.play(bus="drive", waveform=drag_pair)
        qp.wait(bus="drive", duration=duration)
        qp.sync()
        qp.measure(bus="readout", waveform=readout_pair, weights=weights_pair)
    return qp

@pytest.fixture(name="measure_reset_program")
def fixture_measure_reset_program() -> QProgram:
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    drag_wf = IQDrag(amplitude=1.0, duration=100, num_sigmas=5, drag_coefficient=1.5)
    qp.qblox.measure_reset(bus="readout", waveform=readout_pair, weights=weights_pair, control_bus="drive", reset_pulse=drag_wf)
    return qp


@pytest.fixture(name="wait_comprised_between_65535_65538")
def fixture_wait_comprised_between_65535_65538() -> QProgram:
    qp = QProgram()
    qp.wait("drive",duration=65535*2)
    qp.play("drive", Square(1,20))
    qp.wait(bus="drive", duration=65535)
    qp.play("drive", Square(1,20))
    qp.wait(bus="drive", duration=65537)
    return qp


@pytest.fixture(name="single_bin_different_depth_qp")
def fixture_single_bin_different_depth_qp() -> QProgram:
    qp = QProgram()

    weights_shape = IQPair(I=Square(amplitude=1, duration=10), Q=Square(amplitude=0, duration=10))
    square_wf = IQPair(I=Square(amplitude=1, duration=10), Q=Square(amplitude=0, duration=10))

    with qp.average(100):
        qp.measure(bus=f"readout",
            waveform=square_wf,
            weights=weights_shape)
        qp.measure(bus=f"readout",
            waveform=square_wf,
            weights=weights_shape)

    qp.measure(bus=f"readout",
                waveform=square_wf,
                weights=weights_shape)
    qp.measure(bus=f"readout",
                waveform=square_wf,
                weights=weights_shape)
    return qp

@pytest.fixture(name="bus_mappping_acquire")
def fixture_bus_mappping_acquire() -> QProgram:
    qp = QProgram()
    square_wf = IQPair(I=Square(amplitude=1, duration=10), Q=Square(amplitude=0, duration=10))
    with qp.average(10):
        qp.play("drive", square_wf)
        qp.measure(bus=f"readout",
                    waveform=square_wf,
                    weights=square_wf,)
        qp.measure(bus=f"readout",
                waveform=square_wf,
                weights=square_wf,)
        qp.wait("readout",100)
    qp.measure(bus=f"readout",
                waveform=square_wf,
                weights=square_wf,)
    return qp

@pytest.fixture(name="calibration_reset")
def fixture_calibration_reset() -> Calibration:
    drag_reset = IQDrag(amplitude=0.5, duration=100, num_sigmas=4.5, drag_coefficient=-4.5)
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    calibration_reset = Calibration()
    calibration_reset.add_waveform(bus="readout_q0_bus", name="readout", waveform=readout_pair)
    calibration_reset.add_weights(bus="readout_q0_bus", name="weights", weights=weights_pair)
    calibration_reset.add_waveform(bus="drive_q0_bus", name="drag_reset", waveform=drag_reset)
    return calibration_reset

@pytest.fixture(name="measure_reset_calibrated_bus_mapping")
def fixture_measure_reset_calibrated_bus_mapping() -> QProgram:
    qp = QProgram()
    qp.qblox.measure_reset(bus="readout_bus", waveform="readout", weights="weights", control_bus="drive_bus", reset_pulse="drag_reset")
    return qp



@pytest.fixture(name="cryoscope_qprogram")
def fixture_cryoscope_qprogram() -> QProgram:
    qp = QProgram()
    HW_AVG = 2000
    REPETITION_DURATION = 200_000
    POST_DRIVE_BUFFER = 30
    POST_FLUX_BUFFER = 30
    AMPLITUDE_VALUES = np.linspace(-.3, .3, num=21)
    DURATION_VALUES = np.arange(80, 160, step=1)
    T_SEP = np.max(DURATION_VALUES) + 100 
    flux_wf = Square(amplitude = 1, duration = 500)
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    flux_amplitude = qp.variable(label='flux_amplitude', domain = Domain.Voltage)
    square_wf = Square(amplitude=1, duration=1385)
    square_iq = IQPair(I=square_wf, Q=square_wf)
    time = qp.variable(label='time', domain = Domain.Time)
    qp.set_gain(bus=f"drive", gain=1)
    qp.set_gain(bus=f"readout", gain=1)
    with qp.average(HW_AVG):
        with qp.for_loop(variable = flux_amplitude, start=AMPLITUDE_VALUES[0], stop=AMPLITUDE_VALUES[-1], step=AMPLITUDE_VALUES[1]-AMPLITUDE_VALUES[0]):
            with qp.for_loop(variable = time, start=DURATION_VALUES[0], stop=DURATION_VALUES[-1], step=DURATION_VALUES[1]-DURATION_VALUES[0]):
            
                qp.set_gain(bus=f'flux', gain=flux_amplitude)
                qp.sync()
                qp.play(bus=f"drive", waveform=drag_pair)
                qp.sync()
                qp.wait(bus=f"flux",duration=POST_DRIVE_BUFFER)
                qp.sync()

                # play a flux pulse of varying duration
                qp.qblox.play(bus=f'flux', waveform=flux_wf,wait_time=4)
                qp.wait(bus=f"drive",duration=time)
                qp.sync()
                qp.qblox.play(bus=f'flux', waveform=Square(0,500),wait_time=4)

                qp.wait(bus=f"drive",duration=POST_FLUX_BUFFER+ T_SEP-time)
                qp.play(bus=f"drive", waveform=drag_pair)
                qp.sync()
                qp.wait(bus=f"readout",duration=POST_DRIVE_BUFFER)
                qp.measure(bus=f"readout", waveform=square_iq , weights=square_iq )
                qp.sync()
                qp.wait(bus=f"drive",duration=REPETITION_DURATION)

                qp.sync()
                qp.play(bus=f"drive", waveform=drag_pair)
                qp.sync()
                qp.wait(bus=f"flux",duration=POST_DRIVE_BUFFER)
                qp.sync()

                # play a flux pulse of varying duration
                qp.qblox.play(bus=f'flux', waveform=flux_wf,wait_time=4)
                qp.wait(bus=f"drive",duration=time)
                qp.sync()
                qp.qblox.play(bus=f'flux', waveform=Square(0,500),wait_time=4)
                
                qp.wait(bus=f"drive",duration=POST_FLUX_BUFFER+ T_SEP-time)
                qp.play(bus=f"drive", waveform=drag_pair)
                qp.sync()
                qp.wait(bus=f"readout",duration=POST_DRIVE_BUFFER)
                qp.measure(bus=f"readout", waveform=square_iq, weights=square_iq )
                qp.sync()
                qp.wait(bus=f"drive",duration=REPETITION_DURATION)
                qp.sync()
    return qp

@pytest.fixture(name="dynamic_wait_three_buses_dynamic_static")
def fixture_dynamic_wait_three_buses_dynamic_static() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    qp = QProgram()
    duration = qp.variable(label="time", domain=Domain.Time)
    with qp.for_loop(variable=duration, start=100, stop=200, step=10):
        qp.wait(bus="drive", duration=duration)
        qp.sync()
        qp.play(bus="drive", waveform=drag_pair)
        qp.sync(["drive","readout"])
        qp.wait(bus="drive", duration=duration)
        qp.sync()
        qp.play(bus="flux", waveform=drag_pair)
        qp.sync()
    return qp

@pytest.fixture(name="dynamic_wait_three_buses_static_static")
def fixture_dynamic_wait_three_buses_static_static() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    qp = QProgram()
    duration = qp.variable(label="time", domain=Domain.Time)
    with qp.for_loop(variable=duration, start=100, stop=200, step=10):
        qp.wait(bus="drive", duration=duration)
        qp.sync()
        qp.play(bus="drive", waveform=drag_pair)
        qp.sync(["drive","readout"])
        qp.wait(bus="drive", duration=10)
        qp.sync()
        qp.play(bus="flux", waveform=drag_pair)
        qp.sync()
    return qp

@pytest.fixture(name="variable_expression_one_gain")
def variable_expression_one_gain() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    qp = QProgram()
    gain = qp.variable(label="gain", domain=Domain.Voltage)
    with qp.for_loop(variable=gain, start=0.1, stop=0.9, step=0.1):
        qp.set_gain("drive",gain + 0.1)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_gain("drive",gain - 0.1)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_gain("drive",-0.1 + gain)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_gain("drive", -0.1 - gain)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_gain("drive", 0.1 + gain)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_gain("drive", 0.1 - gain)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_gain("drive", - gain)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_gain("drive", gain -- 0.1)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_gain("drive", gain +-0.1)
        qp.play(bus="drive", waveform=drag_pair)
    return qp

@pytest.fixture(name="variable_expression_offset")
def variable_expression_offset() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    qp = QProgram()
    offset = qp.variable(label="offset", domain=Domain.Voltage)
    with qp.for_loop(variable=offset, start=0.1, stop=0.9, step=0.1):
        qp.set_offset("drive",offset + 0.1)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_offset("drive",offset - 0.1)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_offset("drive",-0.1 + offset)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_offset("drive", -0.1 - offset)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_offset("drive", 0.1 + offset)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_offset("drive", 0.1 - offset)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_offset("drive", - offset)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_offset("drive", offset -- 0.1)
        qp.play(bus="drive", waveform=drag_pair)
        qp.set_offset("drive", offset +-0.1)
        qp.play(bus="drive", waveform=drag_pair)
    return qp

@pytest.fixture(name="variable_expression_two_offset_offseti_variable_expression")
def variable_expression_two_offset() -> QProgram:
    qp = QProgram()
    offset = qp.variable(label="offset", domain=Domain.Voltage)
    with qp.for_loop(variable=offset, start=0, stop=1, step=0.1):
        qp.set_offset(bus="drive", offset_path0=offset+10, offset_path1=30)
    return qp

@pytest.fixture(name="variable_expression_two_offset_offsetq_variable_expression")
def variable_expression_offsetq_variable_expression() -> QProgram:
    qp = QProgram()
    offset = qp.variable(label="offset", domain=Domain.Voltage)
    with qp.for_loop(variable=offset, start=0, stop=1, step=0.1):
        qp.set_offset(bus="drive", offset_path0=10, offset_path1=30+offset)
    return qp


@pytest.fixture(name="variable_expression_two_gains")
def variable_expression_two_gains() -> QProgram:
    drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
    qp = QProgram()
    gain1 = qp.variable(label="gain1", domain=Domain.Voltage)
    gain2 = qp.variable(label="gain2", domain=Domain.Voltage)
    with qp.for_loop(variable=gain1, start=0, stop=1, step=0.1):
        with qp.for_loop(variable=gain2, start=1, stop=0, step=-0.1):
            qp.set_gain("drive", gain1 + gain2)
            qp.play(bus="drive", waveform=drag_pair)
            qp.set_gain("drive", gain1 - gain2)
            qp.play(bus="drive", waveform=drag_pair)
    return qp

@pytest.fixture(name="calibration_crosstalk")
def fixture_calibration_crosstalk() -> Calibration:
    inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
    crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)

    calibration_crosstalk = Calibration()
    calibration_crosstalk.crosstalk_matrix = crosstalk

    return calibration_crosstalk


@pytest.fixture(name="crosstalk_qprogram")
def fixture_crosstalk_qprogram() -> QProgram:
    square_wf = Square(amplitude=0.1, duration=50)
    square_iq = IQPair(I=square_wf, Q=square_wf)
    qp = QProgram()
    offset = qp.variable(label="offset", domain=Domain.Voltage)
    with qp.for_loop(variable=offset, start=0, stop=0.1, step=0.01):
        qp.set_offset(bus="flux1", offset_path0=offset)
        qp.wait(bus="drive", duration=10)
        qp.wait(bus="flux1", duration=10)
        qp.wait(bus="flux2", duration=10)
        qp.set_gain(bus="flux2", gain=0.05)
        qp.play(bus="flux1", waveform=square_wf)
        qp.play(bus="drive", waveform=square_iq)
        qp.sync(["drive","readout"])
        qp.measure(bus="readout", waveform=square_iq, weights=square_iq)
    return qp

@pytest.fixture(name="crosstalk_qprogram_gain_loop")
def fixture_crosstalk_qprogram_gain_loop() -> QProgram:
    square_wf = Square(amplitude=0.1, duration=50)
    square_iq = IQPair(I=square_wf, Q=square_wf)
    qp = QProgram()
    gain = qp.variable(label="gain", domain=Domain.Voltage)
    with qp.for_loop(variable=gain, start=0, stop=0.1, step=0.01):
        qp.set_offset(bus="flux1", offset_path0=0.05)
        qp.wait(bus="drive", duration=10)
        qp.wait(bus="flux1", duration=10)
        qp.wait(bus="flux2", duration=10)
        qp.set_gain(bus="flux2", gain=gain)
        qp.play(bus="flux1", waveform=square_wf)
        qp.play(bus="drive", waveform=square_iq)
        qp.sync(["drive","readout"])
        qp.measure(bus="readout", waveform=square_iq, weights=square_iq)
    return qp

@pytest.fixture(name="crosstalk_qprogram_parallel")
def fixture_crosstalk_qprogram_parallel() -> QProgram:
    square_wf = Square(amplitude=0.1, duration=50)
    qp = QProgram()
    gain_1 = qp.variable(label="gain_1", domain=Domain.Voltage)
    gain_2 = qp.variable(label="gain_2", domain=Domain.Voltage)
    offset_1 = qp.variable(label="offset_1", domain=Domain.Voltage)
    offset_2 = qp.variable(label="offset_2", domain=Domain.Voltage)
    with qp.parallel(loops=[ForLoop(variable=gain_1, start=0, stop=0.1, step=0.01), ForLoop(variable=gain_2, start=0.1, stop=0, step=-0.01)]):
        qp.set_gain(bus="flux1", gain=gain_1)
        qp.set_gain(bus="flux2", gain=gain_2)
        qp.play(bus="flux1", waveform=square_wf)
    with qp.parallel(loops=[ForLoop(variable=offset_1, start=0, stop=0.1, step=0.01), ForLoop(variable=offset_2, start=0.1, stop=0, step=-0.01)]):
        qp.set_offset(bus="flux1", offset_path0=offset_1)
        qp.set_offset(bus="flux2", offset_path0=offset_2)
        qp.wait(bus="flux1", duration=10)
        qp.wait(bus="flux2", duration=10)
    return qp

@pytest.fixture(name="crosstalk_qprogram_plays")
def fixture_crosstalk_qprogram_plays() -> QProgram:
    square_wf = Square(amplitude=0.1, duration=50)
    flattop_iq = FlatTop(amplitude=0.1, duration=50, smooth_duration=10)
    arbitrary = Arbitrary(samples=np.linspace(0, 0.1, 50))
    qp = QProgram()
    qp.play(bus="flux1", waveform=square_wf)
    qp.play(bus="flux1", waveform=flattop_iq)
    qp.play(bus="flux1", waveform=arbitrary)
    qp.wait(bus="flux1", duration=10)
    qp.wait(bus="flux2", duration=10)
    qp.play(bus="flux1", waveform=square_wf)
    qp.play(bus="flux2", waveform=flattop_iq)
    return qp

@pytest.fixture(name="crosstalk_qprogram_double_gain_loop")
def fixture_crosstalk_qprogram_double_gain_loop() -> QProgram:
    square_wf = Square(amplitude=0.1, duration=50)
    qp = QProgram()
    gain_1 = qp.variable(label="gain_1", domain=Domain.Voltage)
    gain_2 = qp.variable(label="gain_2", domain=Domain.Voltage)
    with qp.for_loop(variable=gain_1, start=0, stop=0.1, step=0.01):
        with qp.for_loop(variable=gain_2, start=0.1, stop=0, step=-0.01):
            qp.set_gain(bus="flux1", gain=gain_1)
            qp.set_gain(bus="flux2", gain=gain_2)
            qp.play(bus="flux1", waveform=square_wf)
    return qp

@pytest.fixture(name="crosstalk_qprogram_double_offset_loop")
def fixture_crosstalk_qprogram_double_offset_loop() -> QProgram:
    square_wf = Square(amplitude=0.1, duration=50)
    qp = QProgram()
    offset_1 = qp.variable(label="offset_1", domain=Domain.Voltage)
    offset_2 = qp.variable(label="offset_2", domain=Domain.Voltage)
    with qp.for_loop(variable=offset_1, start=0, stop=0.1, step=0.01):
        with qp.for_loop(variable=offset_2, start=0.1, stop=0, step=-0.01):
            qp.set_offset(bus="flux1", offset_path0=offset_1)
            qp.set_offset(bus="flux2", offset_path0=offset_2)
            qp.play(bus="flux1", waveform=square_wf)
    return qp

@pytest.fixture(name="inner_average_outer_sweep")
def inner_average_outer_sweep() -> QProgram:
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    frequency = qp.variable(label="frequency", domain=Domain.Frequency)
    with qp.for_loop(variable=frequency, start=100, stop=200, step=10):
        with qp.average(shots=100):
            qp.set_frequency(bus="readout", frequency=frequency)
            qp.measure(bus="readout", waveform=readout_pair, weights=weights_pair)
    return qp


@pytest.fixture(name="non_linear_crosstalk_qprogram")
def fixture_non_linear_crosstalk_qprogram() -> QProgram:
    square_wf = Square(amplitude=0.1, duration=50)
    square_iq = IQPair(I=square_wf, Q=square_wf)
    qp = QProgram()
    offset = qp.variable(label="offset", domain=Domain.Voltage)
    with qp.for_loop(variable=offset, start=0, stop=0.1, step=0.08):
        qp.set_offset(bus="flux1", offset_path0=offset)
        qp.wait(bus="drive", duration=10)
        qp.wait(bus="flux1", duration=10)
        qp.wait(bus="flux2", duration=10)
        qp.set_gain(bus="flux2", gain=0.05)
        qp.play(bus="flux1", waveform=square_wf)
        qp.play(bus="drive", waveform=square_iq)
        qp.sync(["drive", "readout"])
        qp.measure(bus="readout", waveform=square_iq, weights=square_iq)
    return qp


@pytest.fixture(name="non_linear_crosstalk_qprogram_inner_non_flux_loop")
def fixture_non_linear_crosstalk_qprogram_inner_non_flux_loop() -> QProgram:
    square_wf = Square(amplitude=0.1, duration=50)
    square_iq = IQPair(I=square_wf, Q=square_wf)
    qp = QProgram()
    frequency = qp.variable(label="frequency", domain=Domain.Frequency)
    offset = qp.variable(label="offset", domain=Domain.Voltage)
    with qp.for_loop(variable=offset, start=0, stop=0.1, step=0.08):
        with qp.for_loop(variable=frequency, start=100, stop=200, step=10):
            qp.set_frequency(bus="drive", frequency=frequency)
            qp.set_offset(bus="flux2", offset_path0=offset)
            qp.wait(bus="drive", duration=10)
            qp.play(bus="flux1", waveform=square_wf)
            qp.play(bus="drive", waveform=square_iq)
            qp.sync(["drive", "readout"])
            qp.measure(bus="readout", waveform=square_iq, weights=square_iq)
    return qp


@pytest.fixture(name="non_linear_crosstalk_qprogram_gain")
def fixture_non_linear_crosstalk_qprogram_gain() -> QProgram:
    square_wf = Square(amplitude=0.1, duration=50)
    square_iq = IQPair(I=square_wf, Q=square_wf)
    qp = QProgram()
    gain = qp.variable(label="gain", domain=Domain.Voltage)
    with qp.for_loop(variable=gain, start=0, stop=0.1, step=0.08):
        qp.set_offset(bus="flux1", offset_path0=0.05)
        qp.wait(bus="drive", duration=10)
        qp.wait(bus="flux1", duration=10)
        qp.wait(bus="flux2", duration=10)
        qp.set_gain(bus="flux2", gain=gain)
        qp.play(bus="flux1", waveform=square_wf)
        qp.play(bus="drive", waveform=square_iq)
        qp.sync(["drive", "readout"])
        qp.measure(bus="readout", waveform=square_iq, weights=square_iq)
    return qp


@pytest.fixture(name="non_linear_crosstalk_qprogram_parallel")
def fixture_non_linear_crosstalk_qprogram_parallel() -> QProgram:
    square_wf = Square(amplitude=0.1, duration=50)
    qp = QProgram()
    gain_1 = qp.variable(label="gain_1", domain=Domain.Voltage)
    gain_2 = qp.variable(label="gain_2", domain=Domain.Voltage)
    offset_1 = qp.variable(label="offset_1", domain=Domain.Voltage)
    offset_2 = qp.variable(label="offset_2", domain=Domain.Voltage)
    with qp.parallel(
        loops=[
            ForLoop(variable=gain_1, start=0, stop=0.1, step=0.08),
            ForLoop(variable=gain_2, start=0.1, stop=0, step=-0.08),
        ]
    ):
        qp.set_gain(bus="flux1", gain=gain_1)
        qp.set_gain(bus="flux2", gain=gain_2)
        qp.play(bus="flux1", waveform=square_wf)
    with qp.parallel(
        loops=[
            ForLoop(variable=offset_1, start=0, stop=0.1, step=0.08),
            ForLoop(variable=offset_2, start=0.1, stop=0, step=-0.08),
        ]
    ):
        qp.set_offset(bus="flux1", offset_path0=offset_1)
        qp.set_offset(bus="flux2", offset_path0=offset_2)
        qp.wait(bus="flux1", duration=10)
        qp.wait(bus="flux2", duration=10)
    return qp


@pytest.fixture(name="non_linear_crosstalk_qprogram_double_loop")
def fixture_non_linear_crosstalk_qprogram_double_offset_loop() -> QProgram:
    square_wf = Square(amplitude=0.1, duration=50)
    qp = QProgram()
    offset_1 = qp.variable(label="offset_1", domain=Domain.Voltage)
    offset_2 = qp.variable(label="offset_2", domain=Domain.Voltage)
    with qp.for_loop(variable=offset_1, start=0, stop=0.1, step=0.08):
        with qp.for_loop(variable=offset_2, start=0.1, stop=0, step=-0.08):
            qp.set_offset(bus="flux1", offset_path0=offset_1)
            qp.set_offset(bus="flux2", offset_path0=offset_2)
            qp.play(bus="flux1", waveform=square_wf)
    return qp


@pytest.fixture(name="non_linear_crosstalk_qprogram_double_gain_loop")
def fixture_non_linear_crosstalk_qprogram_double_gain_loop() -> QProgram:
    square_wf = Square(amplitude=0.1, duration=50)
    qp = QProgram()
    gain_1 = qp.variable(label="gain_1", domain=Domain.Voltage)
    gain_2 = qp.variable(label="gain_2", domain=Domain.Voltage)
    with qp.for_loop(variable=gain_1, start=0, stop=0.1, step=0.08):
        with qp.for_loop(variable=gain_2, start=0.1, stop=0, step=-0.08):
            qp.set_gain(bus="flux1", gain=gain_1)
            qp.set_gain(bus="flux2", gain=gain_2)
            qp.play(bus="flux1", waveform=square_wf)
    return qp

@pytest.fixture(name="inner_average_outer_sweep_two_measures")
def inner_average_outer_sweep_two_measures() -> QProgram:
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    frequency = qp.variable(label="frequency", domain=Domain.Frequency)
    with qp.for_loop(variable=frequency, start=100, stop=200, step=10):
        with qp.average(shots=100):
            qp.set_frequency(bus="readout", frequency=frequency)
            qp.measure(bus="readout", waveform=readout_pair, weights=weights_pair)
            qp.measure(bus="readout", waveform=readout_pair, weights=weights_pair)
    return qp

@pytest.fixture(name="inner_average_outer_sweep_three_measures")
def inner_average_outer_sweep_three_measures() -> QProgram:
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    frequency = qp.variable(label="frequency", domain=Domain.Frequency)
    with qp.for_loop(variable=frequency, start=100, stop=200, step=10):
        with qp.average(shots=100):
            qp.set_frequency("readout", frequency)
            qp.measure(bus="readout", waveform=readout_pair, weights=weights_pair)
            qp.measure(bus="readout", waveform=readout_pair, weights=weights_pair)
            qp.measure(bus="readout", waveform=readout_pair, weights=weights_pair)
    return qp

@pytest.fixture(name="average_only_two_measures")
def average_only_two_measures() -> QProgram:
    readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
    weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
    qp = QProgram()
    with qp.average(shots=100):
        qp.measure(bus="readout", waveform=readout_pair, weights=weights_pair)
        qp.measure(bus="readout", waveform=readout_pair, weights=weights_pair)
    return qp


@pytest.fixture(name="qblox_play_zero_wait_time")
def fixture_qblox_play_zero_wait_time() -> QProgram:
    qp = QProgram()
    qp.qblox.play(bus="drive", waveform=Square(amplitude=1, duration=200), wait_time=0)
    return qp


@pytest.fixture(name="qblox_play_none_wait_time")
def fixture_qblox_play_none_wait_time() -> QProgram:
    qp = QProgram()
    qp.qblox.play(bus="drive", waveform=Square(amplitude=1, duration=99), wait_time=None)
    return qp


class TestQBloxCompiler:
    def test_play_named_operation_and_bus_mapping(self, play_named_operation: QProgram, calibration: Calibration):
        compiler = QbloxCompiler()
        output = compiler.compile(
            qprogram=play_named_operation, bus_mapping={"drive": "drive_q0"}, calibration=calibration
        )

        assert len(output.sequences) == 1
        assert "drive_q0" in output.sequences
        assert isinstance(output.sequences["drive_q0"], QPy.Sequence)

    def test_qdac_bus_ignored(self, run_qdac_buses: QProgram):

        compiler = QbloxCompiler()
        output = compiler.compile(
            qprogram=run_qdac_buses, bus_mapping={"drive": "drive_q0"}, qblox_buses=["drive_q0"]
        )

        assert len(output.sequences) == 1
        assert "drive_q0" in output.sequences
        assert isinstance(output.sequences["drive_q0"], QPy.Sequence)

    def test_qdac_sync_raises_error(self, run_qdac_sync: QProgram):

        compiler = QbloxCompiler()

        with pytest.raises(ValueError, match="Non QBLOX buses not allowed inside sync function"):
            compiler.compile(qprogram=run_qdac_sync, bus_mapping={"drive": "drive_q0"}, qblox_buses=["drive_q0"])

    def test_set_trigger(self, set_trigger: QProgram):

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=set_trigger)
        assert len(sequences) == 1
        assert "drive" in sequences

        drive_str = """
                setup:
                                wait_sync        4
                                set_mrk          0
                                upd_param        4

                main:
                                set_mrk          1
                                upd_param        100
                                set_mrk          0
                                upd_param        100
                                set_mrk          0
                                upd_param        4
                                stop
            """
        assert is_q1asm_equal(sequences["drive"], drive_str)

        # RF example with the right markers
        sequences, _ = compiler.compile(qprogram=set_trigger, markers={"drive": "1100"})
        assert len(sequences) == 1
        assert "drive" in sequences

        drive_str = """
                setup:
                                wait_sync        4
                                set_mrk          12
                                upd_param        4

                main:
                                set_mrk          13
                                upd_param        100
                                set_mrk          12
                                upd_param        100
                                set_mrk          0
                                upd_param        4
                                stop
            """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_set_trigger_raises_no_output_error(self):
        qp = QProgram()
        qp.set_trigger(bus="drive", duration=10)

        compiler = QbloxCompiler()

        with pytest.raises(ValueError, match="Missing qblox trigger outputs at qp.set_trigger."):
            compiler.compile(qprogram=qp)

    def test_set_trigger_raises_output_out_of_range_error(self):
        qp = QProgram()
        qp.set_trigger(bus="drive", duration=10, outputs=5)

        compiler = QbloxCompiler()

        with pytest.raises(ValueError, match="Low frequency modules only have 4 trigger outputs, out of range"):
            compiler.compile(qprogram=qp)
            pass

        compiler._markers = {"drive": "1100"}
        with pytest.raises(ValueError, match="RF modules only have 2 trigger outputs, either 1 or 2"):
            compiler.compile(qprogram=qp, markers={"drive": "1100"})
            pass

    def test_wait_trigger(self, wait_trigger: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=wait_trigger)

        assert len(sequences["drive"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            set_freq         4000000
                            upd_param        4
                            wait_trigger     15, 4
                            set_freq         4000000
                            upd_param        4
                            wait_trigger     15, 1000
                            set_freq         4000000
                            upd_param        4
                            wait_trigger     15, 65535
                            wait             4465
                            wait_trigger     15, 1000
                            wait_trigger     15, 65535
                            wait             4465
                            set_mrk          0
                            upd_param        4
                            stop
        """

        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            set_freq         4000000
                            upd_param        4
                            wait_trigger     15, 4
                            wait             4
                            wait_trigger     15, 1000
                            wait             4
                            wait_trigger     15, 65535
                            wait             4465
                            wait_trigger     15, 1000
                            wait_trigger     15, 65535
                            wait             4465
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_requires_external_trigger(self):
        """The output requires the external trigger only for a wait_trigger on a qblox bus or an if_trigger."""
        qp = QProgram()
        qp.play(bus="drive", waveform=Square(amplitude=1.0, duration=100))
        assert QbloxCompiler().compile(qprogram=qp).requires_external_trigger is False

        qp_wait_trigger = QProgram()
        qp_wait_trigger.play(bus="drive", waveform=Square(amplitude=1.0, duration=100))
        qp_wait_trigger.wait_trigger(bus="flux", duration=100)
        assert QbloxCompiler().compile(qprogram=qp_wait_trigger, qblox_buses=["drive"]).requires_external_trigger is False
        assert (
            QbloxCompiler().compile(qprogram=qp_wait_trigger, qblox_buses=["drive", "flux"]).requires_external_trigger
            is True
        )

        qp_if_trigger = QProgram()
        with qp_if_trigger.if_trigger(expected_wait_time_ns=2252):
            qp_if_trigger.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))
        assert QbloxCompiler().compile(qprogram=qp_if_trigger, qblox_buses=["readout"]).requires_external_trigger is True

    def test_wait_trigger_extends_bus_without_pending_upd_param_to_match_upd_param_floor(
        self, wait_trigger_upd_param_extension: QProgram
    ):
        """A bus with a pending upd_param flushes it with its own upd_param instruction before the
        wait_trigger; every other bus in the same wait_trigger gets an extra 4 ns wait so all buses
        stay in sync."""
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=wait_trigger_upd_param_extension)

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            wait             100
                            set_freq         4000000
                            upd_param        4
                            wait_trigger     15, 4
                            set_mrk          0
                            upd_param        4
                            stop
        """
        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            wait             104
                            wait_trigger     15, 4
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_wait_trigger_duration_above_max_wait_is_not_overshot(self):
        """A wait_trigger longer than INST_MAX_WAIT must be split by LongWait without dropping the remainder."""
        qp = QProgram()
        qp.wait_trigger(bus="drive", duration=70000)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp)

        total_duration = 0
        for line in repr(sequences["drive"]._program).splitlines():
            tokens = line.split()
            if not tokens:
                continue
            if tokens[0] == "wait_trigger":
                total_duration += int(tokens[2])
            elif tokens[0] == "wait":
                total_duration += int(tokens[1])
        assert total_duration == 70000

    def test_wait_trigger_var_duration_raises_error_mapping(self):

        qp = QProgram()
        duration = qp.variable(label="duration", domain=Domain.Time)
        with qp.for_loop(variable=duration, start=4, stop=100, step=4):
            qp.wait_trigger(bus="drive", duration=duration)

        compiler = QbloxCompiler()
        with pytest.raises(ValueError, match="WaitTrigger does not support variable sweep in a loop."):
            compiler.compile(qprogram=qp)

    def test_wait_trigger_var_duration_raises_error_handler(self):

        qp = QProgram()
        duration = qp.variable(label="duration", domain=Domain.Time)
        with qp.for_loop(variable=duration, start=4, stop=100, step=4):
            qp.wait(bus="drive", duration=duration)
            qp.wait_trigger(bus="drive", duration=duration)

        compiler = QbloxCompiler()
        with pytest.raises(ValueError, match="Wait trigger duration cannot be a Variable, it must be an int."):
            compiler.compile(qprogram=qp)

    def test_if_trigger_explicit_wait_time(self):
        qp = QProgram()
        with qp.if_trigger(expected_wait_time_ns=2252):
            with qp.average(shots=10):
                qp.qblox.acquire(
                    bus="readout",
                    weights=IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100)),
                )

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp, qblox_buses=["readout"])

        readout_str = """
            setup:
                            set_latch_en     1, 4
                            wait_sync        4
                            set_mrk          0
                            upd_param        4
                            wait_trigger     15, 4

            main:
                            wait             252
                            set_cond         1, 16384, 0, 4 # trigger condition met
                            move             10, R0
            avg_0:
                            acquire_weighed  0, 0, 0, 1, 100
                            loop             R0, @avg_0
                            set_cond         0, 0, 0, 4
                            set_cond         1, 16384, 1, 4 # trigger condition not met
                            wait             964
                            set_cond         0, 0, 1, 4
                            latch_rst        4
                            wait             992
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_if_trigger_derives_wait_time_from_qdac_dwell(self):
        qp = QProgram()
        qp.qdac.play(bus="qdac_flux", waveform=Square(1, 100), dwell=3)
        qp.set_trigger(bus="qdac_flux", duration=100, position="step")
        with qp.if_trigger():
            with qp.average(shots=10):
                qp.qblox.acquire(
                    bus="readout",
                    weights=IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100)),
                )

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp, qblox_buses=["readout"])

        assert compiler._conditional.expected_wait_time_ns == 3000

        readout_str = """
            setup:
                            set_latch_en     1, 4
                            wait_sync        4
                            set_mrk          0
                            upd_param        4
                            wait_trigger     15, 4

            main:
                            wait             252
                            set_cond         1, 16384, 0, 4 # trigger condition met
                            move             10, R0
            avg_0:
                            acquire_weighed  0, 0, 0, 1, 100
                            loop             R0, @avg_0
                            set_cond         0, 0, 0, 4
                            set_cond         1, 16384, 1, 4 # trigger condition not met
                            wait             964
                            set_cond         0, 0, 1, 4
                            latch_rst        4
                            wait             1740
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_if_trigger_for_loop_scales_padding(self):
        """A ForLoop nested inside qp.if_trigger() must have its real-time instruction count scaled by its
        iteration count, same as Average, since its body actually repeats that many times at runtime."""
        qp = QProgram()
        idx = qp.variable(label="idx", domain=Domain.Time)
        with qp.if_trigger(expected_wait_time_ns=3000):
            with qp.for_loop(variable=idx, start=4, stop=12, step=4):  # 3 iterations
                qp.wait(bus="readout", duration=100)
                qp.qblox.acquire(
                    bus="readout",
                    weights=IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100)),
                )

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp, qblox_buses=["readout"])

        readout_str = """
            setup:
                            set_latch_en     1, 4
                            wait_sync        4
                            set_mrk          0
                            upd_param        4
                            wait_trigger     15, 4

            main:
                            wait             252
                            set_cond         1, 16384, 0, 4 # trigger condition met
                            move             1, R0
                            move             0, R1
                            move             0, R2
                            move             4, R3
                            move             3, R4
            loop_0:
                            wait             100
                            acquire_weighed  0, R2, R1, R0, 100
                            add              R2, 1, R2
                            add              R3, 4, R3
                            loop             R4, @loop_0
                            set_cond         0, 0, 0, 4
                            set_cond         1, 16384, 1, 4 # trigger condition not met
                            wait             580
                            set_cond         0, 0, 1, 4
                            latch_rst        4
                            wait             2140
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_if_trigger_chunked_play_timing(self):
        """A Square/FlatTop waveform long enough to trigger the chunking optimization (duration >= 100)
        emits an IterativeLoop that plays twice at runtime (iterations=2) -- each play individually gated
        by SetCond. cond_block.dynamic_real_time_instruction_count (from qpysequence) counts both of them,
        so the miss-branch padding stays exact regardless of how many physical instructions a single
        qp.play() compiles to.
        """
        qp = QProgram()
        with qp.if_trigger(expected_wait_time_ns=5000):
            with qp.average(shots=1):
                qp.play(bus="readout", waveform=Square(amplitude=1.0, duration=250))

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp, qblox_buses=["readout"])

        readout_str = """
            setup:
                            set_latch_en     1, 4
                            wait_sync        4
                            set_mrk          0
                            upd_param        4
                            wait_trigger     15, 4

            main:
                            wait             252
                            set_cond         1, 16384, 0, 4 # trigger condition met
                            move             1, R0
            avg_0:
                            move             2, R1
            square_0:
                            play             0, 1, 125
                            loop             R1, @square_0
                            loop             R0, @avg_0
                            set_cond         0, 0, 0, 4
                            set_cond         1, 16384, 1, 4 # trigger condition not met
                            wait             246
                            set_cond         0, 0, 1, 4
                            latch_rst        4
                            wait             4490
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_if_trigger_no_wait_time_and_no_qdac_raises_error(self):
        qp = QProgram()
        with qp.if_trigger():
            with qp.average(shots=10):
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))

        compiler = QbloxCompiler()
        with pytest.raises(
            ValueError,
            match=re.escape(
                "qp.if_trigger() on bus 'readout' has no expected_wait_time_ns and no QDAC "
                "set_trigger(position='step') + play(dwell=...) in this QProgram to derive it from."
            ),
        ):
            compiler.compile(qprogram=qp, qblox_buses=["readout"])

    def test_if_trigger_qdac_settrigger_without_preceding_dwell_raises_error(self):
        qp = QProgram()
        qp.set_trigger(bus="qdac_flux", duration=100, position="step")
        with qp.if_trigger():
            with qp.average(shots=10):
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))

        compiler = QbloxCompiler()
        with pytest.raises(
            ValueError,
            match=re.escape(
                "qp.set_trigger(bus='qdac_flux', position='step') has no preceding "
                "qp.qdac.play(bus='qdac_flux', dwell=...) in this QProgram to derive its wait time from."
            ),
        ):
            compiler.compile(qprogram=qp, qblox_buses=["readout"])

    def test_if_trigger_second_block_raises_error(self):
        """Only one qp.if_trigger() block is supported per QProgram."""
        qp = QProgram()
        with qp.if_trigger(expected_wait_time_ns=2252):
            with qp.average(shots=10):
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))
        with qp.if_trigger(expected_wait_time_ns=2252):
            with qp.average(shots=10):
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))

        compiler = QbloxCompiler()
        with pytest.raises(NotImplementedError, match="Only one qp.if_trigger\\(\\) block is supported per QProgram."):
            compiler.compile(qprogram=qp, qblox_buses=["readout"])

    def test_if_trigger_without_real_time_instructions_raises_error(self):
        qp = QProgram()
        with qp.if_trigger(expected_wait_time_ns=2252):
            qp.set_frequency(bus="readout", frequency=1e6)

        compiler = QbloxCompiler()
        with pytest.raises(ValueError, match="Conditional block must contain at least one real-time instruction."):
            compiler.compile(qprogram=qp, qblox_buses=["readout"])

    def test_if_trigger_multiple_buses_raises_error(self):
        qp = QProgram()
        with qp.if_trigger(expected_wait_time_ns=2252):
            with qp.average(shots=10):
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))
                qp.qblox.acquire(bus="readout2", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))

        compiler = QbloxCompiler()
        with pytest.raises(
            NotImplementedError, match="Conditional instructions based on a trigger can only be associated with one bus for now."
        ):
            compiler.compile(qprogram=qp, qblox_buses=["readout", "readout2"])

    def test_if_trigger_dynamic_wait_duration_raises_error(self):
        qp = QProgram()
        duration = qp.variable(label="duration", domain=Domain.Time)
        with qp.for_loop(variable=duration, start=4, stop=20, step=4):
            with qp.if_trigger(expected_wait_time_ns=2252):
                qp.wait(bus="readout", duration=duration)
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))

        compiler = QbloxCompiler()
        with pytest.raises(
            NotImplementedError,
            match=re.escape(
                "qp.wait(bus='readout', duration=<variable>) cannot be used inside qp.if_trigger(): its duration "
                "must be a compile-time constant for the trigger-cadence padding to account for it, wherever that "
                "variable comes from."
            ),
        ):
            compiler.compile(qprogram=qp, qblox_buses=["readout"])

    def test_if_trigger_nested_parallel_block_raises_error(self):
        """Only qp.average(...)/qp.for_loop(...) can nest inside qp.if_trigger(); a qp.parallel(...) cannot."""
        qp = QProgram()
        with qp.if_trigger(expected_wait_time_ns=2252):
            with qp.parallel(loops=[]):
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))

        compiler = QbloxCompiler()
        with pytest.raises(
            NotImplementedError,
            match=re.escape(
                "Parallel block cannot be nested inside qp.if_trigger() (only qp.average(...)/qp.for_loop(...) can be)."
            ),
        ):
            compiler.compile(qprogram=qp, qblox_buses=["readout"])

    def test_if_trigger_nested_plain_block_raises_error(self):
        qp = QProgram()
        with qp.if_trigger(expected_wait_time_ns=2252):
            with qp.block():
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))

        compiler = QbloxCompiler()
        with pytest.raises(
            NotImplementedError,
            match=re.escape(
                "Block block cannot be nested inside qp.if_trigger() (only qp.average(...)/qp.for_loop(...) can be)."
            ),
        ):
            compiler.compile(qprogram=qp, qblox_buses=["readout"])

    def test_if_trigger_nested_inside_if_trigger_raises_error(self):
        """A qp.if_trigger() block cannot nest directly inside another one either."""
        qp = QProgram()
        with qp.if_trigger(expected_wait_time_ns=2252):
            with qp.if_trigger(expected_wait_time_ns=2252):
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))

        compiler = QbloxCompiler()
        with pytest.raises(
            NotImplementedError,
            match=re.escape(
                "Conditional block cannot be nested inside qp.if_trigger() (only qp.average(...)/qp.for_loop(...) can be)."
            ),
        ):
            compiler.compile(qprogram=qp, qblox_buses=["readout"])

    def test_if_trigger_instruction_outside_block_on_same_bus_raises_error(self):
        qp = QProgram()
        with qp.if_trigger(expected_wait_time_ns=2252):
            with qp.average(shots=10):
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))
        qp.wait(bus="readout", duration=100)

        compiler = QbloxCompiler()
        with pytest.raises(
            NotImplementedError,
            match=re.escape(
                "Bus 'readout' cannot have instructions outside its qp.if_trigger() block: found Wait "
                "outside the conditional, which would break the synchronisation."
            ),
        ):
            compiler.compile(qprogram=qp, qblox_buses=["readout"])

    def test_if_trigger_non_realtime_instruction_outside_block_on_same_bus_is_allowed(self):
        """qp.set_frequency() (and set_phase/set_gain/set_offset/set_markers) carry no real-time duration,
        so they can appear on the gated bus outside its qp.if_trigger() block."""
        qp = QProgram()
        with qp.if_trigger(expected_wait_time_ns=2252):
            with qp.average(shots=10):
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))
        qp.set_frequency(bus="readout", frequency=1e6)

        compiler = QbloxCompiler()
        compiler.compile(qprogram=qp, qblox_buses=["readout"])

    def test_if_trigger_expected_wait_time_too_small_raises_error(self):
        qp = QProgram()
        with qp.if_trigger(expected_wait_time_ns=10):
            with qp.average(shots=10):
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))

        compiler = QbloxCompiler()
        with pytest.raises(
            ValueError,
            match=re.escape(
                "The expected trigger wait time 10 must be at least 4 ns greater than the elapsed duration 1260, "
                "otherwise syncing cannot be maintained."
            ),
        ):
            compiler.compile(qprogram=qp, qblox_buses=["readout"])

    def test_if_trigger_qdac_settrigger_wrong_position_raises_error(self):
        qp = QProgram()
        qp.qdac.play(bus="qdac_flux", waveform=Square(1, 100), dwell=3)
        qp.set_trigger(bus="qdac_flux", duration=100, position="start")
        with qp.if_trigger():
            with qp.average(shots=10):
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))

        compiler = QbloxCompiler()
        with pytest.raises(
            NotImplementedError,
            match=re.escape(
                "qp.if_trigger() requires qp.set_trigger(bus='qdac_flux', position='step'); got position='start'."
            ),
        ):
            compiler.compile(qprogram=qp, qblox_buses=["readout"])

    def test_if_trigger_no_qblox_bus_raises_error(self):
        qp = QProgram()
        with qp.if_trigger(expected_wait_time_ns=2252):
            qp.qdac.play(bus="qdac_flux", waveform=Square(1, 100), dwell=3)

        compiler = QbloxCompiler()
        with pytest.raises(
            ValueError,
            match=re.escape("qp.if_trigger()'s body must contain at least one instruction on a qblox bus to gate."),
        ):
            compiler.compile(qprogram=qp, qblox_buses=["readout"])

    def test_if_trigger_padding_too_small_raises_error(self):
        qp = QProgram()
        with qp.if_trigger(trigger_padding_ns=100, expected_wait_time_ns=2252):
            with qp.average(shots=10):
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))

        compiler = QbloxCompiler()
        with pytest.raises(
            ValueError,
            match=re.escape(
                "qp.if_trigger()'s trigger_padding_ns (100) cannot be lower than 252 ns, the trigger "
                "network's propagation delay."
            ),
        ):
            compiler.compile(qprogram=qp, qblox_buses=["readout"])

    def test_sync_folds_short_gap_into_previous_play(self):
        """A 2 ns gap at a sync is added to the previous play instead of becoming a wait shorter than 4 ns."""
        qp = QProgram()
        with qp.average(10):
            qp.play(bus="a", waveform=Square(1.0, 52))
            qp.play(bus="b", waveform=Square(1.0, 54))
            qp.sync()
            qp.play(bus="a", waveform=Square(1.0, 40))
        sequences, _ = QbloxCompiler().compile(qprogram=qp)
        expected_a = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4
            main:
                move             10, R0
            avg_0:
                play             0, 1, 54
                play             2, 3, 40
                loop             R0, @avg_0
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["a"]._program, expected_a)

    def test_sync_folds_short_gap_into_previous_wait(self):
        qp = QProgram()
        with qp.average(10):
            qp.wait(bus="a", duration=50)
            qp.play(bus="b", waveform=Square(1.0, 52))
            qp.sync()
        sequences, _ = QbloxCompiler().compile(qprogram=qp)
        waits = re.findall(r"^\s*wait\s+(\d+)", repr(sequences["a"]._program), flags=re.MULTILINE)
        assert waits == ["52"]

    def test_sync_folds_short_gap_into_previous_acquire(self):
        qp = QProgram()
        with qp.average(10):
            qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))
            qp.play(bus="drive", waveform=Square(1.0, 102))
            qp.sync()
        sequences, _ = QbloxCompiler().compile(qprogram=qp)
        program = repr(sequences["readout"]._program)
        assert re.search(r"^\s*acquire_weighed\s+.*, 102\s*$", program, flags=re.MULTILINE)
        assert not re.search(r"^\s*wait\s", program, flags=re.MULTILINE)

    def test_sync_folds_short_gap_past_parameter_updates(self):
        """Parameter updates take no time, so the gap goes into the play before them."""
        qp = QProgram()
        with qp.average(10):
            qp.play(bus="a", waveform=Square(1.0, 52))
            qp.set_phase(bus="a", phase=0.5)
            qp.play(bus="b", waveform=Square(1.0, 54))
            qp.sync()
            qp.play(bus="a", waveform=Square(1.0, 40))
        sequences, _ = QbloxCompiler().compile(qprogram=qp)
        body = re.findall(r"^\s*(play|set_ph|wait)\s+(.*?)\s*$", repr(sequences["a"]._program), flags=re.MULTILINE)
        assert body == [("play", "0, 1, 54"), ("set_ph", "79577471"), ("play", "2, 3, 40")]

    def test_sync_folds_short_gap_past_bin_increment_in_for_loop(self):
        """In a sweep, the bin increment after an acquire takes no time, so the gap goes into the acquire."""
        qp = QProgram()
        frequency = qp.variable(label="frequency", domain=Domain.Frequency)
        with qp.average(10):
            with qp.for_loop(variable=frequency, start=1e6, stop=3e6, step=1e6):
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))
                qp.play(bus="drive", waveform=Square(1.0, 98))
                qp.wait(bus="drive", duration=4)
                qp.sync()
        sequences, _ = QbloxCompiler().compile(qprogram=qp)
        program = repr(sequences["readout"]._program)
        assert re.search(r"^\s*acquire_weighed\s+0, R3, R1, R0, 102\s*$", program, flags=re.MULTILINE)
        assert re.search(r"^\s*add\s+R3, 1, R3\s*$", program, flags=re.MULTILINE)
        assert not re.search(r"^\s*wait\s", program, flags=re.MULTILINE)

    @staticmethod
    def _short_gap_in_empty_block() -> QProgram:
        qp = QProgram()
        qp.qblox.disable_autosync = True
        with qp.average(10):
            qp.play(bus="a", waveform=Square(1.0, 52))
            qp.play(bus="b", waveform=Square(1.0, 54))
            with qp.average(2):
                qp.sync()
        return qp

    @staticmethod
    def _short_gap_after_nested_loop() -> QProgram:
        qp = QProgram()
        qp.qblox.disable_autosync = True
        with qp.average(10):
            qp.play(bus="b", waveform=Square(1.0, 54))
            with qp.average(1):
                qp.play(bus="a", waveform=Square(1.0, 52))
            qp.sync()
        return qp

    @staticmethod
    def _short_gap_after_longest_wait() -> QProgram:
        qp = QProgram()
        with qp.average(10):
            qp.wait(bus="a", duration=65534)
            qp.wait(bus="b", duration=65536)
            qp.sync()
        return qp

    @staticmethod
    def _short_gap_after_long_square() -> QProgram:
        """A Square of 100 ns or more compiles to a loop, which ends the bus's block when its duration splits evenly."""
        qp = QProgram()
        with qp.average(10):
            qp.play(bus="a", waveform=Square(1.0, 1000))
            qp.play(bus="b", waveform=Square(1.0, 1002))
            qp.sync()
        return qp

    @pytest.mark.parametrize(
        "build_qprogram",
        [
            pytest.param(_short_gap_in_empty_block, id="empty_block"),
            pytest.param(_short_gap_after_nested_loop, id="after_nested_loop"),
            pytest.param(_short_gap_after_longest_wait, id="wait_at_maximum"),
            pytest.param(_short_gap_after_long_square, id="after_square_loop"),
        ],
    )
    def test_sync_short_gap_with_nothing_to_fold_into_raises_error(self, build_qprogram):
        """With nothing before the sync that can be extended, the error names the sync's buses and the gap."""
        qp = build_qprogram()
        compiler = QbloxCompiler()
        with pytest.raises(ValueError, match=re.escape("Cannot sync buses ['a', 'b']: bus 'a' is 2 ns behind")):
            compiler.compile(qprogram=qp)

    @pytest.mark.parametrize(
        "build_qprogram",
        [
            pytest.param(_short_gap_in_empty_block, id="empty_block"),
            pytest.param(_short_gap_after_nested_loop, id="after_nested_loop"),
            pytest.param(_short_gap_after_longest_wait, id="wait_at_maximum"),
            pytest.param(_short_gap_after_long_square, id="after_square_loop"),
        ],
    )
    def test_sync_short_gap_with_nothing_to_fold_into_pads_when_enabled(self, build_qprogram):
        """With pad_short_sync_gaps, the lagging bus waits the gap plus 4 ns instead of raising."""
        qp = build_qprogram()
        qp.qblox.pad_short_sync_gaps = True
        sequences, _ = QbloxCompiler().compile(qprogram=qp)
        waits = re.findall(r"^\s*wait\s+(\d+)", repr(sequences["a"]._program), flags=re.MULTILINE)
        assert waits[-1] == "6"

    def test_sync_pads_every_bus_when_one_short_gap_cannot_be_folded(self):
        """Padding is chosen before anything is folded: a bus that could fold its gap is padded like the others."""
        qp = QProgram()
        qp.qblox.disable_autosync = True
        qp.qblox.pad_short_sync_gaps = True
        with qp.average(10):
            qp.play(bus="b", waveform=Square(1.0, 54))
            qp.play(bus="a", waveform=Square(1.0, 52))
            with qp.average(1):
                qp.play(bus="c", waveform=Square(1.0, 52))
            qp.sync()
        sequences, _ = QbloxCompiler().compile(qprogram=qp)
        timing = {
            bus: re.findall(r"^\s*(play|wait)\s+(.*?)\s*$", repr(sequences[bus]._program), flags=re.MULTILINE)
            for bus in ("a", "b", "c")
        }
        assert timing == {
            "a": [("play", "0, 1, 52"), ("wait", "6")],
            "b": [("play", "0, 1, 54"), ("wait", "4")],
            "c": [("play", "0, 1, 52"), ("wait", "6")],
        }

    def test_sync_padding_after_wait_on_time_variable_raises_error(self):
        """Padding a partial sync after a wait on a time variable would shift the buses left out of it (QHC-1741)."""
        qp = QProgram()
        qp.qblox.disable_autosync = True
        qp.qblox.pad_short_sync_gaps = True
        time = qp.variable(label="time", domain=Domain.Time)
        with qp.for_loop(variable=time, start=100, stop=200, step=100):
            qp.play(bus="drive", waveform=Square(1.0, 40))
            qp.wait(bus="drive", duration=time)
            qp.sync()
            qp.play(bus="flux", waveform=Square(1.0, 90))
            qp.play(bus="drive", waveform=Square(1.0, 40))
            with qp.average(1):
                qp.play(bus="readout", waveform=Square(1.0, 38))
            qp.sync(["drive", "readout"])
            qp.sync()
            qp.play(bus="readout", waveform=Square(1.0, 20))
            qp.play(bus="flux", waveform=Square(1.0, 20))
        compiler = QbloxCompiler()
        with pytest.raises(
            NotImplementedError, match="pad_short_sync_gaps is not supported after a wait on a time variable"
        ):
            compiler.compile(qprogram=qp)

    @pytest.mark.parametrize("delay", [1, 2, 3, -1, -3])
    def test_delay_shorter_than_minimum_wait_raises_error(self, delay: int):
        """A 1-3 ns delay would be clamped to a 4 ns wait while the syncs still align on the requested delay."""
        qp = QProgram()
        with qp.average(10):
            qp.play(bus="a", waveform=Square(1.0, 52))
            qp.play(bus="b", waveform=Square(1.0, 52))
        compiler = QbloxCompiler()
        with pytest.raises(ValueError, match=re.escape(f"Delay of bus 'a' is {delay} ns")):
            compiler.compile(qprogram=qp, delays={"a": delay})

    def test_if_trigger_sync_outside_block_on_same_bus_raises_error(self):
        qp = QProgram()
        with qp.if_trigger(expected_wait_time_ns=2252):
            with qp.average(shots=10):
                qp.qblox.acquire(bus="readout", weights=IQPair(I=Square(1, 100), Q=Square(0, 100)))
        qp.sync(["readout"])

        compiler = QbloxCompiler()
        with pytest.raises(
            NotImplementedError,
            match=re.escape(
                "Bus 'readout' cannot have instructions outside its qp.if_trigger() block: found Sync "
                "outside the conditional, which would break the synchronisation."
            ),
        ):
            compiler.compile(qprogram=qp, qblox_buses=["readout"])

    def test_block_handlers(self, measurement_blocked_operation: QProgram, calibration: Calibration):
        drag_wf = IQDrag(amplitude=1.0, duration=100, num_sigmas=5, drag_coefficient=1.5)
        readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
        weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
        qp_no_block = QProgram()
        qp_no_block.play(bus="drive", waveform=drag_wf)
        qp_no_block.measure(bus="readout", waveform=readout_pair, weights=weights_pair)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=measurement_blocked_operation)

        sequences_no_block, _ = compiler.compile(qprogram=qp_no_block)
        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        drive_str = """
                setup:
                                wait_sync        4
                                set_mrk          0
                                upd_param        4

                main:
                                play             0, 1, 100
                                set_mrk          0
                                upd_param        4
                                stop
            """
        assert is_q1asm_equal(sequences["drive"]._program, drive_str)
        assert is_q1asm_equal(sequences["drive"]._program, sequences_no_block["drive"]._program)

    def test_play_named_operation_raises_error_if_operations_not_in_calibration(self, play_named_operation: QProgram):
        calibration = Calibration()
        compiler = QbloxCompiler()
        with pytest.raises(RuntimeError):
            _ = compiler.compile(play_named_operation, bus_mapping={"drive": "drive_q0"}, calibration=calibration)

    def test_no_loops_all_operations(self, no_loops_all_operations: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=no_loops_all_operations)

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 2
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            set_freq         1200
                            set_ph           250000000
                            reset_ph
                            set_awg_gain     16383, 16383
                            set_awg_offs     16383, 16383
                            play             0, 1, 40
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"]._program, drive_str)

        assert len(sequences["readout"]._waveforms._waveforms) == 4
        assert len(sequences["readout"]._acquisitions._acquisitions) == 1
        assert sequences["readout"]._acquisitions._acquisitions[0].num_bins == 1
        assert len(sequences["readout"]._weights._weights) == 2
        assert len(sequences["readout"]._program.compiler_flags) == 0

        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            wait             140
                            move             10, R0
            square_0:
                            play             0, 1, 100
                            loop             R0, @square_0
                            set_mrk          7
                            play             2, 3, 4
                            acquire_weighed  0, 0, 0, 1, 2000
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_set_offset_without_path_1_throws_exception(self, caplog, offset_no_path1: QProgram):
        compiler = QbloxCompiler()
        with caplog.at_level(logging.WARNING):
            _ = compiler.compile(qprogram=offset_no_path1)
        assert (
            "Qblox requires an offset for the two paths, the offset of the second path has been set to the same as the first path."
            in caplog.text
        )

    def test_set_offset_with_loop(
        self, offset_loop: QProgram
    ):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=offset_loop)

        assert len(sequences) == 1
        assert "drive" in sequences

        drive_str = """
            setup:
                            wait_sync        4              
                            set_mrk          0              
                            upd_param        4              
                            move             6553, R0       
                            move             6553, R1  
            main:
                            move             0, R2          
                            move             3, R3          
            loop_0:
                            set_awg_offs     R2, R1         
                            add              R2, 3276, R2  
                            loop             R3, @loop_0                      
                            move             0, R4          
                            move             3, R5                           
            loop_1:
                            set_awg_offs     R0, R4         
                            add              R4, 3276, R4   
                            loop             R5, @loop_1    
                            set_mrk          0              
                            upd_param        4              
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_set_offset_with_negative_static_value(self, offset_loop_negative: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=offset_loop_negative)

        assert len(sequences["drive"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

                            move             16383, R0      
                            nop                             
                            not              R0, R0         
                            nop                             
                            add              R0, 1, R0      
                            move             16383, R1      
                            nop                             
                            not              R1, R1         
                            nop                             
                            add              R1, 1, R1  
            main:
                            move             0, R2
                            move             3, R3
            loop_0:
                            set_awg_offs     R2, R1
                            add              R2, 3276, R2
                            loop             R3, @loop_0
                            move             0, R4
                            move             3, R5
            loop_1:
                            set_awg_offs     R0, R4
                            add              R4, 3276, R4
                            loop             R5, @loop_1
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_set_offset_with_two_independent_variables(self, offset_loop_two_variables: QProgram):
        """offset_path0 and offset_path1 both being (different) Variables must use each variable's
        own register directly, rather than the offset_path1=None shortcut where both paths collapse
        onto the same register."""
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=offset_loop_two_variables)

        drive_str = """
            setup:
                    wait_sync        4
                    set_mrk          0
                    upd_param        4
            main:
                    move             0, R0
                    move             3, R1
            loop_0:
                    move             0, R2
                    move             4, R3
            loop_1:
                    set_awg_offs     R0, R2
                    add              R2, 3276, R2
                    loop             R3, @loop_1
                    add              R0, 3276, R0
                    loop             R1, @loop_0
                    set_mrk          0
                    upd_param        4
                    stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_dynamic_wait(self, dynamic_wait: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=dynamic_wait)

        assert len(sequences) == 1
        assert "drive" in sequences

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             100, R0
                            move             11, R1
            loop_0:
                            play             0, 1, 40
                            wait             R0
                            add              R0, 10, R0
                            loop             R1, @loop_0
                            set_mrk          0
                            upd_param        4
                            stop
        """

        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_dynamic_wait_multiple_buses_with_disable_autosync(
        self, dynamic_wait_multiple_buses_with_disable_autosync: QProgram
    ):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=dynamic_wait_multiple_buses_with_disable_autosync)

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             100, R0
                            move             11, R1
            loop_0:
                            play             0, 1, 40
                            add              R0, 10, R0
                            loop             R1, @loop_0
                            set_mrk          0
                            upd_param        4
                            stop
        """

        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             100, R0
                            move             11, R1
            loop_0:
                            wait             R0
                            play             0, 1, 40
                            add              R0, 10, R0
                            loop             R1, @loop_0
                            set_mrk          0
                            upd_param        4
                            stop
        """

        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_average_with_long_wait(self, average_loop_long_wait: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=average_loop_long_wait)

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 2
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        assert len(sequences["readout"]._waveforms._waveforms) == 2
        assert len(sequences["readout"]._acquisitions._acquisitions) == 1
        assert sequences["readout"]._acquisitions._acquisitions[0].num_bins == 1
        assert len(sequences["readout"]._weights._weights) == 1
        assert len(sequences["readout"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4
            main:
                            move             1000, R0
            avg_0:
                            play             0, 1, 40
                            wait             65535
                            wait             36465
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """

        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1000, R0
            avg_0:
                            wait             65535
                            wait             34505
                            move             10, R1
            square_0:
                            play             0, 1, 100
                            loop             R1, @square_0
                            acquire_weighed  0, 0, 0, 0, 1000
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_infinite_loop(self, infinite_loop: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=infinite_loop)

        assert len(sequences) == 1
        assert "drive" in sequences

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
            infinite_loop_0:
                            play             0, 1, 40
                            jmp              @infinite_loop_0
                            set_mrk          0
                            upd_param        4
                            stop
        """

        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_average_loop(self, average_loop: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=average_loop)

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 2
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1000, R0
            avg_0:
                            play             0, 1, 40
                            wait             2100
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

        assert len(sequences["readout"]._waveforms._waveforms) == 2
        assert len(sequences["readout"]._acquisitions._acquisitions) == 1
        assert sequences["readout"]._acquisitions._acquisitions[0].num_bins == 1
        assert len(sequences["readout"]._weights._weights) == 1
        assert len(sequences["readout"]._program.compiler_flags) == 0

        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1000, R0
            avg_0:
                            wait             140
                            move             10, R1
            square_0:
                            play             0, 1, 100
                            loop             R1, @square_0
                            acquire_weighed  0, 0, 0, 0, 1000
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_average_with_for_loop_variable_does_nothing(self, average_with_for_loop_nshots: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=average_with_for_loop_nshots)

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 2
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        assert len(sequences["readout"]._waveforms._waveforms) == 2
        assert len(sequences["readout"]._acquisitions._acquisitions) == 1
        assert sequences["readout"]._acquisitions._acquisitions[0].num_bins == 3
        assert len(sequences["readout"]._weights._weights) == 2
        assert len(sequences["readout"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1000, R0
            avg_0:
                            move             0, R1
                            move             3, R2
            loop_0:
                            play             0, 1, 40
                            wait             2960
                            add              R1, 1, R1
                            loop             R2, @loop_0
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        readout_str = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4

            main:
                            move             1, R0
                            move             0, R1
                            move             1000, R2
            avg_0:
                            move             0, R3
                            move             0, R4
                            move             3, R5
            loop_0:
                            move             10, R6
            square_0:
                            play             0, 1, 100
                            loop             R6, @square_0
                            acquire_weighed  0, R3, R1, R0, 2000
                            add              R3, 1, R3
                            add              R4, 1, R4
                            loop             R5, @loop_0
                            loop             R2, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_average_with_for_loop(self, average_with_for_loop: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=average_with_for_loop)

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 2
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        assert len(sequences["readout"]._waveforms._waveforms) == 2
        assert len(sequences["readout"]._acquisitions._acquisitions) == 1
        assert sequences["readout"]._acquisitions._acquisitions[0].num_bins == 11
        assert len(sequences["readout"]._weights._weights) == 2
        assert len(sequences["readout"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1000, R0
            avg_0:
                            move             0, R1
                            move             11, R2
            loop_0:
                            play             0, 1, 40
                            wait             2960
                            add              R1, 3276, R1
                            loop             R2, @loop_0
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1, R0
                            move             0, R1
                            move             1000, R2
            avg_0:
                            move             0, R3
                            move             0, R4
                            move             11, R5
            loop_0:
                            set_awg_gain     R4, R4
                            move             10, R6
            square_0:
                            play             0, 1, 100
                            loop             R6, @square_0
                            acquire_weighed  0, R3, R1, R0, 2000
                            add              R3, 1, R3
                            add              R4, 3276, R4
                            loop             R5, @loop_0
                            loop             R2, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_measure_calls_play_acquire(self, measure_program):
        compiler = QbloxCompiler()

        # Test measure with default time of flight
        with (
            patch.object(QbloxCompiler, "_handle_play") as handle_play,
            patch.object(QbloxCompiler, "_handle_acquire") as handle_acquire,
        ):
            compiler.compile(measure_program)

            measure = measure_program.body.elements[0]
            assert handle_play.call_count == 1
            assert handle_acquire.call_count == 1
            assert handle_play.call_args[0][0].bus == measure.bus
            assert handle_play.call_args[0][0].waveform == measure.waveform
            assert handle_play.call_args[0][0].wait_time == QbloxCompiler.minimum_wait_duration
            assert handle_acquire.call_args[0][0].bus == measure.bus
            assert handle_acquire.call_args[0][0].weights == measure.weights

        # Test measure with provided time of flight
        with (
            patch.object(QbloxCompiler, "_handle_play") as handle_play,
            patch.object(QbloxCompiler, "_handle_acquire") as handle_acquire,
        ):
            compiler.compile(measure_program, times_of_flight={"readout": 123})

            measure = measure_program.body.elements[0]
            assert handle_play.call_count == 1
            assert handle_acquire.call_count == 1
            assert handle_play.call_args[0][0].bus == measure.bus
            assert handle_play.call_args[0][0].waveform == measure.waveform
            assert handle_play.call_args[0][0].wait_time == 123
            assert handle_acquire.call_args[0][0].bus == measure.bus
            assert handle_acquire.call_args[0][0].weights == measure.weights

    def test_acquire_loop_with_for_loop_with_weights_of_same_waveform(
        self, acquire_loop_with_for_loop_with_weights_of_same_waveform: QProgram
    ):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=acquire_loop_with_for_loop_with_weights_of_same_waveform)

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 2
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        assert len(sequences["readout"]._waveforms._waveforms) == 2
        assert len(sequences["readout"]._acquisitions._acquisitions) == 1
        assert sequences["readout"]._acquisitions._acquisitions[0].num_bins == 11
        assert len(sequences["readout"]._weights._weights) == 1
        assert len(sequences["readout"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1000, R0
            avg_0:
                            move             0, R1
                            move             11, R2
            loop_0:
                            play             0, 1, 40
                            wait             1960
                            add              R1, 3276, R1
                            loop             R2, @loop_0
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             0, R0
                            move             1000, R1
            avg_0:
                            move             0, R2
                            move             0, R3
                            move             11, R4
            loop_0:
                            set_awg_gain     R3, R3
                            move             10, R5
            square_0:
                            play             0, 1, 100
                            loop             R5, @square_0
                            acquire_weighed  0, R2, R0, R0, 1000
                            add              R2, 1, R2
                            add              R3, 3276, R3
                            loop             R4, @loop_0
                            loop             R1, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_average_with_multiple_for_loops_and_acquires(self, average_with_multiple_for_loops_and_acquires: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=average_with_multiple_for_loops_and_acquires)

        assert len(sequences) == 1
        assert "readout" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["readout"]._waveforms._waveforms) == 2
        assert len(sequences["readout"]._acquisitions._acquisitions) == 3
        assert sequences["readout"]._acquisitions._acquisitions[0].num_bins == 51
        assert sequences["readout"]._acquisitions._acquisitions[1].num_bins == 1
        assert sequences["readout"]._acquisitions._acquisitions[2].num_bins == 11
        assert len(sequences["readout"]._weights._weights) == 6
        assert len(sequences["readout"]._program.compiler_flags) == 0

        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             5, R0          
                            move             4, R1          
                            move             1, R2          
                            move             0, R3          
                            move             0, R4                   
                            move             1000, R5  
            avg_0:
                            move             0, R6
                            move             0, R7
                            move             51, R8
            loop_0:
                            set_freq         R7
                            move             10, R9
            square_0:
                            play             0, 1, 100
                            loop             R9, @square_0
                            acquire_weighed  0, R6, R3, R2, 2000
                            add              R6, 1, R6
                            add              R7, 40, R7
                            loop             R8, @loop_0
                            acquire_weighed  1, 0, 2, 3, 1000
                            move             0, R10
                            move             11, R11
            loop_1:
                            set_awg_gain     R10, R10
                            move             10, R12
            square_1:
                            play             0, 1, 100
                            loop             R12, @square_1
                            acquire_weighed  2, R4, R1, R0, 500
                            add              R4, 1, R4
                            add              R10, 3276, R10
                            loop             R11, @loop_1
                            loop             R5, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_average_with_nested_for_loops(self, average_with_nested_for_loops: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=average_with_nested_for_loops)

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 2
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        assert len(sequences["readout"]._waveforms._waveforms) == 2
        assert len(sequences["readout"]._acquisitions._acquisitions) == 1
        assert sequences["readout"]._acquisitions._acquisitions[0].num_bins == 561
        assert len(sequences["readout"]._weights._weights) == 2
        assert len(sequences["readout"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1000, R0
            avg_0:
                            move             0, R1
                            move             11, R2
            loop_0:
                            set_awg_gain     R1, R1
                            move             0, R3
                            move             51, R4
            loop_1:
                            play             0, 1, 40
                            wait             3000
                            add              R3, 40, R3
                            loop             R4, @loop_1
                            add              R1, 3276, R1
                            loop             R2, @loop_0
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1, R0
                            move             0, R1
                            move             1000, R2
            avg_0:

                            move             0, R3
                            move             0, R4
                            move             11, R5
            loop_0:
                            move             0, R6
                            move             51, R7
            loop_1:
                            wait             40
                            set_freq         R6
                            move             10, R8
            square_0:
                            play             0, 1, 100
                            loop             R8, @square_0
                            acquire_weighed  0, R3, R1, R0, 2000
                            add              R3, 1, R3
                            add              R6, 40, R6
                            loop             R7, @loop_1
                            add              R4, 3276, R4
                            loop             R5, @loop_0
                            loop             R2, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_average_with_parallel_for_loops(self, average_with_parallel_for_loops: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=average_with_parallel_for_loops)

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 2
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        assert len(sequences["readout"]._waveforms._waveforms) == 2
        assert len(sequences["readout"]._acquisitions._acquisitions) == 1
        assert sequences["readout"]._acquisitions._acquisitions[0].num_bins == 11
        assert len(sequences["readout"]._weights._weights) == 2
        assert len(sequences["readout"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1000, R0
            avg_0:
                            move             400, R1
                            move             0, R2
                            move             11, R3
            loop_0:
                            set_awg_gain     R2, R2
                            play             0, 1, 40
                            wait             3000
                            add              R1, 40, R1
                            add              R2, 3276, R2
                            loop             R3, @loop_0
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1, R0
                            move             0, R1
                            move             1000, R2
            avg_0:
                            move             0, R3
                            move             400, R4
                            move             0, R5
                            move             11, R6
            loop_0:
                            set_freq         R4
                            upd_param        40
                            move             10, R7
            square_0:
                            play             0, 1, 100
                            loop             R7, @square_0
                            acquire_weighed  0, R3, R1, R0, 2000
                            add              R3, 1, R3
                            add              R4, 40, R4
                            add              R5, 3276, R5
                            loop             R6, @loop_0
                            loop             R2, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_multiple_play_operations_with_same_waveform(self, multiple_play_operations_with_same_waveform: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=multiple_play_operations_with_same_waveform)

        assert len(sequences) == 1
        assert "drive" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 2
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            play             0, 1, 40
                            play             0, 1, 40
                            play             0, 1, 40
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_multiple_play_operations_with_no_Q_waveform(self, multiple_play_operations_with_no_Q_waveform: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=multiple_play_operations_with_no_Q_waveform)

        assert len(sequences) == 1
        assert "drive" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 2
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            play             0, 1, 40
                            play             0, 1, 40
                            play             0, 1, 40
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_no_Q_waveform_single_channel(self, multiple_play_operations_with_no_Q_waveform: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(
            qprogram=multiple_play_operations_with_no_Q_waveform, single_channel={"drive": True}
        )

        assert len(sequences) == 1
        assert "drive" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 1
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            play             0, 0, 40
                            play             0, 0, 40
                            play             0, 0, 40
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_play_square_waveforms_with_optimization(self, play_square_waveforms_with_optimization: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=play_square_waveforms_with_optimization)

        assert len(sequences["drive"]._waveforms._waveforms) == 11
        assert len(sequences["drive"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            play             0, 1, 25
                            play             2, 3, 50
                            move             5, R0
            square_0:
                            play             4, 5, 100
                            loop             R0, @square_0
                            move             5, R1
            square_1:
                            play             4, 6, 100
                            loop             R1, @square_1
                            move             500, R2
            square_2:
                            play             4, 5, 100
                            loop             R2, @square_2
                            move             97902, R3
            square_3:
                            play             4, 5, 100
                            loop             R3, @square_3
                            play             7, 8, 23
                            move             97902, R4
            square_4:
                            play             4, 4, 100
                            loop             R4, @square_4
                            play             7, 7, 23
                            move             9721, R5
            square_5:
                            play             9, 10, 127
                            loop             R5, @square_5
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_play_square_smooth_waveforms_with_optimization(
        self, play_square_smooth_waveforms_with_optimization: QProgram
    ):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=play_square_smooth_waveforms_with_optimization)

        assert len(sequences["drive"]._waveforms._waveforms) == 32
        assert len(sequences["drive"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            play             0, 1, 25
                            play             2, 3, 50
                            play             4, 5, 10
                            move             4, R0
            square_0:
                            play             6, 7, 120
                            loop             R0, @square_0
                            play             8, 5, 10
                            play             9, 10, 25
                            play             11, 3, 50
                            play             12, 13, 4
                            move             1, R1
            square_1:
                            play             14, 15, 96
                            loop             R1, @square_1
                            play             16, 13, 4
                            play             12, 13, 4
                            move             4, R2
            square_2:
                            play             17, 18, 123
                            loop             R2, @square_2
                            play             16, 13, 4
                            play             4, 19, 10
                            move             4, R3
            square_3:
                            play             6, 20, 120
                            loop             R3, @square_3
                            play             8, 21, 10
                            play             4, 5, 10
                            move             490, R4
            square_4:
                            play             22, 23, 102
                            loop             R4, @square_4
                            play             8, 5, 10
                            play             4, 5, 10
                            move             49197, R5
            square_5:
                            play             24, 25, 199
                            loop             R5, @square_5
                            play             8, 5, 10
                            play             4, 4, 10
                            move             49197, R6
            square_6:
                            play             24, 24, 199
                            loop             R6, @square_6
                            play             8, 8, 10
                            play             19, 5, 10
                            move             12345, R7
            square_7:
                            play             26, 27, 100
                            loop             R7, @square_7
                            play             28, 29, 47
                            play             21, 5, 10
                            play             4, 4, 10
                            move             12345, R8
            square_8:
                            play             30, 30, 100
                            loop             R8, @square_8
                            play             31, 31, 47
                            play             8, 8, 10
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_play_square_smooth_raise_error_async_iq(self):
        qp = QProgram()
        qp.play(
            bus="drive",
            waveform=IQPair(
                I=FlatTop(1.0, duration=250, smooth_duration=10, buffer=10),
                Q=FlatTop(0.5, duration=250, smooth_duration=10),
            ),
        )

        compiler = QbloxCompiler()
        with pytest.raises(ValueError, match=re.escape("smooth_duration + buffer of both I and Q must be the same.")):
            compiler.compile(qprogram=qp)

    def test_play_operation_with_variable_in_waveform(self, caplog, play_operation_with_variable_in_waveform: QProgram):
        compiler = QbloxCompiler()
        with caplog.at_level(logging.ERROR):
            _ = compiler.compile(qprogram=play_operation_with_variable_in_waveform)

        assert "Variables in waveforms are not supported in Qblox." in caplog.text

    def test_delay(self, average_with_for_loop_nshots: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=average_with_for_loop_nshots, delays={"drive": 20})

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1000, R0
            avg_0:
                            move             0, R1
                            move             3, R2
            loop_0:
                            wait             20
                            play             0, 1, 40
                            wait             2960
                            add              R1, 1, R1
                            loop             R2, @loop_0
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1, R0
                            move             0, R1
                            move             1000, R2
            avg_0:
                            move             0, R3
                            move             0, R4
                            move             3, R5
            loop_0:
                            move             10, R6
            square_0:
                            play             0, 1, 100
                            loop             R6, @square_0
                            acquire_weighed  0, R3, R1, R0, 2000
                            add              R3, 1, R3
                            wait             20
                            add              R4, 1, R4
                            loop             R5, @loop_0
                            loop             R2, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_negative_delay(self, average_with_for_loop_nshots: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=average_with_for_loop_nshots, delays={"drive": -20})

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1000, R0
            avg_0:
                            move             0, R1
                            move             3, R2
            loop_0:
                            play             0, 1, 40
                            wait             2980
                            add              R1, 1, R1
                            loop             R2, @loop_0
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1, R0
                            move             0, R1
                            move             1000, R2
            avg_0:

                            move             0, R3
                            move             0, R4
                            move             3, R5
            loop_0:
                            wait             20
                            move             10, R6
            square_0:
                            play             0, 1, 100
                            loop             R6, @square_0
                            acquire_weighed  0, R3, R1, R0, 2000
                            add              R3, 1, R3
                            add              R4, 1, R4
                            loop             R5, @loop_0
                            loop             R2, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_update_latched_param_before_wait(self, update_latched_param: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=update_latched_param)

        assert len(sequences) == 1
        assert "drive" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 4
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            set_awg_offs     32767, 0
                            move             1, R0
            square_0:
                            play             0, 1, 100
                            loop             R0, @square_0
                            set_ph           159154943
                            upd_param        4
                            move             1, R1
            square_1:
                            play             0, 1, 100
                            loop             R1, @square_1
                            set_awg_gain     32767, 32767
                            upd_param        100
                            play             2, 3, 5
                            set_freq         4000000
                            upd_param        4
                            wait             65535
                            wait             34461
                            play             2, 3, 5
                            set_awg_gain     32767, 32767
                            upd_param        4
                            play             2, 3, 5
                            set_awg_offs     32767, 0
                            upd_param        6
                            set_mrk          0
                            upd_param        4
                            stop
        """

        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_wait_comprised_between_65535_65538(self, wait_comprised_between_65535_65538: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=wait_comprised_between_65535_65538)

        assert "drive" in sequences

        drive_str = """
            setup:
                            wait_sync        4              
                            set_mrk          0              
                            upd_param        4              

            main:
                            wait             65535          
                            wait             65535          
                            play             0, 1, 20       
                            wait             65535          
                            play             0, 1, 20       
                            wait             65533          
                            wait             4              
                            set_mrk          0              
                            upd_param        4              
                            stop
        """

        assert is_q1asm_equal(sequences["drive"], drive_str)


    def test_acquire_single_bin_different_nested_level(self, single_bin_different_depth_qp: QProgram):
        "Check that having single binned acquisitions at different nested level resets the bin index counter to 0"
        compiler = QbloxCompiler()
        sequences,_ = compiler.compile(single_bin_different_depth_qp)
        readout_str = """ 
        setup:
                wait_sync        4              
                set_mrk          0              
                upd_param        4              

        main:
                move             100, R0        
        avg_0:
                play             0, 1, 4        
                acquire_weighed  0, 0, 0, 1, 10 
                play             0, 1, 4        
                acquire_weighed  0, 1, 0, 1, 10 
                loop             R0, @avg_0     
                play             0, 1, 4        
                acquire_weighed  1, 0, 0, 1, 10 
                play             0, 1, 4        
                acquire_weighed  1, 1, 0, 1, 10 
                set_mrk          0              
                upd_param        4              
                stop
        """
        assert is_q1asm_equal(sequences["readout"], readout_str)

    
    def test_bus_mapping_and_acquire(self, bus_mappping_acquire):
        """Test bus mapping and acquisition together"""
        compiler = QbloxCompiler()
        sequences = compiler.compile(bus_mappping_acquire)
        acquisition_dict = sequences.sequences["readout"]._acquisitions.to_dict()
        readout_str = """setup:
                wait_sync        4              
                set_mrk          0              
                upd_param        4              

        main:
                move             10, R0         
        avg_0:
                play             0, 1, 4        
                acquire_weighed  0, 0, 0, 1, 10 
                play             0, 1, 4        
                acquire_weighed  0, 1, 0, 1, 10 
                wait             100            
                loop             R0, @avg_0     
                play             0, 1, 4        
                acquire_weighed  1, 0, 0, 1, 10 
                set_mrk          0              
                upd_param        4              
                stop"""

        assert is_q1asm_equal(sequences.sequences["readout"], readout_str)
        assert acquisition_dict == {'Acquisition 0': {'num_bins': 2, 'index': 0}, 'Acquisition 1': {'num_bins': 1, 'index': 1}}

    def test_measure_reset(self, measure_reset_program: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=measure_reset_program)

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        drive_str = """
            setup:
                            set_latch_en     1, 4
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            latch_rst        4
                            wait             2000
                            wait             400
                            set_cond         1, 1, 0, 100
                            play             0, 1, 100
                            set_cond         0, 0, 0, 4
                            set_mrk          0
                            upd_param        4
                            stop
        """

        readout_str = """
            setup:
                wait_sync        4              
                set_mrk          0              
                upd_param        4              

            main:
                play             0, 1, 4        
                acquire_weighed  0, 0, 0, 1, 2000
                set_mrk          0              
                upd_param        4              
                stop                            
        """

        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)
        
    @pytest.mark.parametrize(
        "padding_after_measure, drive_str",
        [
            (
                1000,
                """
                setup:
                                set_latch_en     1, 4
                                wait_sync        4
                                set_mrk          0
                                upd_param        4

                main:
                                latch_rst        4
                                wait             2000
                                wait             1000
                                set_cond         1, 1, 0, 100
                                play             0, 1, 100
                                set_cond         0, 0, 0, 4
                                set_mrk          0
                                upd_param        4
                                stop
                """,
            ),
            (
                100_000,
                """
                setup:
                                set_latch_en     1, 4
                                wait_sync        4
                                set_mrk          0
                                upd_param        4

                main:
                                latch_rst        4
                                wait             2000
                                wait             65535
                                wait             34465
                                set_cond         1, 1, 0, 100
                                play             0, 1, 100
                                set_cond         0, 0, 0, 4
                                set_mrk          0
                                upd_param        4
                                stop
                """,
            ),
        ],
    )
    def test_measure_reset_with_padding_after_measure(self, padding_after_measure: int, drive_str: str):
        """The control bus waits padding_after_measure between the acquisition and the conditional reset pulse, split into
        several waits above the Q1ASM maximum."""
        readout_pair = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
        weights_pair = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
        drag_wf = IQDrag(amplitude=1.0, duration=100, num_sigmas=5, drag_coefficient=1.5)
        qp = QProgram()
        qp.qblox.measure_reset(
            bus="readout",
            waveform=readout_pair,
            weights=weights_pair,
            control_bus="drive",
            reset_pulse=drag_wf,
            padding_after_measure=padding_after_measure,
        )

        sequences, _ = QbloxCompiler().compile(qprogram=qp)

        readout_str = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4

            main:
                play             0, 1, 4
                acquire_weighed  0, 0, 0, 1, 2000
                set_mrk          0
                upd_param        4
                stop
        """

        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_measure_herald(self):
        """Each shot measures until the ground state, then every bus waits for the others before the experiment.

        The herald's bins have the attempts as last axis, after the bins of the frequency loop, and its result comes
        before the experiment's measure.
        """
        wf = IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100))
        qp = QProgram()
        frequency = qp.variable(label="frequency", domain=Domain.Frequency)
        with qp.average(10):
            with qp.for_loop(variable=frequency, start=100e6, stop=200e6, step=50e6):
                qp.qblox.measure_herald(bus="readout", waveform=wf, weights=wf, max_attempts=5)
                qp.set_frequency(bus="drive", frequency=frequency)
                qp.play(bus="drive", waveform=IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2))
                qp.sync()
                qp.measure(bus="readout", waveform=wf, weights=wf)
                qp.wait(bus="readout", duration=400)

        output = QbloxCompiler().compile(qprogram=qp, times_of_flight={"readout": 28})

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             10, R0
            avg_0:
                            move             400000000, R1
                            move             3, R2
            loop_0:
                            wait_sync        4
                            set_freq         R1
                            play             0, 1, 40
                            wait             528
                            add              R1, 200000000, R1
                            loop             R2, @loop_0
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

                            move             1, R0
                            move             0, R1
            main:
                            move             10, R2
            avg_0:
                            move             0, R3
                            move             0, R4
                            move             400000000, R5
                            move             3, R6
            loop_0:
                            fb_acq_tb_id     1, 4
                            move             R4, R7
                            move             5, R8
            herald:
                            play             0, 1, 28
                            acquire_weighed  1, R7, R1, R0, 100
                            add              R7, 1, R7
                            wait             200
                            fb_pop_data      1, R9
                            nop
                            cmp              R9, 2
                            jz               @herald_done
                            loop             R8, @herald
            herald_done:
                            fb_acq_tb_id     0, 4
                            wait_sync        4
                            add              R4, 5, R4
                            wait             40
                            play             0, 1, 28
                            acquire_weighed  0, R3, R1, R0, 100
                            add              R3, 1, R3
                            wait             400
                            add              R5, 200000000, R5
                            loop             R6, @loop_0
                            loop             R2, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(output.sequences["drive"], drive_str)
        assert is_q1asm_equal(output.sequences["readout"], readout_str)
        assert output.sequences["readout"]._acquisitions.to_dict() == {
            "Acquisition 1": {"num_bins": 15, "index": 1},
            "Acquisition 0": {"num_bins": 3, "index": 0},
        }
        assert [(name, data.shape) for name, data in output.acquisitions["readout"].items()] == [
            ("Acquisition 1", (3, 5)),
            ("Acquisition 0", (3,)),
        ]
        assert output.trigger_network_addresses == {}

    def test_measure_herald_without_loops(self):
        """With no loop around the herald, its bins start from 0."""
        wf = IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100))
        qp = QProgram()
        qp.qblox.measure_herald(bus="readout", waveform=wf, weights=wf, max_attempts=3)

        output = QbloxCompiler().compile(qprogram=qp)

        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

                            move             1, R0
                            move             0, R1
            main:
                            fb_acq_tb_id     1, 4
                            move             0, R2
                            move             3, R3
            herald:
                            play             0, 1, 4
                            acquire_weighed  0, R2, R1, R0, 100
                            add              R2, 1, R2
                            wait             200
                            fb_pop_data      1, R4
                            nop
                            cmp              R4, 2
                            jz               @herald_done
                            loop             R3, @herald
            herald_done:
                            fb_acq_tb_id     0, 4
                            wait_sync        4
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(output.sequences["readout"], readout_str)
        assert output.acquisitions["readout"]["Acquisition 0"].shape == (3,)
        assert output.trigger_network_addresses == {}

    @pytest.mark.parametrize(
        "padding_after_measure, readout_str",
        [
            (
                1000,
                """
                setup:
                                wait_sync        4
                                set_mrk          0
                                upd_param        4

                                move             1, R0
                                move             0, R1
                main:
                                fb_acq_tb_id     1, 4
                                move             0, R2
                                move             3, R3
                herald:
                                play             0, 1, 4
                                acquire_weighed  0, R2, R1, R0, 100
                                add              R2, 1, R2
                                wait             1000
                                fb_pop_data      1, R4
                                nop
                                cmp              R4, 2
                                jz               @herald_done
                                loop             R3, @herald
                herald_done:
                                fb_acq_tb_id     0, 4
                                wait_sync        4
                                set_mrk          0
                                upd_param        4
                                stop
                """,
            ),
            (
                100_000,
                """
                setup:
                                wait_sync        4
                                set_mrk          0
                                upd_param        4

                                move             1, R0
                                move             0, R1
                main:
                                fb_acq_tb_id     1, 4
                                move             0, R2
                                move             3, R3
                herald:
                                play             0, 1, 4
                                acquire_weighed  0, R2, R1, R0, 100
                                add              R2, 1, R2
                                wait             65535
                                wait             34465
                                fb_pop_data      1, R4
                                nop
                                cmp              R4, 2
                                jz               @herald_done
                                loop             R3, @herald
                herald_done:
                                fb_acq_tb_id     0, 4
                                wait_sync        4
                                set_mrk          0
                                upd_param        4
                                stop
                """,
            ),
        ],
    )
    def test_measure_herald_with_padding_after_measure(self, padding_after_measure: int, readout_str: str):
        """Each attempt waits padding_after_measure between its acquisition and fb_pop_data, split into several waits
        above the Q1ASM maximum."""
        wf = IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100))
        qp = QProgram()
        qp.qblox.measure_herald(
            bus="readout", waveform=wf, weights=wf, max_attempts=3, padding_after_measure=padding_after_measure
        )

        output = QbloxCompiler().compile(qprogram=qp)

        assert is_q1asm_equal(output.sequences["readout"], readout_str)

    def test_measure_herald_in_average_inside_for_loop(self):
        """Every shot of a loop iteration writes the same herald bins, which move on once per loop iteration.

        The herald takes the acquisition index after those of the bus's blocks, so after the average's measures.
        """
        wf = IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100))
        qp = QProgram()
        frequency = qp.variable(label="frequency", domain=Domain.Frequency)
        with qp.for_loop(variable=frequency, start=1e6, stop=2e6, step=1e6):
            with qp.average(10):
                qp.measure(bus="readout", waveform=wf, weights=wf)
                qp.wait(bus="readout", duration=50)
                qp.qblox.measure_herald(bus="readout", waveform=wf, weights=wf, max_attempts=3)
                qp.measure(bus="readout", waveform=wf, weights=wf)
                qp.wait(bus="readout", duration=50)

        output = QbloxCompiler().compile(qprogram=qp)

        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

                            move             1, R0
                            move             1, R1
                            move             0, R2
                            move             0, R3
            main:
                            move             0, R4
                            move             1000000, R5
                            move             2, R6
            loop_0:
                            move             10, R7
            avg_0:
                            play             0, 1, 4
                            acquire_weighed  0, R4, R3, R1, 100
                            wait             50
                            fb_acq_tb_id     1, 4
                            move             R2, R8
                            move             3, R9
            herald:
                            play             0, 1, 4
                            acquire_weighed  1, R8, R3, R1, 100
                            add              R8, 1, R8
                            wait             200
                            fb_pop_data      1, R10
                            nop
                            cmp              R10, 2
                            jz               @herald_done
                            loop             R9, @herald
            herald_done:
                            fb_acq_tb_id     0, 4
                            wait_sync        4
                            play             0, 1, 4
                            acquire_weighed  0, R0, R3, R1, 100
                            wait             50
                            loop             R7, @avg_0
                            add              R4, 2, R4
                            add              R2, 3, R2
                            add              R0, 2, R0
                            add              R5, 1000000, R5
                            loop             R6, @loop_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(output.sequences["readout"], readout_str)
        assert [(name, data.shape) for name, data in output.acquisitions["readout"].items()] == [
            ("Acquisition 0", (2,)),
            ("Acquisition 1", (2, 3)),
        ]

    def test_measure_herald_applies_the_delays_again(self):
        """The herald's wait_sync realigns every bus, so the next play is delayed again."""
        wf = IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100))
        drag = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
        qp = QProgram()
        with qp.average(10):
            qp.play(bus="drive", waveform=drag)
            qp.qblox.measure_herald(bus="readout", waveform=wf, weights=wf, max_attempts=3)
            qp.play(bus="drive", waveform=drag)

        sequences, _ = QbloxCompiler().compile(qprogram=qp, delays={"drive": 20})

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             10, R0
            avg_0:
                            wait             20
                            play             0, 1, 40
                            wait_sync        4
                            wait             20
                            play             0, 1, 40
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_measure_herald_after_acquisitions_beyond_one_index(self):
        """When the bus's acquisitions share index 0 (more than 32 of them), the herald takes index 1."""
        wf = IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100))
        qp = QProgram()
        for _ in range(33):
            with qp.average(1):
                qp.measure(bus="readout", waveform=wf, weights=wf)
        qp.wait(bus="readout", duration=50)
        qp.qblox.measure_herald(bus="readout", waveform=wf, weights=wf, max_attempts=2)

        output = QbloxCompiler().compile(qprogram=qp)

        assert output.sequences["readout"]._acquisitions.to_dict() == {
            "Acquisition 0": {"num_bins": 33, "index": 0},
            "Acquisition 1": {"num_bins": 2, "index": 1},
        }

    def test_measure_herald_without_free_acquisition_index_raises_error(self):
        """32 blocks with an acquisition take every acquisition index of the sequencer."""
        wf = IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100))
        qp = QProgram()
        for _ in range(32):
            with qp.average(1):
                qp.measure(bus="readout", waveform=wf, weights=wf)
        qp.wait(bus="readout", duration=50)
        qp.qblox.measure_herald(bus="readout", waveform=wf, weights=wf)

        with pytest.raises(
            ValueError,
            match=re.escape(
                "Bus 'readout' needs 33 acquisition indices with its qp.qblox.measure_herald(), but a sequencer has "
                "32."
            ),
        ):
            QbloxCompiler().compile(qprogram=qp)

    def test_measure_herald_before_acquisitions_beyond_one_index_raises_error(self):
        """With more than 32 blocks of measurements on the bus, they share one acquisition created at the first of
        them, so the herald must come after it."""
        wf = IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100))
        qp = QProgram()
        qp.qblox.measure_herald(bus="readout", waveform=wf, weights=wf, max_attempts=2)
        for _ in range(33):
            with qp.average(1):
                qp.measure(bus="readout", waveform=wf, weights=wf)

        with pytest.raises(
            NotImplementedError,
            match=re.escape(
                "On bus 'readout', which has measurements in more than 32 blocks, qp.qblox.measure_herald() must come "
                "after the first of them."
            ),
        ):
            QbloxCompiler().compile(qprogram=qp)

    def test_dynamic_sync(self, dynamic_sync_delay: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=dynamic_sync_delay)

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 2
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        assert len(sequences["readout"]._waveforms._waveforms) == 2
        assert len(sequences["readout"]._acquisitions._acquisitions) == 1
        assert len(sequences["readout"]._weights._weights) == 2
        assert len(sequences["readout"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4              
                            set_mrk          0              
                            upd_param        4              

            main:
                            move             100, R0         
                            move             11, R1        
            loop_0:
                            play             0, 1, 40       
                            wait             R0            
                            move             0, R2          
                            add              R0, 40, R3     
                            nop                             
                            sub              R2, R3, R4
                            nop                     
                            jlt              R4, 2147483648, @dynamic_sync_0
                            jge              R4, 4294967293, @negative_one_two_three_0
            after_dynamic_sync_0:
                            wait             2004           
                            add              R0, 10, R0    
                            loop             R1, @loop_0    
                            set_mrk          0              
                            upd_param        4              
                            stop                            
            dynamic_sync_0:
                            jlt              R4, 1, @after_dynamic_sync_0
                            jlt              R4, 4, @one_two_three_0
                            jge              R4, 65535, @long_wait_sync_0
                            wait             R4             
                            jmp              @after_dynamic_sync_0
            one_two_three_0:
                            add              R4, 4, R4      
                            nop                             
                            wait             R4             
                            jmp              @after_dynamic_sync_0
            negative_one_two_three_0:
                            wait             4              
                            jmp              @after_dynamic_sync_0
            long_wait_sync_0:
                            wait             65535          
                            sub              R4, 65535, R4
                            nop                           
                            jge              R4, 65535, @long_wait_sync_0
                            jmp              @dynamic_sync_0
        """
        
        readout_str = """
            setup:
                            wait_sync        4              
                            set_mrk          0              
                            upd_param        4              
                            
                            move             1, R0          
                            move             0, R1          
   
            main:
                            move             0, R2 
                            move             100, R3         
                            move             11, R4        
            loop_0:
                            move             40, R5         
                            add              R3, 40, R6     
                            nop                             
                            sub              R5, R6, R7
                            nop                 
                            jlt              R7, 2147483648, @other_max_duration_0
                            move             R6, R7         
            after_other_max_duration_0:
                            move             0, R8          
                            nop                             
                            sub              R7, R8, R9
                            nop                              
                            jlt              R9, 2147483648, @dynamic_sync_0
                            jge              R9, 4294967293, @negative_one_two_three_0
            after_dynamic_sync_0:
                            play             0, 1, 4        
                            acquire_weighed  0, R2, R1, R0, 2000
                            add              R2, 1, R2      
                            add              R3, 10, R3     
                            loop             R4, @loop_0    
                            set_mrk          0              
                            upd_param        4              
                            stop                            
            dynamic_sync_0:
                            jlt              R9, 1, @after_dynamic_sync_0
                            jlt              R9, 4, @one_two_three_0
                            jge              R9, 65535, @long_wait_sync_0
                            wait             R9             
                            jmp              @after_dynamic_sync_0
            one_two_three_0:
                            add              R9, 4, R9      
                            nop                             
                            wait             R9             
                            jmp              @after_dynamic_sync_0
            negative_one_two_three_0:
                            wait             4              
                            jmp              @after_dynamic_sync_0
            long_wait_sync_0:
                            wait             65535          
                            sub              R9, 65535, R9
                            nop                             
                            jge              R9, 65535, @long_wait_sync_0
                            jmp              @dynamic_sync_0
            other_max_duration_0:
                            move             R5, R7         
                            jmp              @after_other_max_duration_0
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_dynamic_sync_long_wait(self, dynamic_sync_long_wait: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=dynamic_sync_long_wait)

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 2
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        assert len(sequences["readout"]._waveforms._waveforms) == 2
        assert len(sequences["readout"]._acquisitions._acquisitions) == 1
        assert len(sequences["readout"]._weights._weights) == 2
        assert len(sequences["readout"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4              
                            set_mrk          0              
                            upd_param        4              
            main:
                            move             4, R0      
                            move             20000, R1          
            loop_0:
                            play             0, 1, 40                                   
                            move             R0, R2                    
                            jge              R0, 65535, @long_wait_0
                            wait             R0            
            continue_after_long_wait_0:
                            move             0, R3          
                            add              R0, 40, R4     
                            nop                             
                            sub              R3, R4, R5
                            nop                                  
                            jlt              R5, 2147483648, @dynamic_sync_0
                            jge              R5, 4294967293, @negative_one_two_three_0
            after_dynamic_sync_0:
                            wait             1004           
                            add              R0, 10, R0      
                            loop             R1, @loop_0    
                            set_mrk          0              
                            upd_param        4              
                            stop                            
            long_wait_0:
                            wait             65535          
                            sub              R2, 65535, R2
                            nop                              
                            jge              R2, 65535, @long_wait_0
                            wait             R2             
                            jmp              @continue_after_long_wait_0
            dynamic_sync_0:
                            jlt              R5, 1, @after_dynamic_sync_0
                            jlt              R5, 4, @one_two_three_0
                            jge              R5, 65535, @long_wait_sync_0
                            wait             R5             
                            jmp              @after_dynamic_sync_0
            one_two_three_0:
                            add              R5, 4, R5      
                            nop                             
                            wait             R5             
                            jmp              @after_dynamic_sync_0
            negative_one_two_three_0:
                            wait             4              
                            jmp              @after_dynamic_sync_0
            long_wait_sync_0:
                            wait             65535          
                            sub              R5, 65535, R5
                            nop                            
                            jge              R5, 65535, @long_wait_sync_0
                            jmp              @dynamic_sync_0
                """

        readout_str = """
            setup:
                            wait_sync        4              
                            set_mrk          0              
                            upd_param        4

                            move             1, R0          
                            move             0, R1          
                                        
            main:
                            move             0, R2 
                            move             4, R3      
                            move             20000, R4          
            loop_0:
                            move             40, R5         
                            add              R3, 40, R6     
                            nop                             
                            sub              R5, R6, R7
                            nop                                
                            jlt              R7, 2147483648, @other_max_duration_0
                            move             R6, R7         
            after_other_max_duration_0:
                            move             0, R8          
                            nop                             
                            sub              R7, R8, R9
                            nop                                
                            jlt              R9, 2147483648, @dynamic_sync_0
                            jge              R9, 4294967293, @negative_one_two_three_0
            after_dynamic_sync_0:
                            play             0, 1, 4        
                            acquire_weighed  0, R2, R1, R0, 1000
                            add              R2, 1, R2      
                            add              R3, 10, R3      
                            loop             R4, @loop_0    
                            set_mrk          0              
                            upd_param        4              
                            stop                            
            dynamic_sync_0:
                            jlt              R9, 1, @after_dynamic_sync_0
                            jlt              R9, 4, @one_two_three_0
                            jge              R9, 65535, @long_wait_sync_0
                            wait             R9             
                            jmp              @after_dynamic_sync_0
            one_two_three_0:
                            add              R9, 4, R9      
                            nop                             
                            wait             R9             
                            jmp              @after_dynamic_sync_0
            negative_one_two_three_0:
                            wait             4              
                            jmp              @after_dynamic_sync_0
            long_wait_sync_0:
                            wait             65535          
                            sub              R9, 65535, R9
                            nop                             
                            jge              R9, 65535, @long_wait_sync_0
                            jmp              @dynamic_sync_0
            other_max_duration_0:
                            move             R5, R7         
                            jmp              @after_other_max_duration_0
        """
        assert is_q1asm_equal(sequences["readout"], readout_str)
        assert is_q1asm_equal(sequences["drive"], drive_str)


    def test_dynamic_sync_variable_expression_difference(self, dynamic_sync_variable_expression_difference: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=dynamic_sync_variable_expression_difference)

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 2
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        assert len(sequences["readout"]._waveforms._waveforms) == 2
        assert len(sequences["readout"]._acquisitions._acquisitions) == 1
        assert len(sequences["readout"]._weights._weights) == 2
        assert len(sequences["readout"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4              
                            set_mrk          0              
                            upd_param        4              
            main:
                            move             100, R0         
                            move             11, R1        
            loop_0:
                            play             0, 1, 40                                   
                            sub              R0, 50, R2     
                            nop                             
                            wait             R2             
                            move             0, R3                                     
                            add              R2, 40, R4     
                            nop                             
                            sub              R3, R4, R5
                            nop                                
                            jlt              R5, 2147483648, @dynamic_sync_0
                            jge              R5, 4294967293, @negative_one_two_three_0
            after_dynamic_sync_0:
                            move             50, R6         
                            nop                             
                            sub              R6, R0, R7     
                            nop                             
                            wait             R7             
                            move             0, R3                                
                            add              R7, 0, R4      
                            nop                             
                            sub              R3, R4, R5
                            nop                              
                            jlt              R5, 2147483648, @dynamic_sync_1
                            jge              R5, 4294967293, @negative_one_two_three_1
            after_dynamic_sync_1:
                            wait             2004           
                            add              R0, 10, R0    
                            loop             R1, @loop_0    
                            set_mrk          0              
                            upd_param        4              
                            stop                            
            dynamic_sync_0:
                            jlt              R5, 1, @after_dynamic_sync_0
                            jlt              R5, 4, @one_two_three_0
                            jge              R5, 65535, @long_wait_sync_0
                            wait             R5             
                            jmp              @after_dynamic_sync_0
            one_two_three_0:
                            add              R5, 4, R5      
                            nop                             
                            wait             R5             
                            jmp              @after_dynamic_sync_0
            negative_one_two_three_0:
                            wait             4              
                            jmp              @after_dynamic_sync_0
            long_wait_sync_0:
                            wait             65535          
                            sub              R5, 65535, R5
                            nop                             
                            jge              R5, 65535, @long_wait_sync_0
                            jmp              @dynamic_sync_0
            dynamic_sync_1:
                            jlt              R5, 1, @after_dynamic_sync_1
                            jlt              R5, 4, @one_two_three_1
                            jge              R5, 65535, @long_wait_sync_1
                            wait             R5             
                            jmp              @after_dynamic_sync_1
            one_two_three_1:
                            add              R5, 4, R5      
                            nop                             
                            wait             R5             
                            jmp              @after_dynamic_sync_1
            negative_one_two_three_1:
                            wait             4              
                            jmp              @after_dynamic_sync_1
            long_wait_sync_1:
                            wait             65535          
                            sub              R5, 65535, R5
                            nop                             
                            jge              R5, 65535, @long_wait_sync_1
                            jmp              @dynamic_sync_1
                """

        readout_str = """
            setup:
                            wait_sync        4              
                            set_mrk          0              
                            upd_param        4   

                            move             1, R0          
                            move             0, R1          
            main:          
                            move             0, R2
                            move             100, R3         
                            move             11, R4        
            loop_0:                           
                            sub              R3, 50, R5                             
                            move             40, R6         
                            add              R5, 40, R7     
                            nop                             
                            sub              R6, R7, R8
                            nop                                
                            jlt              R8, 2147483648, @other_max_duration_0
                            move             R7, R8         
            after_other_max_duration_0:
                            move             0, R9          
                            nop                             
                            sub              R8, R9, R10
                            nop                                
                            jlt              R10, 2147483648, @dynamic_sync_0
                            jge              R10, 4294967293, @negative_one_two_three_0
            after_dynamic_sync_0:
                            move             50, R11        
                            nop                             
                            sub              R11, R3, R5                                 
                            move             0, R6          
                            add              R5, 0, R7      
                            nop                             
                            sub              R6, R7, R8
                            nop                                
                            jlt              R8, 2147483648, @other_max_duration_1
                            move             R7, R8         
            after_other_max_duration_1:
                            move             0, R12         
                            nop                             
                            sub              R8, R12, R10
                            nop                               
                            jlt              R10, 2147483648, @dynamic_sync_1
                            jge              R10, 4294967293, @negative_one_two_three_1
            after_dynamic_sync_1:
                            play             0, 1, 4        
                            acquire_weighed  0, R2, R1, R0, 2000
                            add              R2, 1, R2      
                            add              R3, 10, R3     
                            loop             R4, @loop_0    
                            set_mrk          0              
                            upd_param        4              
                            stop                            
            dynamic_sync_0:
                            jlt              R10, 1, @after_dynamic_sync_0
                            jlt              R10, 4, @one_two_three_0
                            jge              R10, 65535, @long_wait_sync_0
                            wait             R10            
                            jmp              @after_dynamic_sync_0
            one_two_three_0:
                            add              R10, 4, R10    
                            nop                             
                            wait             R10            
                            jmp              @after_dynamic_sync_0
            negative_one_two_three_0:
                            wait             4              
                            jmp              @after_dynamic_sync_0
            long_wait_sync_0:
                            wait             65535          
                            sub              R10, 65535, R10
                            nop                          
                            jge              R10, 65535, @long_wait_sync_0
                            jmp              @dynamic_sync_0
            other_max_duration_0:
                            move             R6, R8         
                            jmp              @after_other_max_duration_0
            dynamic_sync_1:
                            jlt              R10, 1, @after_dynamic_sync_1
                            jlt              R10, 4, @one_two_three_1
                            jge              R10, 65535, @long_wait_sync_1
                            wait             R10            
                            jmp              @after_dynamic_sync_1
            one_two_three_1:
                            add              R10, 4, R10    
                            nop                             
                            wait             R10            
                            jmp              @after_dynamic_sync_1
            negative_one_two_three_1:
                            wait             4              
                            jmp              @after_dynamic_sync_1
            long_wait_sync_1:
                            wait             65535          
                            sub              R10, 65535, R10 
                            nop                            
                            jge              R10, 65535, @long_wait_sync_1
                            jmp              @dynamic_sync_1
            other_max_duration_1:
                            move             R6, R8         
                            jmp              @after_other_max_duration_1
        """
        assert is_q1asm_equal(sequences["readout"], readout_str)
        assert is_q1asm_equal(sequences["drive"], drive_str)


    def test_dynamic_sync_variable_expression_sum(self, dynamic_sync_variable_expression_sum: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=dynamic_sync_variable_expression_sum)

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        assert len(sequences["drive"]._waveforms._waveforms) == 2
        assert len(sequences["drive"]._acquisitions._acquisitions) == 0
        assert len(sequences["drive"]._weights._weights) == 0
        assert len(sequences["drive"]._program.compiler_flags) == 0

        assert len(sequences["readout"]._waveforms._waveforms) == 2
        assert len(sequences["readout"]._acquisitions._acquisitions) == 1
        assert len(sequences["readout"]._weights._weights) == 2
        assert len(sequences["readout"]._program.compiler_flags) == 0

        drive_str = """
            setup:
                            wait_sync        4              
                            set_mrk          0              
                            upd_param        4              
            main:
                            move             100, R0       
                            move             4991, R1        
            loop_0:
                            play             0, 1, 40                                   
                            add              R0, 500, R2    
                            nop                             
                            wait             R2             
                            move             0, R3                                     
                            add              R2, 40, R4     
                            nop                             
                            sub              R3, R4, R5
                            nop                                 
                            jlt              R5, 2147483648, @dynamic_sync_0
                            jge              R5, 4294967293, @negative_one_two_three_0
            after_dynamic_sync_0:                           
                            add              R0, 20000, R6                          
                            nop                             
                            move             R6, R7                                   
                            jge              R6, 65535, @long_wait_0
                            wait             R6             
            continue_after_long_wait_0:
                            move             0, R3                             
                            add              R6, 0, R4      
                            nop                             
                            sub              R3, R4, R5
                            nop                                
                            jlt              R5, 2147483648, @dynamic_sync_1
                            jge              R5, 4294967293, @negative_one_two_three_1
            after_dynamic_sync_1:
                            wait             2004           
                            add              R0, 10, R0   
                            loop             R1, @loop_0    
                            set_mrk          0              
                            upd_param        4              
                            stop                            
            long_wait_0:
                            wait             65535          
                            sub              R7, 65535, R7
                            nop                              
                            jge              R7, 65535, @long_wait_0
                            wait             R7             
                            jmp              @continue_after_long_wait_0
            dynamic_sync_0:
                            jlt              R5, 1, @after_dynamic_sync_0
                            jlt              R5, 4, @one_two_three_0
                            jge              R5, 65535, @long_wait_sync_0
                            wait             R5             
                            jmp              @after_dynamic_sync_0
            one_two_three_0:
                            add              R5, 4, R5      
                            nop                             
                            wait             R5             
                            jmp              @after_dynamic_sync_0
            negative_one_two_three_0:
                            wait             4              
                            jmp              @after_dynamic_sync_0
            long_wait_sync_0:
                            wait             65535          
                            sub              R5, 65535, R5
                            nop                            
                            jge              R5, 65535, @long_wait_sync_0
                            jmp              @dynamic_sync_0
            dynamic_sync_1:
                            jlt              R5, 1, @after_dynamic_sync_1
                            jlt              R5, 4, @one_two_three_1
                            jge              R5, 65535, @long_wait_sync_1
                            wait             R5             
                            jmp              @after_dynamic_sync_1
            one_two_three_1:
                            add              R5, 4, R5      
                            nop                             
                            wait             R5             
                            jmp              @after_dynamic_sync_1
            negative_one_two_three_1:
                            wait             4              
                            jmp              @after_dynamic_sync_1
            long_wait_sync_1:
                            wait             65535          
                            sub              R5, 65535, R5
                            nop                            
                            jge              R5, 65535, @long_wait_sync_1
                            jmp              @dynamic_sync_1
                """

        readout_str = """
            setup:
                            wait_sync        4              
                            set_mrk          0              
                            upd_param        4    

                            move             1, R0          
                            move             0, R1                      
            main:
                            move             0, R2
                            move             100, R3       
                            move             4991, R4        
            loop_0:                         
                            add              R3, 500, R5                         
                            move             40, R6         
                            add              R5, 40, R7     
                            nop                             
                            sub              R6, R7, R8
                            nop                                 
                            jlt              R8, 2147483648, @other_max_duration_0
                            move             R7, R8         
            after_other_max_duration_0:
                            move             0, R9          
                            nop                             
                            sub              R8, R9, R10
                            nop                              
                            jlt              R10, 2147483648, @dynamic_sync_0
                            jge              R10, 4294967293, @negative_one_two_three_0
            after_dynamic_sync_0:                      
                            add              R3, 20000, R5                           
                            move             0, R6          
                            add              R5, 0, R7      
                            nop                             
                            sub              R6, R7, R8
                            nop                                
                            jlt              R8, 2147483648, @other_max_duration_1
                            move             R7, R8         
            after_other_max_duration_1:
                            move             0, R11         
                            nop                             
                            sub              R8, R11, R10
                            nop                               
                            jlt              R10, 2147483648, @dynamic_sync_1
                            jge              R10, 4294967293, @negative_one_two_three_1
            after_dynamic_sync_1:
                            play             0, 1, 4        
                            acquire_weighed  0, R2, R1, R0, 2000
                            add              R2, 1, R2      
                            add              R3, 10, R3     
                            loop             R4, @loop_0    
                            set_mrk          0              
                            upd_param        4              
                            stop                            
            dynamic_sync_0:
                            jlt              R10, 1, @after_dynamic_sync_0
                            jlt              R10, 4, @one_two_three_0
                            jge              R10, 65535, @long_wait_sync_0
                            wait             R10            
                            jmp              @after_dynamic_sync_0
            one_two_three_0:
                            add              R10, 4, R10    
                            nop                             
                            wait             R10            
                            jmp              @after_dynamic_sync_0
            negative_one_two_three_0:
                            wait             4              
                            jmp              @after_dynamic_sync_0
            long_wait_sync_0:
                            wait             65535          
                            sub              R10, 65535, R10
                            nop                         
                            jge              R10, 65535, @long_wait_sync_0
                            jmp              @dynamic_sync_0
            other_max_duration_0:
                            move             R6, R8         
                            jmp              @after_other_max_duration_0
            dynamic_sync_1:
                            jlt              R10, 1, @after_dynamic_sync_1
                            jlt              R10, 4, @one_two_three_1
                            jge              R10, 65535, @long_wait_sync_1
                            wait             R10            
                            jmp              @after_dynamic_sync_1
            one_two_three_1:
                            add              R10, 4, R10    
                            nop                             
                            wait             R10            
                            jmp              @after_dynamic_sync_1
            negative_one_two_three_1:
                            wait             4              
                            jmp              @after_dynamic_sync_1
            long_wait_sync_1:
                            wait             65535          
                            sub              R10, 65535, R10
                            nop                         
                            jge              R10, 65535, @long_wait_sync_1
                            jmp              @dynamic_sync_1
            other_max_duration_1:
                            move             R6, R8         
                            jmp              @after_other_max_duration_1
                """

        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_delay_with_dynamic_time(self, dynamic_sync: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=dynamic_sync, delays={"drive": 20})

        assert len(sequences) == 2
        assert "drive" in sequences
        assert "readout" in sequences

        drive_str = """
            setup:
                            wait_sync        4              
                            set_mrk          0              
                            upd_param        4              
            main:
                            move             100, R0         
                            move             11, R1        
            loop_0:
                            wait             20             
                            play             0, 1, 40       
                            wait             R0             
                            move             0, R2          
                            add              R0, 40, R3     
                            nop                             
                            sub              R2, R3, R4
                            nop                                
                            jlt              R4, 2147483648, @dynamic_sync_0
                            jge              R4, 4294967293, @negative_one_two_three_0
            after_dynamic_sync_0:                          
                            sub              R0, 30, R5     
                            nop                             
                            wait             R5             
                            move             2024, R2                                    
                            add              R5, 0, R3      
                            nop                             
                            sub              R2, R3, R4
                            nop                                
                            jlt              R4, 2147483648, @dynamic_sync_1
                            jge              R4, 4294967293, @negative_one_two_three_1
            after_dynamic_sync_1:
                            add              R0, 10, R0
                            loop             R1, @loop_0    
                            set_mrk          0              
                            upd_param        4              
                            stop                            
            dynamic_sync_0:
                            jlt              R4, 1, @after_dynamic_sync_0
                            jlt              R4, 4, @one_two_three_0
                            jge              R4, 65535, @long_wait_sync_0
                            wait             R4             
                            jmp              @after_dynamic_sync_0
            one_two_three_0:
                            add              R4, 4, R4      
                            nop                             
                            wait             R4             
                            jmp              @after_dynamic_sync_0
            negative_one_two_three_0:
                            wait             4              
                            jmp              @after_dynamic_sync_0
            long_wait_sync_0:
                            wait             65535          
                            sub              R4, 65535, R4
                            nop                              
                            jge              R4, 65535, @long_wait_sync_0
                            jmp              @dynamic_sync_0
            dynamic_sync_1:
                            jlt              R4, 1, @after_dynamic_sync_1
                            jlt              R4, 4, @one_two_three_1
                            jge              R4, 65535, @long_wait_sync_1
                            wait             R4             
                            jmp              @after_dynamic_sync_1
            one_two_three_1:
                            add              R4, 4, R4      
                            nop                             
                            wait             R4             
                            jmp              @after_dynamic_sync_1
            negative_one_two_three_1:
                            wait             4              
                            jmp              @after_dynamic_sync_1
            long_wait_sync_1:
                            wait             65535          
                            sub              R4, 65535, R4
                            nop                              
                            jge              R4, 65535, @long_wait_sync_1
                            jmp              @dynamic_sync_1
        """

        readout_str = """
            setup:
                            wait_sync        4              
                            set_mrk          0              
                            upd_param        4     

                            move             1, R0          
                            move             0, R1                  
            main:
                            move             0, R2
                            move             100, R3         
                            move             11, R4        
            loop_0:
                            move             40, R5         
                            add              R3, 40, R6     
                            nop                             
                            sub              R5, R6, R7
                            nop                                  
                            jlt              R7, 2147483648, @other_max_duration_0
                            move             R6, R7         
            after_other_max_duration_0:
                            move             0, R8          
                            nop                             
                            sub              R7, R8, R9
                            nop                                 
                            jlt              R9, 2147483648, @dynamic_sync_0
                            jge              R9, 4294967293, @negative_one_two_three_0
            after_dynamic_sync_0:                          
                            sub              R3, 30, R10                               
                            play             0, 1, 4        
                            acquire_weighed  0, R2, R1, R0, 2000
                            add              R2, 1, R2      
                            wait             20             
                            move             0, R5          
                            add              R10, 0, R6     
                            nop                             
                            sub              R5, R6, R7
                            nop                              
                            jlt              R7, 2147483648, @other_max_duration_1
                            move             R6, R7         
            after_other_max_duration_1:
                            move             2024, R11      
                            nop                             
                            sub              R7, R11, R9 
                            nop          
                            jlt              R9, 2147483648, @dynamic_sync_1
                            jge              R9, 4294967293, @negative_one_two_three_1
            after_dynamic_sync_1:
                            add              R3, 10, R3     
                            loop             R4, @loop_0    
                            set_mrk          0              
                            upd_param        4              
                            stop                            
            dynamic_sync_0:
                            jlt              R9, 1, @after_dynamic_sync_0
                            jlt              R9, 4, @one_two_three_0
                            jge              R9, 65535, @long_wait_sync_0
                            wait             R9             
                            jmp              @after_dynamic_sync_0
            one_two_three_0:
                            add              R9, 4, R9      
                            nop                             
                            wait             R9             
                            jmp              @after_dynamic_sync_0
            negative_one_two_three_0:
                            wait             4              
                            jmp              @after_dynamic_sync_0
            long_wait_sync_0:
                            wait             65535          
                            sub              R9, 65535, R9
                            nop                             
                            jge              R9, 65535, @long_wait_sync_0
                            jmp              @dynamic_sync_0
            other_max_duration_0:
                            move             R5, R7         
                            jmp              @after_other_max_duration_0
            dynamic_sync_1:
                            jlt              R9, 1, @after_dynamic_sync_1
                            jlt              R9, 4, @one_two_three_1
                            jge              R9, 65535, @long_wait_sync_1
                            wait             R9             
                            jmp              @after_dynamic_sync_1
            one_two_three_1:
                            add              R9, 4, R9      
                            nop                             
                            wait             R9             
                            jmp              @after_dynamic_sync_1
            negative_one_two_three_1:
                            wait             4              
                            jmp              @after_dynamic_sync_1
            long_wait_sync_1:
                            wait             65535          
                            sub              R9, 65535, R9
                            nop       
                            jge              R9, 65535, @long_wait_sync_1
                            jmp              @dynamic_sync_1
            other_max_duration_1:
                            move             R5, R7         
                            jmp              @after_other_max_duration_1
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_cryoscope(self, cryoscope_qprogram):
        compiler = QbloxCompiler()
        sequences = compiler.compile(cryoscope_qprogram)
        drive_str = """setup:
                                wait_sync        4              
                                set_mrk          0              
                                upd_param        4              
                        main: 
                                set_awg_gain     32767, 32767   
                                move             2000, R0       
                        avg_0:       
                                move             9830, R1       
                                nop                             
                                not              R1, R1        
                                nop                             
                                add              R1, 1, R1
                                move             21, R2     
                        loop_0:
                                move             80, R3         
                                move             80, R4         
                        loop_1:
                                play             0, 1, 40       
                                wait             30             
                                wait             R3             
                                move             4, R5          
                                add              R3, 0, R6      
                                nop                             
                                sub              R5, R6, R7
                                nop                               
                                jlt              R7, 2147483648, @dynamic_sync_0
                                jge              R7, 4294967293, @negative_one_two_three_0
                        after_dynamic_sync_0:
                                wait             289            
                                play             0, 1, 40       
                                wait             1419           
                                wait             65535          
                                wait             65535          
                                wait             65535          
                                wait             3395           
                                play             0, 1, 40       
                                wait             30             
                                wait             R3             
                                move             4, R5          
                                add              R3, 0, R6      
                                nop                             
                                sub              R5, R6, R7
                                nop                               
                                jlt              R7, 2147483648, @dynamic_sync_1
                                jge              R7, 4294967293, @negative_one_two_three_1
                        after_dynamic_sync_1:
                                wait             289            
                                play             0, 1, 40       
                                wait             1419           
                                wait             65535          
                                wait             65535          
                                wait             65535          
                                wait             3395            
                                add              R3, 1, R3      
                                loop             R4, @loop_1    
                                add              R1, 983, R1    
                                loop             R2, @loop_0    
                                loop             R0, @avg_0     
                                set_mrk          0              
                                upd_param        4              
                                stop                            
                        dynamic_sync_0:
                                jlt              R7, 1, @after_dynamic_sync_0
                                jlt              R7, 4, @one_two_three_0
                                jge              R7, 65535, @long_wait_sync_0
                                wait             R7             
                                jmp              @after_dynamic_sync_0
                        one_two_three_0:
                                add              R7, 4, R7      
                                nop                             
                                wait             R7             
                                jmp              @after_dynamic_sync_0
                        negative_one_two_three_0:
                                wait             4              
                                jmp              @after_dynamic_sync_0
                        long_wait_sync_0:
                                wait             65535          
                                sub              R7, 65535, R7
                                nop                              
                                jge              R7, 65535, @long_wait_sync_0
                                jmp              @dynamic_sync_0
                        dynamic_sync_1:
                                jlt              R7, 1, @after_dynamic_sync_1
                                jlt              R7, 4, @one_two_three_1
                                jge              R7, 65535, @long_wait_sync_1
                                wait             R7             
                                jmp              @after_dynamic_sync_1
                        one_two_three_1:
                                add              R7, 4, R7      
                                nop                             
                                wait             R7             
                                jmp              @after_dynamic_sync_1
                        negative_one_two_three_1:
                                wait             4              
                                jmp              @after_dynamic_sync_1
                        long_wait_sync_1:
                                wait             65535          
                                sub              R7, 65535, R7
                                nop                              
                                jge              R7, 65535, @long_wait_sync_1
                                jmp              @dynamic_sync_1"""

        readout_str="""setup:
                                wait_sync        4              
                                set_mrk          0              
                                upd_param        4              
                    main: 
                                set_awg_gain     32767, 32767 
                                move             0, R0            
                                move             2000, R1       
                avg_0:
                                move             0, R2
                                move             9830, R3       
                                nop                             
                                not              R3, R3         
                                nop                             
                                add              R3, 1, R3      
                                move             21, R4     
                loop_0:
                                move             80, R5         
                                move             80, R6         
                loop_1:
                                upd_param        40
                                wait             30
                                move             4, R7
                                add              R5, 0, R8
                                nop
                                sub              R7, R8, R9
                                nop
                                jlt              R9, 2147483648, @other_max_duration_0
                                move             R8, R9
                after_other_max_duration_0:
                                move             0, R10
                                nop
                                sub              R9, R10, R11
                                nop                        
                                jlt              R11, 2147483648, @dynamic_sync_0
                                jge              R11, 4294967293, @negative_one_two_three_0
                after_dynamic_sync_0:
                                wait             359            
                                play             0, 0, 4        
                                acquire_weighed  0, R2, R0, R0, 1385
                                add              R2, 1, R2     
                                wait             65535          
                                wait             65535          
                                wait             65535          
                                wait             3465           
                                move             4, R7          
                                add              R5, 0, R8      
                                nop                             
                                sub              R7, R8, R9
                                nop                               
                                jlt              R9, 2147483648, @other_max_duration_1
                                move             R8, R9         
                after_other_max_duration_1:
                                move             0, R12         
                                nop                             
                                sub              R9, R12, R11
                                nop                             
                                jlt              R11, 2147483648, @dynamic_sync_1
                                jge              R11, 4294967293, @negative_one_two_three_1
                after_dynamic_sync_1:
                                wait             359            
                                play             0, 0, 4        
                                acquire_weighed  0, R2, R0, R0, 1385
                                add              R2, 1, R2      
                                wait             65535          
                                wait             65535          
                                wait             65535          
                                wait             3395           
                                add              R5, 1, R5      
                                loop             R6, @loop_1    
                                add              R3, 983, R3    
                                loop             R4, @loop_0    
                                loop             R1, @avg_0     
                                set_mrk          0              
                                upd_param        4              
                                stop                            
                dynamic_sync_0:
                                jlt              R11, 1, @after_dynamic_sync_0
                                jlt              R11, 4, @one_two_three_0
                                jge              R11, 65535, @long_wait_sync_0
                                wait             R11            
                                jmp              @after_dynamic_sync_0
                one_two_three_0:
                                add              R11, 4, R11    
                                nop                             
                                wait             R11            
                                jmp              @after_dynamic_sync_0
                negative_one_two_three_0:
                                wait             4              
                                jmp              @after_dynamic_sync_0
                long_wait_sync_0:
                                wait             65535          
                                sub              R11, 65535, R11
                                nop                           
                                jge              R11, 65535, @long_wait_sync_0
                                jmp              @dynamic_sync_0
                other_max_duration_0:
                                move             R7, R9         
                                jmp              @after_other_max_duration_0
                dynamic_sync_1:
                                jlt              R11, 1, @after_dynamic_sync_1
                                jlt              R11, 4, @one_two_three_1
                                jge              R11, 65535, @long_wait_sync_1
                                wait             R11            
                                jmp              @after_dynamic_sync_1
                one_two_three_1:
                                add              R11, 4, R11    
                                nop                             
                                wait             R11            
                                jmp              @after_dynamic_sync_1
                negative_one_two_three_1:
                                wait             4              
                                jmp              @after_dynamic_sync_1
                long_wait_sync_1:
                                wait             65535          
                                sub              R11, 65535, R11
                                nop                            
                                jge              R11, 65535, @long_wait_sync_1
                                jmp              @dynamic_sync_1
                other_max_duration_1:
                                move             R7, R9         
                                jmp              @after_other_max_duration_1"""

        flux_str="""setup:
                                wait_sync        4              
                                set_mrk          0              
                                upd_param        4              
                main:
                                move             2000, R0       
                avg_0:
                                move             9830, R1                
                                nop                             
                                not              R1, R1        
                                nop                             
                                add              R1, 1, R1  
                                move             21, R2    
                loop_0:
                                move             80, R3         
                                move             80, R4         
                loop_1:
                                set_awg_gain     R1, R1
                                upd_param        40
                                wait             30
                                play             0, 1, 4
                                move             0, R5          
                                add              R3, 0, R6      
                                nop                             
                                sub              R5, R6, R7
                                nop                                
                                jlt              R7, 2147483648, @other_max_duration_0
                                move             R6, R7         
                after_other_max_duration_0:
                                move             4, R8          
                                nop                             
                                sub              R7, R8, R9
                                nop                                 
                                jlt              R9, 2147483648, @dynamic_sync_0
                                jge              R9, 4294967293, @negative_one_two_three_0
                after_dynamic_sync_0:
                                play             2, 1, 4        
                                wait             1744           
                                wait             65535          
                                wait             65535          
                                wait             65535          
                                wait             3465           
                                play             0, 1, 4        
                                move             0, R5          
                                add              R3, 0, R6      
                                nop                             
                                sub              R5, R6, R7 
                                nop                               
                                jlt              R7, 2147483648, @other_max_duration_1
                                move             R6, R7         
                after_other_max_duration_1:
                                move             4, R10         
                                nop                             
                                sub              R7, R10, R9
                                nop                              
                                jlt              R9, 2147483648, @dynamic_sync_1
                                jge              R9, 4294967293, @negative_one_two_three_1
                after_dynamic_sync_1:
                                play             2, 1, 4        
                                wait             1744           
                                wait             65535          
                                wait             65535          
                                wait             65535          
                                wait             3395           
                                add              R3, 1, R3      
                                loop             R4, @loop_1    
                                add              R1, 983, R1    
                                loop             R2, @loop_0    
                                loop             R0, @avg_0     
                                set_mrk          0              
                                upd_param        4              
                                stop                            
                dynamic_sync_0:
                                jlt              R9, 1, @after_dynamic_sync_0
                                jlt              R9, 4, @one_two_three_0
                                jge              R9, 65535, @long_wait_sync_0
                                wait             R9             
                                jmp              @after_dynamic_sync_0
                one_two_three_0:
                                add              R9, 4, R9      
                                nop                             
                                wait             R9             
                                jmp              @after_dynamic_sync_0
                negative_one_two_three_0:
                                wait             4              
                                jmp              @after_dynamic_sync_0
                long_wait_sync_0:
                                wait             65535          
                                sub              R9, 65535, R9
                                nop                             
                                jge              R9, 65535, @long_wait_sync_0
                                jmp              @dynamic_sync_0
                other_max_duration_0:
                                move             R5, R7         
                                jmp              @after_other_max_duration_0
                dynamic_sync_1:
                                jlt              R9, 1, @after_dynamic_sync_1
                                jlt              R9, 4, @one_two_three_1
                                jge              R9, 65535, @long_wait_sync_1
                                wait             R9             
                                jmp              @after_dynamic_sync_1
                one_two_three_1:
                                add              R9, 4, R9      
                                nop                             
                                wait             R9             
                                jmp              @after_dynamic_sync_1
                negative_one_two_three_1:
                                wait             4              
                                jmp              @after_dynamic_sync_1
                long_wait_sync_1:
                                wait             65535          
                                sub              R9, 65535, R9
                                nop                              
                                jge              R9, 65535, @long_wait_sync_1
                                jmp              @dynamic_sync_1
                other_max_duration_1:
                                move             R5, R7         
                                jmp              @after_other_max_duration_1
                                
                                """

        assert is_q1asm_equal(sequences.sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences.sequences["readout"], readout_str)
        assert is_q1asm_equal(sequences.sequences["flux"], flux_str)


    def test_dynamic_wait_three_buses_dynamic_static(self, dynamic_wait_three_buses_dynamic_static):
        compiler = QbloxCompiler()
        sequences = compiler.compile(dynamic_wait_three_buses_dynamic_static)
        flux_str = """setup:
                                wait_sync        4              
                                set_mrk          0              
                                upd_param        4              

                main:
                                move             100, R0
                                move             11, R1      
                                        
                loop_0:
                                move             0, R2          
                                add              R0, 0, R3      
                                nop                             
                                sub              R2, R3, R4
                                nop                                
                                jlt              R4, 2147483648, @other_max_duration_0
                                move             R3, R4         
                after_other_max_duration_0:
                                move             0, R5          
                                nop                             
                                sub              R4, R5, R6
                                nop                             
                                jlt              R6, 2147483648, @dynamic_sync_0
                                jge              R6, 4294967293, @negative_one_two_three_0
                after_dynamic_sync_0:
                                wait             40             
                                move             0, R2          
                                add              R0, 0, R3      
                                nop                             
                                sub              R2, R3, R4
                                nop                               
                                jlt              R4, 2147483648, @other_max_duration_1
                                move             R3, R4         
                after_other_max_duration_1:
                                move             0, R7          
                                nop                             
                                sub              R4, R7, R6
                                nop                                
                                jlt              R6, 2147483648, @dynamic_sync_1
                                jge              R6, 4294967293, @negative_one_two_three_1
                after_dynamic_sync_1:
                                play             0, 1, 40       
                                add              R0, 10, R0     
                                loop             R1, @loop_0    
                                set_mrk          0              
                                upd_param        4              
                                stop                            
                dynamic_sync_0:
                                jlt              R6, 1, @after_dynamic_sync_0
                                jlt              R6, 4, @one_two_three_0
                                jge              R6, 65535, @long_wait_sync_0
                                wait             R6             
                                jmp              @after_dynamic_sync_0
                one_two_three_0:
                                add              R6, 4, R6      
                                nop                             
                                wait             R6             
                                jmp              @after_dynamic_sync_0
                negative_one_two_three_0:
                                wait             4              
                                jmp              @after_dynamic_sync_0
                long_wait_sync_0:
                                wait             65535          
                                sub              R6, 65535, R6
                                nop                              
                                jge              R6, 65535, @long_wait_sync_0
                                jmp              @dynamic_sync_0
                other_max_duration_0:
                                move             R2, R4         
                                jmp              @after_other_max_duration_0
                dynamic_sync_1:
                                jlt              R6, 1, @after_dynamic_sync_1
                                jlt              R6, 4, @one_two_three_1
                                jge              R6, 65535, @long_wait_sync_1
                                wait             R6             
                                jmp              @after_dynamic_sync_1
                one_two_three_1:
                                add              R6, 4, R6      
                                nop                             
                                wait             R6             
                                jmp              @after_dynamic_sync_1
                negative_one_two_three_1:
                                wait             4              
                                jmp              @after_dynamic_sync_1
                long_wait_sync_1:
                                wait             65535          
                                sub              R6, 65535, R6   
                                nop                           
                                jge              R6, 65535, @long_wait_sync_1
                                jmp              @dynamic_sync_1
                other_max_duration_1:
                                move             R2, R4         
                                jmp              @after_other_max_duration_1"""
        
        assert is_q1asm_equal(sequences.sequences["flux"], flux_str)

    def test_dynamic_wait_three_buses_static_static(self, dynamic_wait_three_buses_static_static):
        compiler = QbloxCompiler()
        sequences = compiler.compile(dynamic_wait_three_buses_static_static)
        flux_str = """setup:
                                    wait_sync        4
                                    set_mrk          0
                                    upd_param        4

                    main:
                                    move             100, R0
                                    move             11, R1       
                                        
                    loop_0:
                                    move             0, R2         
                                    add              R0, 0, R3      
                                    nop                             
                                    sub              R2, R3, R4
                                    nop                                
                                    jlt              R4, 2147483648, @other_max_duration_0
                                    move             R3, R4         
                    after_other_max_duration_0:
                                    move             0, R5          
                                    nop                             
                                    sub              R4, R5, R6
                                    nop                                
                                    jlt              R6, 2147483648, @dynamic_sync_0
                                    jge              R6, 4294967293, @negative_one_two_three_0
                    after_dynamic_sync_0:
                                    wait             50             
                                    play             0, 1, 40       
                                    add              R0, 10, R0     
                                    loop             R1, @loop_0    
                                    set_mrk          0              
                                    upd_param        4              
                                    stop                            
                    dynamic_sync_0:
                                    jlt              R6, 1, @after_dynamic_sync_0
                                    jlt              R6, 4, @one_two_three_0
                                    jge              R6, 65535, @long_wait_sync_0
                                    wait             R6             
                                    jmp              @after_dynamic_sync_0
                    one_two_three_0:
                                    add              R6, 4, R6      
                                    nop                             
                                    wait             R6             
                                    jmp              @after_dynamic_sync_0
                    negative_one_two_three_0:
                                    wait             4              
                                    jmp              @after_dynamic_sync_0
                    long_wait_sync_0:
                                    wait             65535          
                                    sub              R6, 65535, R6    
                                    nop                          
                                    jge              R6, 65535, @long_wait_sync_0
                                    jmp              @dynamic_sync_0
                    other_max_duration_0:
                                    move             R2, R4         
                                    jmp              @after_other_max_duration_0"""
        assert is_q1asm_equal(sequences.sequences["flux"], flux_str)

    def test_measure_reset_calibration_and_mapping(self, measure_reset_calibrated_bus_mapping: QProgram, calibration_reset: Calibration):
        compiler = QbloxCompiler()

        bus_mapping = {"drive_bus": "drive_q0_bus", "readout_bus": "readout_q0_bus"}


        sequences, _ = compiler.compile(qprogram=measure_reset_calibrated_bus_mapping, bus_mapping=bus_mapping, calibration=calibration_reset)

        assert len(sequences) == 2
        assert "drive_q0_bus" in sequences
        assert "readout_q0_bus" in sequences

        drive_str = """
            setup:
                            set_latch_en     1, 4
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            latch_rst        4
                            wait             2000
                            wait             400
                            set_cond         1, 1, 0, 100
                            play             0, 1, 100
                            set_cond         0, 0, 0, 4
                            set_mrk          0
                            upd_param        4
                            stop
        """

        readout_str = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4

            main:
                play             0, 1, 4
                acquire_weighed  0, 0, 0, 1, 2000
                set_mrk          0              
                upd_param        4              
                stop                            
        """
        assert is_q1asm_equal(sequences["drive_q0_bus"], drive_str)
        assert is_q1asm_equal(sequences["readout_q0_bus"], readout_str)

    def test_clamp_duration_zero_is_clamped_to_minimum_with_warning(self, caplog):
        with caplog.at_level(logging.WARNING):
            result = QbloxCompiler._clamp_duration(0, label="wait")
        assert "wait duration 0 ns is below the Q1ASM minimum (4 ns), clamping to 4 ns." in caplog.text
        assert result == 4

    def test_clamp_duration_below_minimum_returns_4_with_warning(self, caplog):
        with caplog.at_level(logging.WARNING):
            result = QbloxCompiler._clamp_duration(2, label="wait")
        assert "wait duration 2 ns is below the Q1ASM minimum (4 ns), clamping to 4 ns." in caplog.text
        assert result == 4

    def test_clamp_duration_at_minimum_returns_unchanged(self):
        result = QbloxCompiler._clamp_duration(4, label="wait")
        assert result == 4

    def test_clamp_duration_above_minimum_returns_unchanged(self):
        result = QbloxCompiler._clamp_duration(100, label="wait")
        assert result == 100

    def test_parallel_loop_wait_start_below_minimum_is_clamped(self, caplog):
        drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
        qp = QProgram()
        duration = qp.variable(label="time", domain=Domain.Time)
        gain = qp.variable(label="gain", domain=Domain.Voltage)
        duration_loop = ForLoop(variable=duration, start=0, stop=100, step=10)
        gain_loop = ForLoop(variable=gain, start=0, stop=1, step=0.1)
        with qp.parallel(loops=[duration_loop, gain_loop]):
            qp.set_gain(bus="drive", gain=gain)
            qp.play(bus="drive", waveform=drag_pair)
            qp.wait(bus="drive", duration=duration)

        compiler = QbloxCompiler()
        with caplog.at_level(logging.WARNING):
            sequences, _ = compiler.compile(qprogram=qp)

        assert "Wait duration 0 ns is below the Q1ASM minimum (4 ns), clamping to 4 ns." in caplog.text
        # The compiler clamps its own copy: the caller's loops are unchanged
        assert duration_loop.start == 0
        assert gain_loop.start == 0

        expected = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4

            main:
                move             4, R0
                move             0, R1
                move             10, R2
            loop_0:
                set_awg_gain     R1, R1
                play             0, 1, 40
                wait             R0
                add              R0, 10, R0
                add              R1, 3276, R1
                loop             R2, @loop_0
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["drive"], expected)

    def test_parallel_loop_wait_stop_below_minimum_is_clamped(self, caplog):
        drag_pair = IQDrag(amplitude=1.0, duration=40, num_sigmas=4, drag_coefficient=1.2)
        qp = QProgram()
        duration = qp.variable(label="time", domain=Domain.Time)
        gain = qp.variable(label="gain", domain=Domain.Voltage)
        duration_loop = ForLoop(variable=duration, start=100, stop=0, step=-25)
        gain_loop = ForLoop(variable=gain, start=0, stop=1, step=0.1)
        with qp.parallel(loops=[duration_loop, gain_loop]):
            qp.set_gain(bus="drive", gain=gain)
            qp.play(bus="drive", waveform=drag_pair)
            qp.wait(bus="drive", duration=duration)

        compiler = QbloxCompiler()
        with caplog.at_level(logging.WARNING):
            sequences, _ = compiler.compile(qprogram=qp)

        assert "Wait duration 0 ns is below the Q1ASM minimum (4 ns), clamping to 4 ns." in caplog.text
        # The compiler clamps its own copy: the caller's loop is unchanged
        assert duration_loop.start == 100
        assert duration_loop.stop == 0

        expected = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4

            main:
                move             100, R0
                move             0, R1
                move             4, R2
            loop_0:
                set_awg_gain     R1, R1
                play             0, 1, 40
                wait             R0
                sub              R0, 32, R0
                add              R1, 3276, R1
                loop             R2, @loop_0
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["drive"], expected)

    def test_for_loop_wait_stop_below_minimum_is_clamped(self, caplog):
        qp = QProgram()
        duration = qp.variable(label="time", domain=Domain.Time)
        with qp.for_loop(variable=duration, start=100, stop=0, step=-25) as loop:
            qp.wait(bus="drive", duration=duration)

        compiler = QbloxCompiler()
        with caplog.at_level(logging.WARNING):
            sequences, _ = compiler.compile(qprogram=qp)

        assert "Wait duration 0 ns is below the Q1ASM minimum (4 ns), clamping to 4 ns." in caplog.text
        # The compiler clamps its own copy: the caller's loop is unchanged
        assert loop.start == 100
        assert loop.stop == 0

        expected = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4

            main:
                move             100, R0
                move             4, R1
            loop_0:
                wait             R0
                sub              R0, 32, R0
                loop             R1, @loop_0
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["drive"], expected)

    def test_set_phase_with_variable_uses_register(self):
        qp = QProgram()
        phase = qp.variable(label="phase", domain=Domain.Phase)
        with qp.for_loop(variable=phase, start=0, stop=0.5, step=0.1):
            qp.set_phase(bus="drive", phase=phase)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp)

        expected = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4

            main:
                move             0, R0
                move             6, R1
            loop_0:
                set_ph           R0
                add              R0, 15915494, R0
                loop             R1, @loop_0
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["drive"], expected)

    def test_wait_duration_zero_is_clamped_to_minimum(self, caplog):
        qp = QProgram()
        qp.wait(bus="drive", duration=0)
        compiler = QbloxCompiler()
        with caplog.at_level(logging.WARNING):
            sequences, _ = compiler.compile(qprogram=qp)
        assert "wait duration 0 ns is below the Q1ASM minimum (4 ns), clamping to 4 ns." in caplog.text
        expected = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4
            main:
                wait             4
                set_mrk          0              
                upd_param        4              
                stop
        """
        assert is_q1asm_equal(sequences["drive"], expected)

    def test_wait_duration_below_minimum_is_clamped(self, caplog):
        qp = QProgram()
        qp.wait(bus="drive", duration=2)
        compiler = QbloxCompiler()
        with caplog.at_level(logging.WARNING):
            sequences, _ = compiler.compile(qprogram=qp)
        assert "wait duration 2 ns is below the Q1ASM minimum (4 ns), clamping to 4 ns." in caplog.text
        # The compiler clamps its own copy: the caller's wait is unchanged
        assert qp.body.elements[0].duration == 2
        expected = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4
            main:
                wait             4
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["drive"]._program, expected)

    def test_wait_trigger_duration_zero_is_clamped_to_minimum(self, caplog):
        qp = QProgram()
        qp.wait_trigger(bus="drive", duration=0)
        compiler = QbloxCompiler()
        with caplog.at_level(logging.WARNING):
            sequences, _ = compiler.compile(qprogram=qp)
        assert "wait_trigger duration 0 ns is below the Q1ASM minimum (4 ns), clamping to 4 ns." in caplog.text
        # The compiler clamps its own copy: the caller's wait_trigger is unchanged
        assert qp.body.elements[0].duration == 0
        expected = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4
            main:
                wait_trigger     15, 4
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["drive"]._program, expected)

    def test_wait_trigger_duration_below_minimum_is_clamped(self, caplog):
        qp = QProgram()
        qp.wait_trigger(bus="drive", duration=2)
        compiler = QbloxCompiler()
        with caplog.at_level(logging.WARNING):
            sequences, _ = compiler.compile(qprogram=qp)
        assert "wait_trigger duration 2 ns is below the Q1ASM minimum (4 ns), clamping to 4 ns." in caplog.text
        expected = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4
            main:
                wait_trigger     15, 4
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["drive"]._program, expected)

    def test_wait_trigger_port_on_qblox_warns_and_is_ignored(self, caplog):
        """Passing a port on a Qblox bus is ignored: the wait always targets the external trigger
        address (EXT_TRIGGER_ADDRESS = 15), and a warning is emitted (see QHC-1593)."""
        qp = QProgram()
        qp.wait_trigger(bus="drive", duration=100, port=7)
        compiler = QbloxCompiler()
        with caplog.at_level(logging.WARNING):
            sequences, _ = compiler.compile(qprogram=qp)
        assert "wait_trigger port is ignored on Qblox buses" in caplog.text
        expected = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4
            main:
                wait_trigger     15, 100
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["drive"]._program, expected)

    def test_wait_trigger_without_port_on_qblox_does_not_warn(self, caplog):
        """Omitting the port (the expected usage on Qblox) must not emit the port warning."""
        qp = QProgram()
        qp.wait_trigger(bus="drive", duration=100)
        compiler = QbloxCompiler()
        with caplog.at_level(logging.WARNING):
            compiler.compile(qprogram=qp)
        assert "wait_trigger port is ignored on Qblox buses" not in caplog.text

    @staticmethod
    def _sync_groups_at_different_times(last_pulse_duration: int) -> QProgram:
        """Buses a and b are synced at 100 ns, c and d at 40 ns; then b and c are synced with no pulse in between."""
        qp = QProgram()
        with qp.average(10):
            qp.play(bus="a", waveform=Square(1.0, 100))
            qp.sync(["a", "b"])
            qp.play(bus="c", waveform=Square(1.0, 40))
            qp.sync(["c", "d"])
            qp.sync(["b", "c"])
            qp.play(bus="c", waveform=Square(1.0, last_pulse_duration))
            qp.sync(["b", "c"])
        return qp

    def test_sync_aligns_buses_synced_in_different_groups(self):
        """A sync must not be skipped when its buses were synced in different groups that ended at different times."""
        sequences, _ = QbloxCompiler().compile(qprogram=self._sync_groups_at_different_times(40))
        expected_c = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4
            main:
                move             10, R0
            avg_0:
                play             0, 1, 40
                wait             60
                play             0, 1, 40
                loop             R0, @avg_0
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["c"]._program, expected_c)

    def test_sync_groups_at_different_times_do_not_produce_short_wait(self):
        """With the skipped sync, c ended 2 ns before b and the next sync raised 'wait: duration must be >= 4'."""
        sequences, _ = QbloxCompiler().compile(qprogram=self._sync_groups_at_different_times(58))
        waits = re.findall(r"^\s*wait\s+(\d+)", repr(sequences["b"]._program), flags=re.MULTILINE)
        assert waits == ["158"]

    def test_wait_trigger_single_bus_with_pending_upd_param_skips_wait_sync(self):
        """A single-bus wait_trigger flushing a pending upd_param must not emit a wait_sync."""
        qp = QProgram()
        qp.set_frequency(bus="drive", frequency=1e6)
        qp.wait_trigger(bus="drive", duration=6)
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp)
        expected = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4
            main:
                set_freq         4000000
                upd_param        4
                wait_trigger     15, 6
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["drive"]._program, expected)

    def test_wait_trigger_single_bus_with_pending_upd_param_and_long_duration_skips_wait_sync(self):
        """A single-bus long wait_trigger flushing a pending upd_param must not emit a wait_sync."""
        qp = QProgram()
        qp.set_frequency(bus="drive", frequency=1e6)
        qp.wait_trigger(bus="drive", duration=70000)
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp)
        expected = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4
            main:
                set_freq         4000000
                upd_param        4
                wait_trigger     15, 65535
                wait             4465
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["drive"]._program, expected)

    def test_play_wait_time_zero_is_clamped_to_minimum(self, caplog):
        wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        qp = QProgram()
        qp.qblox.play(bus="drive", waveform=wf, wait_time=0)
        compiler = QbloxCompiler()
        with caplog.at_level(logging.WARNING):
            sequences, _ = compiler.compile(qprogram=qp)
        assert "play duration 0 ns is below the Q1ASM minimum (4 ns), clamping to 4 ns." in caplog.text
        expected = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4
            main:
                play             0, 1, 4
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["drive"], expected)

    def test_play_wait_time_below_minimum_is_clamped(self, caplog):
        wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        qp = QProgram()
        qp.qblox.play(bus="drive", waveform=wf, wait_time=2)
        compiler = QbloxCompiler()
        with caplog.at_level(logging.WARNING):
            sequences, _ = compiler.compile(qprogram=qp)
        assert "play duration 2 ns is below the Q1ASM minimum (4 ns), clamping to 4 ns." in caplog.text
        expected = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4
            main:
                play             0, 1, 4
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["drive"], expected)

    def test_get_conversion_instructions_none_returns_none(self):
        result = QbloxCompiler._get_qpysequence_conversion_instructions(None)
        assert result is None

    def test_get_conversion_instructions_known_operations(self):
        assert QbloxCompiler._get_qpysequence_conversion_instructions(SetFrequency("drive", 1e6)) is QPyInstructions.SetFrequencyHz
        assert QbloxCompiler._get_qpysequence_conversion_instructions(SetPhase("drive", 0.5)) is QPyInstructions.SetPhaseRad
        assert QbloxCompiler._get_qpysequence_conversion_instructions(SetGain("drive", 0.5)) is QPyInstructions.SetNormalisedGain
        assert QbloxCompiler._get_qpysequence_conversion_instructions(SetOffset("drive", 0.5)) is QPyInstructions.SetNormalisedOffs
        assert QbloxCompiler._get_qpysequence_conversion_instructions(Wait("drive", 100)) is None

    def test_get_conversion_instructions_unknown_raises_value_error(self):
        operation = ResetPhase("drive")
        with pytest.raises(ValueError, match="ResetPhase does not support variable sweep in a loop."):
            QbloxCompiler._get_qpysequence_conversion_instructions(operation)

    
    def test_variable_expression_one_gain(self, variable_expression_one_gain: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=variable_expression_one_gain)
        assert len(sequences) == 1
        assert "drive" in sequences

        drive_str = """
            setup:     
                            wait_sync        4              
                            set_mrk          0              
                            upd_param        4              

            main:
                            move             0, R0
                            move             3276, R1         
                            move             9, R2          
            loop_0:
                            add              R1, 3276, R3
                            nop
                            set_awg_gain     R3, R3
                            play             0, 1, 40  
                            sub              R1, 3276, R4
                            nop
                            set_awg_gain     R4, R4
                            play             0, 1, 40  
                            sub              R1, 3276, R5
                            nop
                            set_awg_gain     R5, R5
                            play             0, 1, 40     
                            sub              R0, 3276, R6
                            nop
                            sub              R6, R1, R7
                            nop
                            set_awg_gain     R7, R7
                            play             0, 1, 40
                            add              R1, 3276, R8
                            nop
                            set_awg_gain     R8, R8
                            play             0, 1, 40
                            move             3276, R9
                            nop
                            sub              R9, R1, R10
                            nop
                            set_awg_gain     R10, R10
                            play             0, 1, 40                   
                            move             0, R11         
                            nop                             
                            sub              R11, R1, R12   
                            nop                             
                            set_awg_gain     R12, R12
                            play             0, 1, 40 
                            add              R1, 3276, R13
                            nop
                            set_awg_gain     R13, R13
                            play             0, 1, 40 
                            sub              R1, 3276, R14
                            nop
                            set_awg_gain     R14, R14
                            play             0, 1, 40 
                            add              R1, 3276, R1   
                            loop             R2, @loop_0    
                            set_mrk          0              
                            upd_param        4              
                            stop                
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)


    def test_variable_expression_offset(self, variable_expression_offset: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=variable_expression_offset)
        assert len(sequences) == 1
        assert "drive" in sequences

        drive_str = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

        main:
                        move             0, R0          
                        move             3276, R1          
                        move             9, R2       
        loop_0:                          
                        add              R1, 3276, R3   
                        nop                             
                        set_awg_offs     R3, R3         
                        play             0, 1, 40                        
                        sub              R1, 3276, R4   
                        nop                             
                        set_awg_offs     R4, R4         
                        play             0, 1, 40                           
                        sub              R1, 3276, R5   
                        nop                             
                        set_awg_offs     R5, R5         
                        play             0, 1, 40              
                        sub              R0, 3276, R6   
                        nop                             
                        sub              R6, R1, R7     
                        nop                             
                        set_awg_offs     R7, R7         
                        play             0, 1, 40                                 
                        add              R1, 3276, R8   
                        nop                             
                        set_awg_offs     R8, R8         
                        play             0, 1, 40               
                        move             3276, R9       
                        nop                             
                        sub              R9, R1, R10    
                        nop                             
                        set_awg_offs     R10, R10       
                        play             0, 1, 40                  
                        move             0, R11         
                        nop                             
                        sub              R11, R1, R12   
                        nop                             
                        set_awg_offs     R12, R12       
                        play             0, 1, 40               
                        add              R1, 3276, R13  
                        nop                             
                        set_awg_offs     R13, R13       
                        play             0, 1, 40                          
                        sub              R1, 3276, R14  
                        nop                             
                        set_awg_offs     R14, R14       
                        play             0, 1, 40       
                        add              R1, 3276, R1   
                        loop             R2, @loop_0    
                        set_mrk          0              
                        upd_param        4              
                        stop                             
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_variable_expression_two_offset_raise_error_offseti_variable_expression(self, variable_expression_two_offset_offseti_variable_expression: QProgram):
        compiler = QbloxCompiler()
        with pytest.raises(NotImplementedError, match="Having a different offset for I and Q whilst using VariableExpressions is not supported."):
            _ = compiler.compile(qprogram=variable_expression_two_offset_offseti_variable_expression)

    def test_variable_expression_two_offset_raise_error_offsetq_variable_expression(self, variable_expression_two_offset_offsetq_variable_expression: QProgram):
        compiler = QbloxCompiler()
        with pytest.raises(NotImplementedError, match="Having a different offset for I and Q whilst using VariableExpressions is not supported."):
            _ = compiler.compile(qprogram=variable_expression_two_offset_offsetq_variable_expression)

    def test_variable_expression_two_gains(self, variable_expression_two_gains: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=variable_expression_two_gains)
        assert len(sequences) == 1
        assert "drive" in sequences

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4


            main:
                            move             0, R0
                            move             11, R1

            loop_0:
                            move             32767, R2  
                            move             11, R3
            loop_1:
                            add              R0, R2, R4
                            nop
                            set_awg_gain     R4, R4
                            play             0, 1, 40
                            sub              R0, R2, R5
                            nop
                            set_awg_gain     R5, R5
                            play             0, 1, 40
                            sub              R2, 3277, R2
                            loop             R3, @loop_1
                            add              R0, 3276, R0
                            loop             R1, @loop_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_descending_gain_sweep_step_matches_pre_qpysequence_1_0_rounding(self):
        """A descending sweep's step must be computed as if qililab still scaled+floor-divided the
        endpoints itself (like before the qpysequence 0.11 migration), not by truncating a single
        averaged physical-unit step -- the two disagree by up to 1 LSB and drift in opposite
        directions depending on sweep direction."""
        qp = QProgram()
        gain = qp.variable(label="gain", domain=Domain.Voltage)
        with qp.for_loop(variable=gain, start=1.0, stop=-1.0, step=-2 / 3):
            qp.set_gain(bus="drive", gain=gain)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp)

        drive_str = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4

            main:
                move             32767, R0
                move             4, R1
            loop_0:
                set_awg_gain     R0, R0
                sub              R0, 21845, R0
                loop             R1, @loop_0
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_descending_phase_sweep_step_matches_pre_qpysequence_1_0_rounding(self):
        """Same as the gain case, but for the phase domain, whose scale factor (1e9 / 2*pi) is
        irrational-derived -- exercises the float round-trip nudge needed to reproduce the exact
        pre-migration integer step without going through qpysequence's own scaling code."""
        qp = QProgram()
        phase = qp.variable(label="phase", domain=Domain.Phase)
        with qp.for_loop(variable=phase, start=2 * np.pi, stop=0.0, step=-2 * np.pi / 3):
            qp.set_phase(bus="drive", phase=phase)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp)

        drive_str = """
            setup:
                wait_sync        4
                set_mrk          0
                upd_param        4

            main:
                move             1000000000, R0
                move             4, R1
            loop_0:
                set_ph           R0
                sub              R0, 333333334, R0
                loop             R1, @loop_0
                set_mrk          0
                upd_param        4
                stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_crosstalk_compensation(self, crosstalk_qprogram: QProgram):

        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=crosstalk_qprogram, crosstalk=crosstalk)

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)
            
        flux1_str = """
        setup:
                wait_sync        4              
                set_mrk          0              
                upd_param        4              

        main:
                move             0, R0         
                move             0, R1          
                move             11, R2          
        loop_0:
                set_awg_offs     R0, R0
                upd_param        10
                set_awg_gain     819, 819
                play             0, 1, 50
                wait             54             
                add              R0, 327, R0    
                add              R1, 163, R1    
                loop             R2, @loop_0    
                set_mrk          0              
                upd_param        4              
                stop
        """
        flux2_str = """
        setup:
                wait_sync        4              
                set_mrk          0              
                upd_param        4              

        main:
                move             0, R0         
                move             0, R1          
                move             11, R2          
        loop_0:
                set_awg_offs     R1, R1
                upd_param        10
                set_awg_gain     1638, 1638
                play             0, 1, 50
                wait             54             
                add              R0, 327, R0    
                add              R1, 163, R1    
                loop             R2, @loop_0    
                set_mrk          0              
                upd_param        4              
                stop
        """
        drive_str = """
        setup:
                wait_sync        4              
                set_mrk          0              
                upd_param        4              

        main:
                move             0, R0         
                move             0, R1          
                move             11, R2          
        loop_0:
                wait             10             
                play             0, 0, 50       
                wait             54             
                add              R0, 327, R0  
                add              R1, 163, R1    
                loop             R2, @loop_0    
                set_mrk          0              
                upd_param        4              
                stop
        """
        readout_str = """
        setup:
                wait_sync        4              
                set_mrk          0              
                upd_param        4    

                move             0, R0          
        main:
                move             0, R1          
                move             0, R2         
                move             0, R3          
                move             11, R4          
        loop_0:
                wait             60             
                play             0, 0, 4        
                acquire_weighed  0, R1, R0, R0, 50
                add              R1, 1, R1      
                add              R2, 327, R2    
                add              R3, 163, R3    
                loop             R4, @loop_0    
                set_mrk          0              
                upd_param        4              
                stop
        """

        assert is_q1asm_equal(sequences["flux1"], flux1_str)
        assert is_q1asm_equal(sequences["flux2"], flux2_str)
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_non_linear_crosstalk_compensation(self, non_linear_crosstalk_qprogram: QProgram):

        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)
        non_linear_crosstalk = NonLinearCrosstalkMatrix.from_linear(crosstalk)
        non_linear_crosstalk.set_non_linear_params("flux2", "flux1", beta_c=0.8, amplitude=0.5)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=non_linear_crosstalk_qprogram, crosstalk=non_linear_crosstalk)

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        flux1_str = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

        main:
                        set_awg_offs     0, 0
                        upd_param        10
                        set_awg_gain     11374, 11374
                        play             0, 1, 50
                        wait             54
                        set_awg_offs     11374, 11374
                        upd_param        10
                        set_awg_gain     2668, 2668
                        play             0, 1, 50
                        wait             54             
                        set_mrk          0              
                        upd_param        4              
                        stop                                       
        """
        flux2_str = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

        main:
                        set_awg_offs     0, 0
                        upd_param        10
                        set_awg_gain     17832, 17832
                        play             0, 1, 50
                        wait             54
                        set_awg_offs     17832, 17832
                        upd_param        10
                        set_awg_gain     421, 421
                        play             0, 1, 50
                        wait             54             
                        set_mrk          0              
                        upd_param        4              
                        stop                         
        """
        drive_str = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

        main:
                        wait             10             
                        play             0, 0, 50       
                        wait             64             
                        play             0, 0, 50       
                        wait             54             
                        set_mrk          0              
                        upd_param        4              
                        stop                               
        """
        readout_str = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

        main:
                        wait             60             
                        play             0, 0, 4        
                        acquire_weighed  0, 0, 0, 0, 50 
                        wait             60             
                        play             0, 0, 4        
                        acquire_weighed  0, 1, 0, 0, 50 
                        set_mrk          0              
                        upd_param        4              
                        stop                            
        """

        assert is_q1asm_equal(sequences["flux1"], flux1_str)
        assert is_q1asm_equal(sequences["flux2"], flux2_str)
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_non_linear_crosstalk_compensation_inner_non_flux_loop(
        self, non_linear_crosstalk_qprogram_inner_non_flux_loop: QProgram
    ):

        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)
        non_linear_crosstalk = NonLinearCrosstalkMatrix.from_linear(crosstalk)
        non_linear_crosstalk.set_non_linear_params("flux2", "flux1", beta_c=0.8, amplitude=0.5)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(
            qprogram=non_linear_crosstalk_qprogram_inner_non_flux_loop, crosstalk=non_linear_crosstalk
        )

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        flux1_str = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

        main:
                        move             400, R0        
                        move             11, R1         
        loop_0:
                        set_awg_offs     0, 0           
                        set_awg_gain     11374, 11374   
                        play             0, 1, 50       
                        wait             64             
                        add              R0, 40, R0     
                        loop             R1, @loop_0    
                        move             400, R2        
                        move             11, R3         
        loop_1:
                        set_awg_offs     1638, 1638     
                        set_awg_gain     11374, 11374   
                        play             0, 1, 50       
                        wait             64             
                        add              R2, 40, R2     
                        loop             R3, @loop_1    
                        set_mrk          0              
                        upd_param        4              
                        stop                    
        """
        flux2_str = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

        main:
                        move             400, R0        
                        move             11, R1         
        loop_0:
                        set_awg_offs     0, 0           
                        set_awg_gain     17832, 17832   
                        play             0, 1, 50       
                        wait             64             
                        add              R0, 40, R0     
                        loop             R1, @loop_0    
                        move             400, R2        
                        move             11, R3         
        loop_1:
                        set_awg_offs     3276, 3276 
                        set_awg_gain     17832, 17832   
                        play             0, 1, 50       
                        wait             64             
                        add              R2, 40, R2     
                        loop             R3, @loop_1    
                        set_mrk          0              
                        upd_param        4              
                        stop          
        """
        drive_str = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

        main:
                        move             400, R0        
                        move             11, R1         
        loop_0:
                        set_freq         R0
                        upd_param        10
                        play             0, 0, 50
                        wait             54
                        add              R0, 40, R0
                        loop             R1, @loop_0
                        move             400, R2
                        move             11, R3
        loop_1:
                        set_freq         R2
                        upd_param        10
                        play             0, 0, 50
                        wait             54             
                        add              R2, 40, R2     
                        loop             R3, @loop_1    
                        set_mrk          0              
                        upd_param        4              
                        stop         
        """
        readout_str = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

                        move             0, R0          
                        move             0, R1          
        main:
                        move             0, R2          
                        move             400, R3        
                        move             11, R4         
        loop_0:
                        wait             60             
                        play             0, 0, 4        
                        acquire_weighed  0, R2, R0, R0, 50
                        add              R2, 1, R2      
                        add              R3, 40, R3     
                        loop             R4, @loop_0    
                        move             400, R5        
                        move             11, R6         
        loop_1:
                        wait             60             
                        play             0, 0, 4        
                        acquire_weighed  1, R1, R0, R0, 50
                        add              R1, 1, R1      
                        add              R5, 40, R5     
                        loop             R6, @loop_1    
                        set_mrk          0              
                        upd_param        4              
                        stop                    
        """

        assert is_q1asm_equal(sequences["flux1"], flux1_str)
        assert is_q1asm_equal(sequences["flux2"], flux2_str)
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_non_linear_crosstalk_compensation_gain(self, non_linear_crosstalk_qprogram_gain: QProgram):

        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)
        non_linear_crosstalk = NonLinearCrosstalkMatrix.from_linear(crosstalk)
        non_linear_crosstalk.set_non_linear_params("flux2", "flux1", beta_c=0.8, amplitude=0.5)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=non_linear_crosstalk_qprogram_gain, crosstalk=non_linear_crosstalk)

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        flux1_str = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

        main:
                        set_awg_offs     8430, 8430
                        upd_param        10
                        set_awg_gain     4570, 4570
                        play             0, 1, 50
                        wait             54
                        set_awg_offs     8430, 8430
                        upd_param        10
                        set_awg_gain     4570, 4570
                        play             0, 1, 50
                        wait             54             
                        set_mrk          0              
                        upd_param        4              
                        stop                     
        """
        flux2_str = """
        setup:
                wait_sync        4              
                set_mrk          0              
                upd_param        4              

        main:
                set_awg_offs     14403, 14403
                upd_param        10
                set_awg_gain     4225, 4225
                play             0, 1, 50
                wait             54
                set_awg_offs     14403, 14403
                upd_param        10
                set_awg_gain     4225, 4225
                play             0, 1, 50
                wait             54             
                set_mrk          0              
                upd_param        4              
                stop                   
        """
        drive_str = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

        main:
                        wait             10             
                        play             0, 0, 50       
                        wait             64             
                        play             0, 0, 50       
                        wait             54             
                        set_mrk          0              
                        upd_param        4              
                        stop                            
        """
        readout_str = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

        main:
                        wait             60             
                        play             0, 0, 4        
                        acquire_weighed  0, 0, 0, 0, 50 
                        wait             60             
                        play             0, 0, 4        
                        acquire_weighed  0, 1, 0, 0, 50 
                        set_mrk          0              
                        upd_param        4              
                        stop                            
        """

        assert is_q1asm_equal(sequences["flux1"], flux1_str)
        assert is_q1asm_equal(sequences["flux2"], flux2_str)
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_non_linear_crosstalk_compensation_parallel(self, non_linear_crosstalk_qprogram_parallel: QProgram):

        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)
        non_linear_crosstalk = NonLinearCrosstalkMatrix.from_linear(crosstalk)
        non_linear_crosstalk.set_non_linear_params("flux2", "flux1", beta_c=0.8, amplitude=0.5)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=non_linear_crosstalk_qprogram_parallel, crosstalk=non_linear_crosstalk)

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        flux1_str = """
        setup:
                    wait_sync        4              
                    set_mrk          0              
                    upd_param        4              

        main:
                    set_awg_gain     0, 0           
                    set_awg_offs     0, 0           
                    play             0, 1, 50       
                    set_awg_gain     2724, 2724     
                    set_awg_offs     0, 0           
                    play             0, 1, 50       
                    set_awg_offs     1638, 1638
                    upd_param        10
                    set_awg_offs     11374, 11374
                    upd_param        10
                    set_mrk          0
                    upd_param        4
                    stop
        """
        flux2_str = """
        setup:
                    wait_sync        4
                    set_mrk          0
                    upd_param        4

        main:
                    set_awg_gain     0, 0
                    set_awg_offs     0, 0
                    play             0, 1, 50
                    set_awg_gain     4957, 4957
                    set_awg_offs     0, 0
                    play             0, 1, 50
                    set_awg_offs     3276, 3276
                    upd_param        10
                    set_awg_offs     17832, 17832
                    upd_param        10
                    set_mrk          0
                    upd_param        4
                    stop
        """

        assert is_q1asm_equal(sequences["flux1"], flux1_str)
        assert is_q1asm_equal(sequences["flux2"], flux2_str)

    def test_non_linear_crosstalk_compensation_double_offset_loop(
        self, non_linear_crosstalk_qprogram_double_loop: QProgram
    ):

        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)
        non_linear_crosstalk = NonLinearCrosstalkMatrix.from_linear(crosstalk)
        non_linear_crosstalk.set_non_linear_params("flux2", "flux1", beta_c=0.8, amplitude=0.5)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(
            qprogram=non_linear_crosstalk_qprogram_double_loop, crosstalk=non_linear_crosstalk
        )

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        flux1_str = """
        setup:
                    wait_sync        4              
                    set_mrk          0              
                    upd_param        4              

        main:
                    set_awg_offs     1638, 1638     
                    set_awg_gain     11374, 11374   
                    play             0, 1, 50       
                    set_awg_offs     0, 0           
                    set_awg_gain     11374, 11374   
                    play             0, 1, 50       
                    set_awg_offs     13012, 13012   
                    set_awg_gain     2668, 2668     
                    play             0, 1, 50       
                    set_awg_offs     11374, 11374   
                    set_awg_gain     2668, 2668     
                    play             0, 1, 50       
                    set_mrk          0              
                    upd_param        4              
                    stop        
        """
        flux2_str = """
        setup:
                    wait_sync        4              
                    set_mrk          0              
                    upd_param        4              

        main:
                    set_awg_offs     3276, 3276    
                    set_awg_gain     17832, 17832   
                    play             0, 1, 50       
                    set_awg_offs     0, 0           
                    set_awg_gain     17832, 17832   
                    play             0, 1, 50       
                    set_awg_offs     21109, 21109  
                    set_awg_gain     421, 421       
                    play             0, 1, 50       
                    set_awg_offs     17832, 17832   
                    set_awg_gain     421, 421       
                    play             0, 1, 50       
                    set_mrk          0              
                    upd_param        4              
                    stop        
        """

        assert is_q1asm_equal(sequences["flux1"], flux1_str)
        assert is_q1asm_equal(sequences["flux2"], flux2_str)
        
    def test_non_linear_crosstalk_compensation_double_gain_loop(
        self, non_linear_crosstalk_qprogram_double_gain_loop: QProgram
    ):

        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)
        non_linear_crosstalk = NonLinearCrosstalkMatrix.from_linear(crosstalk)
        non_linear_crosstalk.set_non_linear_params("flux2", "flux1", beta_c=0.8, amplitude=0.5)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(
            qprogram=non_linear_crosstalk_qprogram_double_gain_loop, crosstalk=non_linear_crosstalk
        )

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        flux1_str = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

        main:
                        set_awg_gain     0, 0           
                        set_awg_offs     0, 0           
                        play             0, 1, 50       
                        set_awg_gain     0, 0           
                        set_awg_offs     0, 0           
                        play             0, 1, 50       
                        set_awg_gain     2724, 2724     
                        set_awg_offs     0, 0           
                        play             0, 1, 50       
                        set_awg_gain     2724, 2724     
                        set_awg_offs     0, 0           
                        play             0, 1, 50       
                        set_mrk          0              
                        upd_param        4              
                        stop        
        """
        flux2_str = """
        setup:
                    wait_sync        4              
                    set_mrk          0              
                    upd_param        4              

        main:
                    set_awg_gain     0, 0           
                    set_awg_offs     0, 0           
                    play             0, 1, 50       
                    set_awg_gain     0, 0           
                    set_awg_offs     0, 0           
                    play             0, 1, 50       
                    set_awg_gain     4957, 4957     
                    set_awg_offs     0, 0           
                    play             0, 1, 50       
                    set_awg_gain     4957, 4957     
                    set_awg_offs     0, 0           
                    play             0, 1, 50       
                    set_mrk          0              
                    upd_param        4              
                    stop
        """

        assert is_q1asm_equal(sequences["flux1"], flux1_str)
        assert is_q1asm_equal(sequences["flux2"], flux2_str)
        
    def test_crosstalk_compensation_gain_loop(self, crosstalk_qprogram_gain_loop: QProgram):

        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)
        qblox_buses = ["flux1", "flux2", "drive", "readout"]

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=crosstalk_qprogram_gain_loop, crosstalk=crosstalk, qblox_buses=qblox_buses)

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)
            
        flux1_str = """
        setup:
                wait_sync        4              
                set_mrk          0              
                upd_param        4              

        main:
                move             0, R0         
                move             0, R1          
                move             11, R2          
        loop_0:
                set_awg_offs     1638, 1638
                upd_param        10
                set_awg_gain     R0, R0
                play             0, 1, 50
                wait             54             
                add              R0, 163, R0    
                add              R1, 327, R1    
                loop             R2, @loop_0    
                set_mrk          0              
                upd_param        4              
                stop
        """
        flux2_str = """
        setup:
                wait_sync        4              
                set_mrk          0              
                upd_param        4              

        main:
                move             0, R0         
                move             0, R1          
                move             11, R2          
        loop_0:
                set_awg_offs     819, 819
                upd_param        10
                set_awg_gain     R1, R1
                play             0, 1, 50
                wait             54             
                add              R0, 163, R0   
                add              R1, 327, R1   
                loop             R2, @loop_0    
                set_mrk          0              
                upd_param        4              
                stop
        """
        drive_str = """
        setup:
                wait_sync        4              
                set_mrk          0              
                upd_param        4              

        main:
                move             0, R0         
                move             0, R1          
                move             11, R2          
        loop_0:
                wait             10             
                play             0, 0, 50       
                wait             54             
                add              R0, 163, R0    
                add              R1, 327, R1    
                loop             R2, @loop_0    
                set_mrk          0              
                upd_param        4              
                stop
        """
        readout_str = """
        setup:
                wait_sync        4              
                set_mrk          0              
                upd_param        4      

                move             0, R0
        main:
                move             0, R1          
                move             0, R2         
                move             0, R3          
                move             11, R4          
        loop_0:
                wait             60             
                play             0, 0, 4        
                acquire_weighed  0, R1, R0, R0, 50
                add              R1, 1, R1      
                add              R2, 163, R2    
                add              R3, 327, R3    
                loop             R4, @loop_0    
                set_mrk          0              
                upd_param        4              
                stop
        """

        assert is_q1asm_equal(sequences["flux1"], flux1_str)
        assert is_q1asm_equal(sequences["flux2"], flux2_str)
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_crosstalk_compensation_plays(self, crosstalk_qprogram_plays: QProgram):

        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)

        compiler = QbloxCompiler()
        compiled_qblox = compiler.compile(qprogram=crosstalk_qprogram_plays, crosstalk=crosstalk)

        for bus in compiled_qblox.sequences:
            assert isinstance(compiled_qblox.sequences[bus], QPy.Sequence)
            
        flux1_str = """
        setup:
                wait_sync        4              
                set_mrk          0              
                upd_param        4              

        main:
                play             0, 1, 50       
                play             2, 1, 50       
                play             3, 1, 50       
                wait             10             
                play             4, 1, 50       
                set_mrk          0              
                upd_param        4              
                stop
        """
        flux2_str = """
        setup:
                wait_sync        4              
                set_mrk          0              
                upd_param        4              

        main:
                play             0, 1, 50       
                play             2, 1, 50       
                play             3, 1, 50       
                wait             10             
                play             4, 1, 50       
                set_mrk          0              
                upd_param        4              
                stop  
        """
        
        # 1st 2 plays being Square
        assert isinstance(compiled_qblox.qprogram.body.elements[0].waveform, Square)
        assert compiled_qblox.qprogram.body.elements[0].bus == "flux2"
        assert isinstance(compiled_qblox.qprogram.body.elements[1].waveform, Square)
        assert compiled_qblox.qprogram.body.elements[1].bus == "flux1"
        
        # 2nd 2 plays being FlatTop
        assert isinstance(compiled_qblox.qprogram.body.elements[2].waveform, FlatTop)
        assert compiled_qblox.qprogram.body.elements[2].bus == "flux2"
        assert isinstance(compiled_qblox.qprogram.body.elements[3].waveform, FlatTop)
        assert compiled_qblox.qprogram.body.elements[3].bus == "flux1"
        
        # 3rd 2 plays being ARbitrary
        assert isinstance(compiled_qblox.qprogram.body.elements[4].waveform, Arbitrary)
        assert compiled_qblox.qprogram.body.elements[4].bus == "flux2"
        assert isinstance(compiled_qblox.qprogram.body.elements[5].waveform, Arbitrary)
        assert compiled_qblox.qprogram.body.elements[5].bus == "flux1"
        
        # Last 2 plays being Arbitrary (FlatTop + Square)
        assert isinstance(compiled_qblox.qprogram.body.elements[8].waveform, Arbitrary)
        assert compiled_qblox.qprogram.body.elements[8].bus == "flux1"
        assert isinstance(compiled_qblox.qprogram.body.elements[9].waveform, Arbitrary)
        assert compiled_qblox.qprogram.body.elements[9].bus == "flux2"

        assert is_q1asm_equal(compiled_qblox.sequences["flux1"], flux1_str)
        assert is_q1asm_equal(compiled_qblox.sequences["flux2"], flux2_str)
        
    def test_crosstalk_compensation_parallel(self, crosstalk_qprogram_parallel: QProgram):

        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=crosstalk_qprogram_parallel, crosstalk=crosstalk)

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)
            
        flux1_str = """
        setup:
                wait_sync        4
                set_mrk          0
                upd_param        4

        main:
                move             1638, R0
                move             3276, R1
                move             11, R2
        loop_0:
                set_awg_gain     R0, R0
                play             0, 1, 50
                add              R0, 163, R0
                sub              R1, 164, R1
                loop             R2, @loop_0
                move             1638, R3
                move             3276, R4
                move             11, R5
        loop_1:
                set_awg_offs     R3, R3
                upd_param        10
                add              R3, 163, R3
                sub              R4, 164, R4
                loop             R5, @loop_1
                set_mrk          0
                upd_param        4
                stop
        """
        flux2_str = """
        setup:
                wait_sync        4
                set_mrk          0
                upd_param        4

        main:
                move             1638, R0
                move             3276, R1
                move             11, R2
        loop_0:
                set_awg_gain     R1, R1
                play             0, 1, 50
                add              R0, 163, R0
                sub              R1, 164, R1
                loop             R2, @loop_0
                move             1638, R3
                move             3276, R4
                move             11, R5
        loop_1:
                set_awg_offs     R4, R4
                upd_param        10
                add              R3, 163, R3
                sub              R4, 164, R4
                loop             R5, @loop_1
                set_mrk          0
                upd_param        4
                stop
        """

        assert is_q1asm_equal(sequences["flux1"], flux1_str)
        assert is_q1asm_equal(sequences["flux2"], flux2_str)

    def test_crosstalk_compensation_double_loop_gain(self, crosstalk_qprogram_double_gain_loop: QProgram):
        """Test to create double loop qprogram with crosstalk. 
        """
        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)

        compiler_gain = QbloxCompiler()
        sequences, _ = compiler_gain.compile(qprogram=crosstalk_qprogram_double_gain_loop, crosstalk=crosstalk)

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

        flux1_gain = """
        setup:
                wait_sync        4              
                set_mrk          0              
                upd_param        4              

        main:
                move             0, R0          
                move             0, R1          
                move             11, R2         
        loop_0:
                move             1638, R3       
                move             3276, R4       
                move             11, R5         
        loop_1:
                add              R0, R3, R6
                nop
                set_awg_gain     R6, R6
                play             0, 1, 50
                sub              R3, 164, R3
                sub              R4, 328, R4
                loop             R5, @loop_1
                add              R0, 327, R0
                add              R1, 163, R1
                loop             R2, @loop_0
                set_mrk          0
                upd_param        4
                stop
        """
        flux2_gain = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

        main:
                        move             0, R0          
                        move             0, R1          
                        move             11, R2         
        loop_0:
                        move             1638, R3       
                        move             3276, R4       
                        move             11, R5         
        loop_1:
                        add              R4, R1, R6
                        nop
                        set_awg_gain     R6, R6
                        play             0, 1, 50
                        sub              R3, 164, R3
                        sub              R4, 328, R4
                        loop             R5, @loop_1
                        add              R0, 327, R0
                        add              R1, 163, R1
                        loop             R2, @loop_0
                        set_mrk          0
                        upd_param        4
                        stop
        """

        assert is_q1asm_equal(sequences["flux1"], flux1_gain)
        assert is_q1asm_equal(sequences["flux2"], flux2_gain)

    def test_crosstalk_compensation_double_loop_offset(self, crosstalk_qprogram_double_offset_loop: QProgram):
        """Test to create double loop qprogram with crosstalk. 
        """
        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)

        compiler_offset = QbloxCompiler()
        sequences, _ = compiler_offset.compile(qprogram=crosstalk_qprogram_double_offset_loop, crosstalk=crosstalk)

        flux1_offset = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

        main:
                        move             0, R0          
                        move             0, R1          
                        move             11, R2         
        loop_0:
                        move             1638, R3       
                        move             3276, R4       
                        move             11, R5         
        loop_1:
                        add              R0, R3, R6
                        nop
                        set_awg_offs     R6, R6
                        play             0, 1, 50
                        sub              R3, 164, R3
                        sub              R4, 328, R4
                        loop             R5, @loop_1
                        add              R0, 327, R0
                        add              R1, 163, R1
                        loop             R2, @loop_0
                        set_mrk          0
                        upd_param        4
                        stop
        """
        flux2_offset = """
        setup:
                        wait_sync        4              
                        set_mrk          0              
                        upd_param        4              

        main:
                        move             0, R0          
                        move             0, R1          
                        move             11, R2         
        loop_0:
                        move             1638, R3       
                        move             3276, R4       
                        move             11, R5         
        loop_1:
                        add              R4, R1, R6
                        nop
                        set_awg_offs     R6, R6
                        play             0, 1, 50
                        sub              R3, 164, R3
                        sub              R4, 328, R4
                        loop             R5, @loop_1
                        add              R0, 327, R0
                        add              R1, 163, R1
                        loop             R2, @loop_0
                        set_mrk          0
                        upd_param        4
                        stop
        """

        assert is_q1asm_equal(sequences["flux1"], flux1_offset)
        assert is_q1asm_equal(sequences["flux2"], flux2_offset)

    def test_crosstalk_compensation_through_calibration(self, crosstalk_qprogram: QProgram, calibration_crosstalk: Calibration):

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=crosstalk_qprogram, calibration=calibration_crosstalk)

        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

    def test_crosstalk_compensation_uses_ac_matrix(self, crosstalk_qprogram: QProgram):
        """The Qblox (fast-flux / QCM) compiler must use the AC crosstalk matrix when it is set."""
        ac_array = np.linalg.inv([[1, 0.3], [0.3, 1]])
        ac_crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], ac_array)
        # A different DC matrix that must be ignored by the Qblox compiler.
        dc_crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], np.linalg.inv([[1, 0.5], [0.5, 1]]))

        calibration = Calibration()
        calibration.crosstalk_matrix = dc_crosstalk
        calibration.crosstalk_matrix_ac = ac_crosstalk

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=crosstalk_qprogram, calibration=calibration)

        # The AC matrix must be the one applied, not the DC one.
        ac_sequences, _ = QbloxCompiler().compile(qprogram=crosstalk_qprogram, crosstalk=ac_crosstalk)
        dc_sequences, _ = QbloxCompiler().compile(qprogram=crosstalk_qprogram, crosstalk=dc_crosstalk)
        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)
            assert is_q1asm_equal(sequences[bus], ac_sequences[bus])
            if bus in ("flux1", "flux2"):
                assert not is_q1asm_equal(sequences[bus], dc_sequences[bus])

    def test_crosstalk_compensation_ac_matrix_overrides_explicit_crosstalk(self, crosstalk_qprogram: QProgram):
        """A calibration AC matrix takes precedence over an explicit `crosstalk` argument (e.g. platform-level)."""
        ac_crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], np.linalg.inv([[1, 0.3], [0.3, 1]]))
        # An explicit crosstalk (as `platform.compile_qprogram` forwards `self.crosstalk`) that must NOT win.
        explicit_crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], np.linalg.inv([[1, 0.5], [0.5, 1]]))

        calibration = Calibration()
        calibration.crosstalk_matrix_ac = ac_crosstalk

        sequences, _ = QbloxCompiler().compile(
            qprogram=crosstalk_qprogram, calibration=calibration, crosstalk=explicit_crosstalk
        )

        # The AC matrix must be the one applied, not the explicit one.
        ac_sequences, _ = QbloxCompiler().compile(qprogram=crosstalk_qprogram, crosstalk=ac_crosstalk)
        explicit_sequences, _ = QbloxCompiler().compile(qprogram=crosstalk_qprogram, crosstalk=explicit_crosstalk)
        for bus in sequences:
            assert is_q1asm_equal(sequences[bus], ac_sequences[bus])
            if bus in ("flux1", "flux2"):
                assert not is_q1asm_equal(sequences[bus], explicit_sequences[bus])

    def test_crosstalk_compensation_falls_back_to_dc_with_warning(
        self, caplog, crosstalk_qprogram: QProgram, calibration_crosstalk: Calibration
    ):
        """When no AC matrix is set, the Qblox compiler falls back to the DC matrix and warns."""
        assert calibration_crosstalk.crosstalk_matrix_ac is None

        compiler = QbloxCompiler()
        with caplog.at_level(logging.WARNING):
            sequences, _ = compiler.compile(qprogram=crosstalk_qprogram, calibration=calibration_crosstalk)

        assert "Define `crosstalk_matrix_ac`" in caplog.text
        for bus in sequences:
            assert isinstance(sequences[bus], QPy.Sequence)

    def test_crosstalk_compensation_ac_no_warning(self, caplog, crosstalk_qprogram: QProgram):
        """No warning is emitted when the AC matrix is present."""
        ac_crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], np.linalg.inv([[1, 0.3], [0.3, 1]]))
        calibration = Calibration()
        calibration.crosstalk_matrix_ac = ac_crosstalk

        compiler = QbloxCompiler()
        with caplog.at_level(logging.WARNING):
            compiler.compile(qprogram=crosstalk_qprogram, calibration=calibration)

        assert "Define `crosstalk_matrix_ac`" not in caplog.text

    def test_crosstalk_compensation_plays_raise_errors(self):
        """Test the different errors that might rise by using incorrectly the crosstalk play structure."""

        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)

        # Raise error every time there is an element mismatch in the plays (e.g. wait_time)
        qp = QProgram()
        square_wf = Square(amplitude=0.1, duration=50)
        qp.qblox.play(bus="flux1", waveform=square_wf, wait_time=10)
        qp.qblox.play(bus="flux2", waveform=square_wf, wait_time=20)
        
        compiler = QbloxCompiler()
        with pytest.raises(ValueError, match="Play elements must be the same for the same play pulse."):
            compiler.compile(qprogram=qp, crosstalk=crosstalk)

        # Raise error for any pulses of different durations
        qp = QProgram()
        square_wf = Square(amplitude=0.1, duration=50)
        square_wf_wrong = Square(amplitude=0.1, duration=500)
        qp.play(bus="flux1", waveform=square_wf)
        qp.play(bus="flux2", waveform=square_wf_wrong)
        
        compiler = QbloxCompiler()
        with pytest.raises(ValueError, match="could not be broadcast together"):
            compiler.compile(qprogram=qp, crosstalk=crosstalk)

        # Raise error for FlatTop pulses with different elements (duration, smooth_duration or buffer)
        qp = QProgram()
        flattop_wf = FlatTop(amplitude=0.1, duration=49, smooth_duration=10)
        flattop_wf_wrong  = FlatTop(amplitude=0.1, duration=49, smooth_duration=20)
        qp.play(bus="flux1", waveform=flattop_wf)
        qp.play(bus="flux2", waveform=flattop_wf_wrong)
        
        compiler = QbloxCompiler()
        with pytest.raises(ValueError, match="FlatTop parameters must be the same for all compensated pulses."):
            compiler.compile(qprogram=qp, crosstalk=crosstalk)

        # Raise error for Arbitrary pulse with of one single point.
        qp = QProgram()
        arbitrary = Arbitrary(samples=1)
        qp.play(bus="flux1", waveform=arbitrary)
        
        compiler = QbloxCompiler()
        with pytest.raises(ValueError, match="Arbitrary samples must be an array."):
            compiler.compile(qprogram=qp, crosstalk=crosstalk)

    def test_crosstalk_compensation_wrong_for_loops_raise_errors(self):
        """Test the error that raises when the for loop parameter are incorrectly introduced."""

        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)

        qp = QProgram()
        offset = qp.variable(label="offset", domain=Domain.Voltage)
        # This for loop is empty as the steps point to the wrong direction
        with qp.for_loop(variable=offset, start=0, stop=0.1, step=-0.01):
            qp.set_offset(bus="flux1", offset_path0=offset)
            qp.wait(bus="flux1", duration=10)
            qp.wait(bus="flux2", duration=10)
        
        compiler = QbloxCompiler()
        with pytest.raises(ValueError, match="Parameters of the ForLoop not assigned correctly. Please check start, stop and step values."):
            compiler.compile(qprogram=qp, crosstalk=crosstalk)

    def test_crosstalk_compensation_measure_reset_raise_errors(self):
        """Test the error that raises when the for loop parameter are incorrectly introduced."""

        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)

        qp = QProgram()
        square_wf = IQPair(Square(amplitude=0.1, duration=50), Square(amplitude=0.1, duration=50))
        weights_wf = IQPair(Square(amplitude=1, duration=50), Square(amplitude=1, duration=50))
        # This for loop is empty as the steps point to the wrong direction
        qp.qblox.measure_reset(
            bus="flux1",
            waveform=square_wf,
            weights=weights_wf,
            control_bus="flux2",
            reset_pulse=square_wf,
            trigger_address=1,
        )
        
        compiler = QbloxCompiler()
        with pytest.raises(TypeError, match=re.escape("qprogram.measure_reset() cannot be used in conjunction with crosstalk compensation.")):
            compiler.compile(qprogram=qp, crosstalk=crosstalk)

    def test_bus_distortions_applied_at_compile_time(self):
        """Test that `bus_distortions` passed to `QbloxCompiler.compile` are baked into the compiled waveforms."""
        distortion = ExponentialCorrection(tau_exponential=1.0, amp=0.5)

        drive_wf = Square(amplitude=1.0, duration=100)
        readout_wf = IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100))

        qp = QProgram()
        qp.play(bus="drive", waveform=drive_wf)
        qp.play(bus="readout", waveform=readout_wf)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp, bus_distortions={"drive": [distortion]})

        # The distorted bus stores the filtered envelope, not the original square pulse.
        drive_waveform = sequences["drive"]._waveforms._waveforms[0]
        expected = distortion.apply(drive_wf.envelope())
        np.testing.assert_allclose(drive_waveform.data, expected)
        assert not np.allclose(drive_waveform.data, drive_wf.envelope())

        # A bus not present in `bus_distortions` is compiled untouched.
        readout_waveform_i = sequences["readout"]._waveforms._waveforms[0]
        np.testing.assert_allclose(readout_waveform_i.data, readout_wf.get_I().envelope())

    def test_bus_distortions_measure_reset_control_bus_raises_at_compile_time(self):
        """Test that distortions on a MeasureReset's control_bus raise NotImplementedError through the compiler."""
        distortion = ExponentialCorrection(tau_exponential=1.0, amp=0.5)
        square_wf = IQPair(Square(amplitude=0.1, duration=50), Square(amplitude=0.1, duration=50))
        weights_wf = IQPair(Square(amplitude=1, duration=50), Square(amplitude=1, duration=50))

        qp = QProgram()
        qp.qblox.measure_reset(
            bus="readout",
            waveform=square_wf,
            weights=weights_wf,
            control_bus="drive",
            reset_pulse=square_wf,
        )

        compiler = QbloxCompiler()
        with pytest.raises(
            NotImplementedError,
            match=re.escape(
                "Applying pulse distortions to the control bus of a `MeasureReset` (active reset) "
                "operation is not supported, but bus 'drive' has distortions configured."
            ),
        ):
            compiler.compile(qprogram=qp, bus_distortions={"drive": [distortion]})

    def test_qblox_play_zero_wait_time(self, qblox_play_zero_wait_time: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qblox_play_zero_wait_time)

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            play             0, 1, 4
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_qblox_play_none_wait_time(self, qblox_play_none_wait_time: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qblox_play_none_wait_time)

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            play             0, 1, 99
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_play_uploads_waveform_samples(self):
        """The samples uploaded for Gaussian, DRAG, FlatTop (short, chunked, and through qp.qblox.play), Square and
        Arbitrary waveforms on an IQ bus."""
        gaussian = Gaussian(amplitude=0.8, duration=40, num_sigmas=4)
        drag = IQDrag(amplitude=0.7, duration=40, num_sigmas=4, drag_coefficient=0.5)
        short_flat_top = IQPair(
            I=FlatTop(amplitude=0.6, duration=80, smooth_duration=10),
            Q=FlatTop(amplitude=0.3, duration=80, smooth_duration=10),
        )
        long_flat_top = IQPair(
            I=FlatTop(amplitude=0.6, duration=300, smooth_duration=20, buffer=4),
            Q=FlatTop(amplitude=0.2, duration=300, smooth_duration=20, buffer=4),
        )
        flat_top_with_wait_time = IQPair(
            I=FlatTop(amplitude=0.5, duration=300, smooth_duration=20), Q=Square(amplitude=0.0, duration=300)
        )
        square = IQPair(I=Square(amplitude=0.4, duration=250), Q=Square(amplitude=0.1, duration=250))
        arbitrary = Arbitrary(samples=np.linspace(0.0, 0.9, 20))
        qp = QProgram()
        qp.play(bus="drive", waveform=gaussian)
        qp.play(bus="drive", waveform=drag)
        qp.play(bus="drive", waveform=short_flat_top)
        qp.play(bus="drive", waveform=long_flat_top)
        qp.qblox.play(bus="drive", waveform=flat_top_with_wait_time, wait_time=300)
        qp.play(bus="drive", waveform=square)
        qp.play(bus="drive", waveform=arbitrary)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp)

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            play             0, 1, 40
                            play             2, 3, 40
                            play             4, 5, 80
                            play             6, 7, 24
                            move             2, R0
            square_0:
                            play             8, 9, 126
                            loop             R0, @square_0
                            play             10, 11, 24
                            play             12, 13, 300
                            move             2, R1
            square_1:
                            play             14, 15, 125
                            loop             R1, @square_1
                            play             16, 17, 20
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

        # A long FlatTop plays its smooth edges around a looped chunk of its flat part; a missing Q plays zeros.
        expected_waveforms = [
            gaussian.envelope(),
            np.zeros(40),
            drag.get_I().envelope(),
            drag.get_Q().envelope(),
            short_flat_top.get_I().envelope(),
            short_flat_top.get_Q().envelope(),
            long_flat_top.get_I().envelope()[:24],
            long_flat_top.get_Q().envelope()[:24],
            np.full(126, 0.6),
            np.full(126, 0.2),
            long_flat_top.get_I().envelope()[-24:],
            long_flat_top.get_Q().envelope()[-24:],
            flat_top_with_wait_time.get_I().envelope(),
            np.zeros(300),
            np.full(125, 0.4),
            np.full(125, 0.1),
            arbitrary.envelope(),
            np.zeros(20),
        ]
        waveforms = sorted(sequences["drive"]._waveforms._waveforms, key=lambda waveform: waveform.index)
        assert len(waveforms) == len(expected_waveforms)
        for waveform, expected in zip(waveforms, expected_waveforms):
            np.testing.assert_array_equal(waveform.data, expected)

    def test_play_uploads_waveform_samples_on_single_channel_bus(self):
        """The samples uploaded for SNZ, chunked FlatTop and Gaussian waveforms on a single-channel bus, where Q
        reuses the I waveform."""
        snz = SuddenNetZero(amplitude=0.5, duration=40, b=0.2, t_phi=2)
        flat_top = FlatTop(amplitude=0.3, duration=200, smooth_duration=15)
        gaussian = Gaussian(amplitude=0.4, duration=60, num_sigmas=3)
        qp = QProgram()
        qp.play(bus="flux", waveform=snz)
        qp.play(bus="flux", waveform=flat_top)
        qp.play(bus="flux", waveform=gaussian)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp, single_channel=["flux"])

        flux_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            play             0, 0, 40
                            play             1, 1, 15
                            move             1, R0
            square_0:
                            play             2, 2, 170
                            loop             R0, @square_0
                            play             3, 3, 15
                            play             4, 4, 60
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["flux"], flux_str)

        expected_waveforms = [
            snz.envelope(),
            flat_top.envelope()[:15],
            np.full(170, 0.3),
            flat_top.envelope()[-15:],
            gaussian.envelope(),
        ]
        waveforms = sorted(sequences["flux"]._waveforms._waveforms, key=lambda waveform: waveform.index)
        assert len(waveforms) == len(expected_waveforms)
        for waveform, expected in zip(waveforms, expected_waveforms):
            np.testing.assert_array_equal(waveform.data, expected)

    def test_acquire_uploads_weight_samples(self):
        """The weight samples uploaded for Square, Gaussian, FlatTop (identical I and Q share one weight), DRAG and
        Arbitrary weights, and the samples of a measure's FlatTop waveform with a Square Q (not chunked)."""
        square_weights = IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100))
        gaussian_weights = IQPair(
            I=Gaussian(amplitude=1.0, duration=100, num_sigmas=3), Q=Gaussian(amplitude=0.5, duration=100, num_sigmas=3)
        )
        flat_top_weights = IQPair(
            I=FlatTop(amplitude=1.0, duration=120, smooth_duration=20),
            Q=FlatTop(amplitude=1.0, duration=120, smooth_duration=20),
        )
        drag_weights = IQDrag(amplitude=1.0, duration=100, num_sigmas=4, drag_coefficient=0.3)
        arbitrary_weights = IQPair(I=Arbitrary(samples=np.linspace(1.0, 0.5, 100)), Q=Arbitrary(samples=np.zeros(100)))
        readout_waveform = IQPair(
            I=FlatTop(amplitude=0.5, duration=400, smooth_duration=30), Q=Square(amplitude=0.0, duration=400)
        )
        qp = QProgram()
        qp.qblox.acquire(bus="readout", weights=square_weights)
        qp.qblox.acquire(bus="readout", weights=gaussian_weights)
        qp.qblox.acquire(bus="readout", weights=flat_top_weights)
        qp.qblox.acquire(bus="readout", weights=drag_weights)
        qp.measure(bus="readout", waveform=readout_waveform, weights=arbitrary_weights)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp, times_of_flight={"readout": 28})

        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            acquire_weighed  0, 0, 0, 1, 100
                            acquire_weighed  0, 1, 2, 3, 100
                            acquire_weighed  0, 2, 4, 4, 120
                            acquire_weighed  0, 3, 5, 6, 100
                            play             0, 1, 28
                            acquire_weighed  0, 4, 7, 8, 100
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["readout"], readout_str)

        expected_weights = [
            np.ones(100),
            np.zeros(100),
            gaussian_weights.get_I().envelope(),
            gaussian_weights.get_Q().envelope(),
            flat_top_weights.get_I().envelope(),
            drag_weights.get_I().envelope(),
            drag_weights.get_Q().envelope(),
            np.linspace(1.0, 0.5, 100),
            np.zeros(100),
        ]
        weights = sorted(sequences["readout"]._weights._weights, key=lambda weight: weight.index)
        assert len(weights) == len(expected_weights)
        for weight, expected in zip(weights, expected_weights):
            np.testing.assert_array_equal(weight.data, expected)

        waveforms = sorted(sequences["readout"]._waveforms._waveforms, key=lambda waveform: waveform.index)
        assert len(waveforms) == 2
        np.testing.assert_array_equal(waveforms[0].data, readout_waveform.get_I().envelope())
        np.testing.assert_array_equal(waveforms[1].data, np.zeros(400))

    @pytest.mark.parametrize(
        "domain, start, stop, step, body, drive_str",
        [
            pytest.param(
                Domain.Voltage,
                0.0,
                1.0,
                0.3,
                lambda qp, variable: qp.set_gain(bus="drive", gain=variable),
                """
                    setup:
                                    wait_sync        4
                                    set_mrk          0
                                    upd_param        4

                    main:
                                    move             0, R0
                                    move             4, R1
                    loop_0:
                                    set_awg_gain     R0, R0
                                    play             0, 1, 40
                                    add              R0, 10922, R0
                                    loop             R1, @loop_0
                                    set_mrk          0
                                    upd_param        4
                                    stop
                """,
                id="gain_ascending",
            ),
            pytest.param(
                Domain.Voltage,
                1.0,
                0.0,
                -0.3,
                lambda qp, variable: qp.set_gain(bus="drive", gain=variable),
                """
                    setup:
                                    wait_sync        4
                                    set_mrk          0
                                    upd_param        4

                    main:
                                    move             32767, R0
                                    move             4, R1
                    loop_0:
                                    set_awg_gain     R0, R0
                                    play             0, 1, 40
                                    sub              R0, 10923, R0
                                    loop             R1, @loop_0
                                    set_mrk          0
                                    upd_param        4
                                    stop
                """,
                id="gain_descending",
            ),
            pytest.param(
                Domain.Frequency,
                10e6,
                55e6,
                10e6,
                lambda qp, variable: qp.set_frequency(bus="drive", frequency=variable),
                """
                    setup:
                                    wait_sync        4
                                    set_mrk          0
                                    upd_param        4

                    main:
                                    move             40000000, R0
                                    move             5, R1
                    loop_0:
                                    set_freq         R0
                                    play             0, 1, 40
                                    add              R0, 45000000, R0
                                    loop             R1, @loop_0
                                    set_mrk          0
                                    upd_param        4
                                    stop
                """,
                id="frequency_ascending",
            ),
            pytest.param(
                Domain.Time,
                100,
                250,
                40,
                lambda qp, variable: qp.wait(bus="drive", duration=variable),
                """
                    setup:
                                    wait_sync        4
                                    set_mrk          0
                                    upd_param        4

                    main:
                                    move             100, R0
                                    move             4, R1
                    loop_0:
                                    wait             R0
                                    play             0, 1, 40
                                    add              R0, 50, R0
                                    loop             R1, @loop_0
                                    set_mrk          0
                                    upd_param        4
                                    stop
                """,
                id="wait_ascending",
            ),
            pytest.param(
                Domain.Phase,
                3.0,
                0.0,
                -0.7,
                lambda qp, variable: qp.set_phase(bus="drive", phase=variable),
                """
                    setup:
                                    wait_sync        4
                                    set_mrk          0
                                    upd_param        4

                    main:
                                    move             477464829, R0
                                    move             5, R1
                    loop_0:
                                    set_ph           R0
                                    play             0, 1, 40
                                    sub              R0, 119366208, R0
                                    loop             R1, @loop_0
                                    set_mrk          0
                                    upd_param        4
                                    stop
                """,
                id="phase_descending",
            ),
            pytest.param(
                Domain.Voltage,
                0.5,
                -0.5,
                -0.3,
                lambda qp, variable: qp.set_offset(bus="drive", offset_path0=variable, offset_path1=variable),
                """
                    setup:
                                    wait_sync        4
                                    set_mrk          0
                                    upd_param        4

                    main:
                                    move             16383, R0
                                    move             4, R1
                    loop_0:
                                    set_awg_offs     R0, R0
                                    play             0, 1, 40
                                    sub              R0, 10922, R0
                                    loop             R1, @loop_0
                                    set_mrk          0
                                    upd_param        4
                                    stop
                """,
                id="offset_descending",
            ),
            pytest.param(
                Domain.Voltage,
                0.5,
                0.5,
                0.1,
                lambda qp, variable: qp.set_gain(bus="drive", gain=variable),
                """
                    setup:
                                    wait_sync        4
                                    set_mrk          0
                                    upd_param        4

                    main:
                                    move             16383, R0
                                    move             1, R1
                    loop_0:
                                    set_awg_gain     R0, R0
                                    play             0, 1, 40
                                    loop             R1, @loop_0
                                    set_mrk          0
                                    upd_param        4
                                    stop
                """,
                id="gain_start_equals_stop",
            ),
            pytest.param(
                Domain.Voltage,
                0.0,
                0.05,
                0.1,
                lambda qp, variable: qp.set_gain(bus="drive", gain=variable),
                """
                    setup:
                                    wait_sync        4
                                    set_mrk          0
                                    upd_param        4

                    main:
                                    move             0, R0
                                    move             1, R1
                    loop_0:
                                    set_awg_gain     R0, R0
                                    play             0, 1, 40
                                    loop             R1, @loop_0
                                    set_mrk          0
                                    upd_param        4
                                    stop
                """,
                id="gain_step_larger_than_range",
            ),
            pytest.param(
                Domain.Time,
                100,
                100,
                10,
                lambda qp, variable: qp.wait(bus="drive", duration=variable),
                """
                    setup:
                                    wait_sync        4
                                    set_mrk          0
                                    upd_param        4

                    main:
                                    move             100, R0
                                    move             1, R1
                    loop_0:
                                    wait             R0
                                    play             0, 1, 40
                                    loop             R1, @loop_0
                                    set_mrk          0
                                    upd_param        4
                                    stop
                """,
                id="wait_start_equals_stop",
            ),
            pytest.param(
                Domain.Time,
                100,
                150,
                100,
                lambda qp, variable: qp.wait(bus="drive", duration=variable),
                """
                    setup:
                                    wait_sync        4
                                    set_mrk          0
                                    upd_param        4

                    main:
                                    move             100, R0
                                    move             1, R1
                    loop_0:
                                    wait             R0
                                    play             0, 1, 40
                                    loop             R1, @loop_0
                                    set_mrk          0
                                    upd_param        4
                                    stop
                """,
                id="wait_step_larger_than_range",
            ),
            pytest.param(
                Domain.Phase,
                1.0,
                1.0,
                -0.1,
                lambda qp, variable: qp.set_phase(bus="drive", phase=variable),
                """
                    setup:
                                    wait_sync        4
                                    set_mrk          0
                                    upd_param        4

                    main:
                                    move             159154943, R0
                                    move             1, R1
                    loop_0:
                                    set_ph           R0
                                    play             0, 1, 40
                                    loop             R1, @loop_0
                                    set_mrk          0
                                    upd_param        4
                                    stop
                """,
                id="phase_descending_start_equals_stop",
            ),
        ],
    )
    def test_for_loop_number_of_points(self, domain, start, stop, step, body, drive_str):
        """When the step doesn't divide the range, the number of points is rounded down in both directions, and the
        register step is stretched so the last point lands on ``stop``. A single point (``start == stop``, or a step
        larger than the range) runs one iteration at ``start``."""
        qp = QProgram()
        variable = qp.variable(label="variable", domain=domain)
        with qp.for_loop(variable=variable, start=start, stop=stop, step=step):
            body(qp, variable)
            qp.play(bus="drive", waveform=IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40)))

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp)

        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_parallel_loops_with_single_point_loop(self):
        """A parallel block with a single-point loop runs one iteration, at the start of every loop."""
        qp = QProgram()
        frequency = qp.variable(label="frequency", domain=Domain.Frequency)
        gain = qp.variable(label="gain", domain=Domain.Voltage)
        with qp.parallel(
            loops=[
                ForLoop(variable=frequency, start=10e6, stop=50e6, step=10e6),
                ForLoop(variable=gain, start=0.5, stop=0.5, step=0.1),
            ]
        ):
            qp.set_frequency(bus="drive", frequency=frequency)
            qp.set_gain(bus="drive", gain=gain)
            qp.play(
                bus="drive", waveform=IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
            )

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp)

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             40000000, R0
                            move             16383, R1
                            move             1, R2
            loop_0:
                            set_freq         R0
                            set_awg_gain     R1, R1
                            play             0, 1, 40
                            add              R0, 40000000, R0
                            loop             R2, @loop_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_parallel_loops_with_different_number_of_points(self):
        """A parallel block runs the number of points of its shortest loop, here with steps that don't divide the
        range, inside an average."""
        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        readout_wf = IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100))
        qp = QProgram()
        frequency = qp.variable(label="frequency", domain=Domain.Frequency)
        gain = qp.variable(label="gain", domain=Domain.Voltage)
        with qp.average(shots=10):
            with qp.parallel(
                loops=[
                    ForLoop(variable=frequency, start=10e6, stop=50e6, step=10e6),
                    ForLoop(variable=gain, start=0.0, stop=1.0, step=0.3),
                ]
            ):
                qp.set_frequency(bus="drive", frequency=frequency)
                qp.set_gain(bus="drive", gain=gain)
                qp.play(bus="drive", waveform=drive_wf)
                qp.sync()
                qp.measure(bus="readout", waveform=readout_wf, weights=readout_wf)

        compiler = QbloxCompiler()
        sequences, acquisitions = compiler.compile(qprogram=qp, times_of_flight={"readout": 28})

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             10, R0
            avg_0:
                            move             40000000, R1
                            move             0, R2
                            move             4, R3
            loop_0:
                            set_freq         R1
                            set_awg_gain     R2, R2
                            play             0, 1, 40
                            wait             128
                            add              R1, 40000000, R1
                            add              R2, 10922, R2
                            loop             R3, @loop_0
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1, R0
                            move             0, R1
                            move             10, R2
            avg_0:
                            move             0, R3
                            move             40000000, R4
                            move             0, R5
                            move             4, R6
            loop_0:
                            wait             40
                            play             0, 1, 28
                            acquire_weighed  0, R3, R1, R0, 100
                            add              R3, 1, R3
                            add              R4, 40000000, R4
                            add              R5, 10922, R5
                            loop             R6, @loop_0
                            loop             R2, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)
        assert acquisitions["readout"]["Acquisition 0"].shape == (4,)

    def test_parallel_loop_and_its_descending_mirror_sweep_the_same_points(self):
        """A loop and its descending mirror, with a step that doesn't divide the range, run in parallel for 2
        points: gain_2 sweeps 0.1, 0.0 and reaches ``stop``."""
        square_wf = Square(amplitude=0.1, duration=50)
        qp = QProgram()
        gain_1 = qp.variable(label="gain_1", domain=Domain.Voltage)
        gain_2 = qp.variable(label="gain_2", domain=Domain.Voltage)
        with qp.parallel(loops=[ForLoop(gain_1, 0, 0.1, 0.08), ForLoop(gain_2, 0.1, 0, -0.08)]):
            qp.set_gain(bus="flux_1", gain=gain_1)
            qp.set_gain(bus="flux_2", gain=gain_2)
            qp.play(bus="flux_1", waveform=square_wf)
            qp.play(bus="flux_2", waveform=square_wf)

        sequences, _ = QbloxCompiler().compile(qprogram=qp)

        flux_2_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             0, R0
                            move             3276, R1
                            move             2, R2
            loop_0:
                            set_awg_gain     R1, R1
                            play             0, 1, 50
                            add              R0, 3276, R0
                            sub              R1, 3276, R1
                            loop             R2, @loop_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["flux_2"], flux_2_str)

    def test_for_loop_step_pointing_away_from_stop_raises(self):
        """A step pointing away from ``stop`` gives no point, so the loop can't be compiled."""
        qp = QProgram()
        gain = qp.variable(label="gain", domain=Domain.Voltage)
        with qp.for_loop(variable=gain, start=0, stop=1, step=-2):
            qp.set_gain(bus="drive", gain=gain)
            qp.play(bus="drive", waveform=IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40)))

        compiler = QbloxCompiler()
        with pytest.raises(ValueError, match="Iterations must be greater than 0"):
            compiler.compile(qprogram=qp)

    def test_qdac_bus_operations_do_not_change_qblox_q1asm(self):
        """Operations of every kind on a bus left out of ``qblox_buses`` don't appear in the Qblox bus Q1ASM, and a
        wait_trigger on that bus doesn't require the external trigger."""
        wf = IQPair(I=Square(amplitude=1.0, duration=1000), Q=Square(amplitude=0.0, duration=1000))
        qp = QProgram()
        qp.play(bus="drive", waveform=wf)
        qp.set_frequency(bus="qdac_flux", frequency=1e6)
        qp.set_phase(bus="qdac_flux", phase=0.1)
        qp.reset_phase(bus="qdac_flux")
        qp.set_gain(bus="qdac_flux", gain=0.1)
        qp.qblox.set_markers(bus="qdac_flux", mask="0000")
        qp.set_trigger(bus="qdac_flux", duration=100)
        qp.wait(bus="qdac_flux", duration=100)
        qp.wait_trigger(bus="qdac_flux", duration=100)
        qp.measure(bus="qdac_flux", waveform=wf, weights=wf)
        qp.play(bus="qdac_flux", waveform=wf)
        qp.qblox.acquire(bus="qdac_flux", weights=wf)
        qp.qdac.play(bus="qdac_flux", waveform=Square(amplitude=0.5, duration=10), dwell=2)
        qp.set_offset(bus="qdac_flux", offset_path0=0.2)
        qp.play(bus="drive", waveform=wf)

        compiler = QbloxCompiler()
        output = compiler.compile(qprogram=qp, bus_mapping={"drive": "drive_q0"}, qblox_buses=["drive_q0"])

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             10, R0
            square_0:
                            play             0, 1, 100
                            loop             R0, @square_0
                            move             10, R1
            square_1:
                            play             0, 1, 100
                            loop             R1, @square_1
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert list(output.sequences) == ["drive_q0"]
        assert is_q1asm_equal(output.sequences["drive_q0"], drive_str)
        assert output.requires_external_trigger is False
        # The output QProgram only holds the Qblox operations
        assert output.qprogram.buses == {"drive_q0"}
        assert [element.bus for element in output.qprogram.body.elements] == ["drive_q0", "drive_q0"]

    def test_delay_is_inserted_at_first_qblox_play_of_block(self):
        """Bus delays are inserted at the first play on a Qblox bus of each block: a QDAC play earlier in the block
        doesn't trigger them, so the delay comes after the set_gain or set_phase on the Qblox bus."""
        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        readout_wf = IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100))
        qp = QProgram()
        qp.qdac.play(bus="qdac_flux", waveform=Square(amplitude=0.5, duration=10), dwell=2)
        qp.set_gain(bus="drive", gain=0.5)
        qp.play(bus="drive", waveform=drive_wf)
        qp.play(bus="readout", waveform=readout_wf)
        with qp.average(shots=5):
            qp.qdac.play(bus="qdac_flux", waveform=Square(amplitude=0.5, duration=10), dwell=2)
            qp.set_phase(bus="drive", phase=0.1)
            qp.play(bus="drive", waveform=drive_wf)
            qp.play(bus="readout", waveform=readout_wf)

        compiler = QbloxCompiler()
        # No negative delay on readout: with one, the Q1ASM depends on PYTHONHASHSEED (QHC-1672)
        sequences, _ = compiler.compile(qprogram=qp, qblox_buses=["drive", "readout"], delays={"drive": 20})

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            set_awg_gain     16383, 16383
                            upd_param        20
                            play             0, 1, 40
                            move             5, R0
            avg_0:
                            set_ph           15915494
                            upd_param        20
                            play             0, 1, 40
                            wait             120
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        readout_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             1, R0
            square_0:
                            play             0, 1, 100
                            loop             R0, @square_0
                            move             5, R1
            avg_0:
                            move             1, R2
            square_1:
                            play             0, 1, 100
                            loop             R2, @square_1
                            wait             20
                            loop             R1, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_loop_variable_only_used_on_qdac_bus_is_not_swept_on_qblox(self):
        """A loop whose variable is only used by a set_offset on a non-Qblox bus doesn't sweep any Qblox register:
        only operations on Qblox buses set how the loop register is scaled."""
        qp = QProgram()
        voltage = qp.variable(label="voltage", domain=Domain.Voltage)
        with qp.for_loop(variable=voltage, start=0.0, stop=0.5, step=0.1):
            qp.set_offset(bus="qdac_flux", offset_path0=voltage)
            qp.play(bus="drive", waveform=IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40)))

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp, qblox_buses=["drive"])

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             0, R0
                            move             6, R1
            loop_0:
                            play             0, 1, 40
                            loop             R1, @loop_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_loop_without_qblox_operation_compiles_to_an_empty_loop(self):
        """A loop with no operation on a Qblox bus still compiles to a Qblox loop, with nothing inside."""
        pulse = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        qp = QProgram()
        voltage = qp.variable(label="voltage", domain=Domain.Voltage)
        qp.play(bus="drive", waveform=pulse)
        with qp.for_loop(variable=voltage, start=0.0, stop=1.0, step=0.1):
            qp.set_offset(bus="qdac_flux", offset_path0=voltage)
        qp.play(bus="drive", waveform=pulse)

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=qp, qblox_buses=["drive"])

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            play             0, 1, 40
                            move             0, R0
                            move             11, R1
                            nop
            loop_0:
                            loop             R1, @loop_0
                            play             0, 1, 40
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert is_q1asm_equal(sequences["drive"], drive_str)

    def test_if_trigger_with_bus_mapping(self):
        """qp.if_trigger() on mapped buses, its wait time derived from a mapped QDAC play(dwell=...)."""
        qp = QProgram()
        qp.qdac.play(bus="flux", waveform=Square(amplitude=1.0, duration=100), dwell=3)
        qp.set_trigger(bus="flux", duration=100e-6, outputs=1, position="step")
        with qp.if_trigger():
            with qp.average(shots=10):
                qp.qblox.acquire(
                    bus="readout",
                    weights=IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100)),
                )

        compiler = QbloxCompiler()
        output = compiler.compile(
            qprogram=qp, bus_mapping={"readout": "readout_q0", "flux": "flux_q0"}, qblox_buses=["readout_q0"]
        )

        readout_str = """
            setup:
                            set_latch_en     1, 4
                            wait_sync        4
                            set_mrk          0
                            upd_param        4
                            wait_trigger     15, 4

            main:
                            wait             252
                            set_cond         1, 16384, 0, 4 # trigger condition met
                            move             10, R0
            avg_0:
                            acquire_weighed  0, 0, 0, 1, 100
                            loop             R0, @avg_0
                            set_cond         0, 0, 0, 4
                            set_cond         1, 16384, 1, 4 # trigger condition not met
                            wait             964
                            set_cond         0, 0, 1, 4
                            latch_rst        4
                            wait             1740
                            set_mrk          0
                            upd_param        4
                            stop
        """
        assert list(output.sequences) == ["readout_q0"]
        assert is_q1asm_equal(output.sequences["readout_q0"], readout_str)
        assert output.requires_external_trigger is True

    def test_loop_over_values_raises_error_even_if_only_used_on_qdac_bus(self):
        """qp.loop() cannot be compiled for Qblox, even when its variable only drives a QDAC bus."""
        qp = QProgram()
        voltage = qp.variable(label="voltage", domain=Domain.Voltage)
        with qp.loop(variable=voltage, values=np.array([0.1, 0.2, 0.3])):
            qp.qdac.play(bus="qdac_flux", waveform=Square(amplitude=0.5, duration=10), dwell=2)
            qp.play(bus="drive", waveform=IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40)))

        compiler = QbloxCompiler()
        with pytest.raises(
            NotImplementedError,
            match=re.escape("Loops with arbitrary numpy arrays are not currently supported for QBlox."),
        ):
            compiler.compile(qprogram=qp, qblox_buses=["drive"])

    def test_measure_reset_on_bus_outside_qblox_buses_raises_error(self):
        """qp.qblox.measure_reset() on a measurement bus left out of ``qblox_buses`` raises an error naming both buses."""
        wf = IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100))
        qp = QProgram()
        qp.qblox.measure_reset(bus="readout", waveform=wf, weights=wf, control_bus="drive", reset_pulse=wf)

        compiler = QbloxCompiler()
        with pytest.raises(
            ValueError,
            match=re.escape(
                "qp.qblox.measure_reset() measures on bus 'readout' and resets on bus 'drive', but both must be Qblox "
                "buses; the Qblox buses are ['drive']."
            ),
        ):
            compiler.compile(qprogram=qp, qblox_buses=["drive"])


class TestAcquisition:
    """Tests for acquisition compilation in QbloxCompiler.
    """

    def test_compiler_reuse_resets_metadata(self, multiple_separate_average_blocks: QProgram):
        """Calling compile() twice on the same instance produces independent results.

        Stale _acquisition_metadata from the first call must not bleed into the second.
        """
        compiler = QbloxCompiler()
        _, acquisitions_first = compiler.compile(qprogram=multiple_separate_average_blocks)
        _, acquisitions_second = compiler.compile(qprogram=multiple_separate_average_blocks)

        assert acquisitions_first["readout"].keys() == acquisitions_second["readout"].keys()
        for name in acquisitions_first["readout"]:
            assert acquisitions_first["readout"][name].intertwined == acquisitions_second["readout"][name].intertwined

    def test_multiple_separate_average_blocks_produce_one_index_each(
        self, multiple_separate_average_blocks: QProgram
    ):
        """3 separate average blocks each produce their own hardware acquisition index with intertwined=1."""
        compiler = QbloxCompiler()
        sequences, acquisitions = compiler.compile(qprogram=multiple_separate_average_blocks)

        assert len(sequences["readout"]._acquisitions._acquisitions) == 3
        for i in range(3):
            assert sequences["readout"]._acquisitions._acquisitions[i].num_bins == 1
            assert acquisitions["readout"][f"Acquisition {i}"].intertwined == 1

        readout_str = """
            setup:
                    wait_sync        4
                    set_mrk          0
                    upd_param        4

            main:
                    move             10, R0
            avg_0:
                    play             0, 1, 20
                    acquire_weighed  0, 0, 0, 1, 20
                    loop             R0, @avg_0
                    move             10, R1
            avg_1:
                    play             0, 1, 20
                    acquire_weighed  1, 0, 0, 1, 20
                    loop             R1, @avg_1
                    move             10, R2
            avg_2:
                    play             0, 1, 20
                    acquire_weighed  2, 0, 0, 1, 20
                    loop             R2, @avg_2
                    set_mrk          0
                    upd_param        4
                    stop
        """
        assert is_q1asm_equal(sequences["readout"], readout_str)

    def test_exceeds_depth_generates_single_hardware_index(self, exceeds_depth_basic: QProgram):
        """33 separate average blocks collapse to one acquisition index with 33 bins and intertwined=33."""
        compiler = QbloxCompiler()
        sequences, acquisitions = compiler.compile(qprogram=exceeds_depth_basic)

        assert len(sequences["readout"]._acquisitions._acquisitions) == 1
        assert sequences["readout"]._acquisitions._acquisitions[0].num_bins == 33
        assert acquisitions["readout"]["Acquisition 0"].intertwined == 33
        

    def test_exceeds_depth_multiple_acquires_per_block_raises_error(
        self, exceeds_depth_multiple_per_block: QProgram
    ):
        """Multiple acquires per block in the exceeds-depth path must raise NotImplementedError."""
        compiler = QbloxCompiler()
        with pytest.raises(
            NotImplementedError,
            match=re.escape(
                "Bus 'readout' has 34 acquisitions across 2 blocks, "
                "but only 1 acquisition per block is supported when total acquisitions exceed 32."
            ),
        ):
            compiler.compile(qprogram=exceeds_depth_multiple_per_block)

    def test_exceeds_depth_for_loop_blocks_raises_error(self, exceeds_depth_for_loop_blocks: QProgram):
        """for_loop blocks in the exceeds-depth path must raise NotImplementedError."""
        compiler = QbloxCompiler()
        with pytest.raises(
            NotImplementedError,
            match=re.escape(
                "Bus 'readout' has more than 32 acquisitions across separate blocks "
                "and contains a 'for_loop'. Only 'average' blocks are supported in this case."
            ),
        ):
            compiler.compile(qprogram=exceeds_depth_for_loop_blocks)

    def test_more_than_32_acquisitions_mixed_depths_raises_error(self, mixed_depth_exceeds_limit: QProgram):
        """More than 32 acquires on the same bus at different nesting depths must raise NotImplementedError."""
        compiler = QbloxCompiler()
        with pytest.raises(
            NotImplementedError,
            match=re.escape(
                "Bus 'readout' has 33 acquisitions at inconsistent nesting depths "
                "[0, 1]. For more than 32 acquisitions, they must be at the same nesting depth."
            ),
        ):
            compiler.compile(qprogram=mixed_depth_exceeds_limit)

    def test_single_average_single_acquire_q1asm(self, single_average_single_acquire: QProgram):
        """Single average block with 1 acquire compiles to acquisition index 0 bin 0."""
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=single_average_single_acquire)
        expected = """
            setup:
                    wait_sync        4
                    set_mrk          0
                    upd_param        4

            main:
                    move             10, R0
            avg_0:
                    acquire_weighed  0, 0, 0, 1, 20
                    loop             R0, @avg_0
                    set_mrk          0
                    upd_param        4
                    stop
        """
        assert is_q1asm_equal(sequences["readout"], expected)

    def test_single_average_two_acquires_q1asm(self, single_average_two_acquires: QProgram):
        """Two acquires in the same average block use bin indices 0 and 1 within the same acquisition index."""
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=single_average_two_acquires)
        expected = """
            setup:
                    wait_sync        4
                    set_mrk          0
                    upd_param        4

            main:
                    move             10, R0
            avg_0:
                    acquire_weighed  0, 0, 0, 1, 20
                    acquire_weighed  0, 1, 0, 1, 20
                    loop             R0, @avg_0
                    set_mrk          0
                    upd_param        4
                    stop
        """
        assert is_q1asm_equal(sequences["readout"], expected)

    def test_more_than_32_acquisitions_same_depth_does_not_raise(self, single_average_33_acquires: QProgram):
        """More than 32 acquires at the same depth must compile without error."""
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=single_average_33_acquires)
        assert "readout" in sequences

    def test_exceeds_depth_boundary_33_blocks(self, exceeds_depth_boundary: QProgram):
        """33 separate average blocks (exactly at the threshold) must trigger exceeds_depth: 1 index, 33 bins."""
        compiler = QbloxCompiler()
        sequences, acquisitions = compiler.compile(qprogram=exceeds_depth_boundary)

        assert len(sequences["readout"]._acquisitions._acquisitions) == 1
        assert sequences["readout"]._acquisitions._acquisitions[0].num_bins == 33
        assert acquisitions["readout"]["Acquisition 0"].intertwined == 33

    def test_exceeds_depth_is_scoped_per_bus(self, exceeds_depth_two_buses: QProgram):
        """exceeds_depth on one bus must not affect a second bus that stays in the per-depth path."""
        compiler = QbloxCompiler()
        sequences, acquisitions = compiler.compile(qprogram=exceeds_depth_two_buses)

        assert len(sequences["readout"]._acquisitions._acquisitions) == 1
        assert sequences["readout"]._acquisitions._acquisitions[0].num_bins == 33
        assert acquisitions["readout"]["Acquisition 0"].intertwined == 33

        assert len(sequences["drive"]._acquisitions._acquisitions) == 1
        assert sequences["drive"]._acquisitions._acquisitions[0].num_bins == 1
        assert acquisitions["drive"]["Acquisition 0"].intertwined == 1

    def test_compiler_reuse_different_programs_no_metadata_pollution(
        self, multiple_separate_average_blocks: QProgram, exceeds_depth_basic: QProgram
    ):
        """Compiling a per-depth program then an exceeds-depth program must give correct results for each.

        If _acquisition_metadata is not reset, the second compile sees 3+33=36 stale entries and
        produces intertwined=36 instead of 33.
        """
        compiler = QbloxCompiler()
        _, acquisitions_per_depth = compiler.compile(qprogram=multiple_separate_average_blocks)
        assert len(acquisitions_per_depth["readout"]) == 3

        _, acquisitions_exceeds = compiler.compile(qprogram=exceeds_depth_basic)
        assert len(acquisitions_exceeds["readout"]) == 1
        assert acquisitions_exceeds["readout"]["Acquisition 0"].intertwined == 33

    def test_inner_average_outer_sweep(self, inner_average_outer_sweep: QProgram):

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=inner_average_outer_sweep)
        expected_q1asm =    """setup:
                                            wait_sync        4              
                                            set_mrk          0              
                                            upd_param        4         

                                            move             1, R0          
                                            move             0, R1         

                            main:
                                            move             0, R2
                                            move             400, R3          
                                            move             11, R4        
                            loop_0:
                                            move             100, R5        
                            avg_0:
                                            set_freq         R3
                                            play             0, 1, 4        
                                            acquire_weighed  0, R2, R1, R0, 2000
                                            loop             R5, @avg_0     
                                            add              R2, 1, R2      
                                            add              R3, 40, R3     
                                            loop             R4, @loop_0    
                                            set_mrk          0              
                                            upd_param        4              
                                            stop                       """


        assert is_q1asm_equal(sequences["readout"], expected_q1asm)

    
    
    def test_inner_average_outer_sweep_two_measures(self, inner_average_outer_sweep_two_measures: QProgram):

        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=inner_average_outer_sweep_two_measures)
        expected_q1asm =    """setup:
                                                wait_sync        4              
                                                set_mrk          0              
                                                upd_param        4      

                                                move             1, R0          
                                                move             1, R1          
                                                move             0, R2           

                                main:
                                                move             0, R3          
                                                move             400, R4         
                                                move             11, R5        
                                loop_0:
                                                move             100, R6        
                                avg_0:
                                                set_freq         R4
                                                play             0, 1, 4        
                                                acquire_weighed  0, R3, R2, R1, 2000
                                                play             0, 1, 4        
                                                acquire_weighed  0, R0, R2, R1, 2000
                                                loop             R6, @avg_0     
                                                add              R3, 2, R3      
                                                add              R0, 2, R0      
                                                add              R4, 40, R4    
                                                loop             R5, @loop_0    
                                                set_mrk          0              
                                                upd_param        4              
                                                stop  """


        assert is_q1asm_equal(sequences["readout"], expected_q1asm)


    def test_inner_average_outer_sweep_three_measures(self, inner_average_outer_sweep_three_measures: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=inner_average_outer_sweep_three_measures)
        expected_q1asm =    """setup:
                                                wait_sync        4              
                                                set_mrk          0              
                                                upd_param        4 

                                                move             2, R0
                                                move             1, R1          
                                                move             1, R2          
                                                move             0, R3            
                                main:
                                                move             0, R4          
                                                move             400, R5         
                                                move             11, R6        
                                loop_0:
                                                move             100, R7        
                                avg_0:
                                                set_freq         R5
                                                play             0, 1, 4        
                                                acquire_weighed  0, R4, R3, R2, 2000
                                                play             0, 1, 4        
                                                acquire_weighed  0, R1, R3, R2, 2000
                                                play             0, 1, 4        
                                                acquire_weighed  0, R0, R3, R2, 2000
                                                loop             R7, @avg_0     
                                                add              R4, 3, R4      
                                                add              R1, 3, R1   
                                                add              R0, 3, R0
                                                add              R5, 40, R5
                                                loop             R6, @loop_0
                                                set_mrk          0
                                                upd_param        4
                                                stop  """

        assert is_q1asm_equal(sequences["readout"], expected_q1asm)

    def test_average_only_two_measures(self, average_only_two_measures: QProgram):
        compiler = QbloxCompiler()
        sequences, _ = compiler.compile(qprogram=average_only_two_measures)
        expected_q1asm = """setup:
                                wait_sync        4
                                set_mrk          0
                                upd_param        4

                            main:
                                move             100, R0
                            avg_0:
                                play             0, 1, 4
                                acquire_weighed  0, 0, 0, 1, 2000
                                play             0, 1, 4
                                acquire_weighed  0, 1, 0, 1, 2000
                                loop             R0, @avg_0
                                set_mrk          0
                                upd_param        4
                                stop"""

        assert is_q1asm_equal(sequences["readout"], expected_q1asm)
