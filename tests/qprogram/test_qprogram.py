import math
import os
import re
from itertools import product

import numpy as np
import pytest

from qililab import Arbitrary, Domain, GaussianDragCorrection, Gaussian, IQPair, QProgram, Square, IQDrag
from qililab.core.variables import Variable, VariableExpression
from qililab.qprogram.blocks import Average, Block, Conditional, Parallel, for_loop_iterations
from qililab.qprogram.calibration import Calibration
from qililab.qprogram.crosstalk_matrix import CrosstalkMatrix, NonLinearCrosstalkMatrix
from qililab.pulse_distortion import ExponentialCorrection
from qililab.qprogram.operations import (
    Acquire,
    AcquireWithCalibratedWeights,
    Measure,
    MeasureHerald,
    MeasureHeraldCalibrated,
    MeasureReset,
    MeasureResetCalibrated,
    MeasureWithCalibratedWaveform,
    MeasureWithCalibratedWaveformWeights,
    MeasureWithCalibratedWeights,
    Play,
    PlayWithCalibratedWaveform,
    ResetPhase,
    SetFrequency,
    SetGain,
    SetMarkers,
    SetOffset,
    SetPhase,
    Sync,
    Wait,
    WaitTrigger,
)
from qililab.utils.serialization import deserialize, deserialize_from, serialize, serialize_to
from tests.qprogram.crosstalk.crosstalk_simulation import assert_compensated
from tests.qprogram.test_structured_program import (
    TestStructuredProgram,
)


@pytest.fixture(name="sample_qprogram_string")
def get_sample_qprogram_string():
    """Sample qprogram and its corresponding string to tests the __str__ method"""
    r_amp = 0.5
    r_duration = 40
    d_duration = 40

    r_wf_I = Square(amplitude=r_amp, duration=r_duration)
    r_wf_Q = Square(amplitude=0.0, duration=r_duration)
    d_wf = IQDrag(amplitude=1.0, duration=d_duration, num_sigmas=4, drag_coefficient=0.1)

    weights_shape = Square(amplitude=1, duration=r_duration)

    qp = QProgram()
    amp = qp.variable(label="amplitude", domain=Domain.Voltage)
    freq = qp.variable(label="frequency", domain=Domain.Frequency)

    with qp.average(100):
        with qp.for_loop(variable=amp, start=0.2, stop=1, step=0.1):
            qp.set_gain(bus="dummy_bus_0", gain=amp)
            qp.set_frequency(bus="dummy_bus_1", frequency=freq)
            # DRAG PULSE
            qp.play(bus="dummy_bus_0", waveform=d_wf)
            qp.sync()
            # READOUT PULSE
            qp.measure(
                bus="readout", waveform=IQPair(I=r_wf_I, Q=r_wf_Q), weights=IQPair(I=weights_shape, Q=weights_shape)
            )
            qp.wait(bus="readout", duration=200)

    qp_string = """Average:\n\tshots: 100\n\tForLoop:\n\t\tstart: 0.2\n\t\tstop: 1\n\t\tstep: 0.1\n\t\tSetGain:\n\t\t\tbus: dummy_bus_0\n\t\t\tgain: None\n\t\tForLoop:\n\t\t\tstart: 0\n\t\t\tstop: 20\n\t\t\tstep: 5\n\t\t\tSetFrequency:\n\t\t\t\tbus: dummy_bus_1\n\t\t\t\tfrequency: None\n\t\t\tPlay:\n\t\t\t\tbus: dummy_bus_0\n\t\t\t\twait_time: None\n\t\t\t\tWaveform I Gaussian:\n\t\t\t\t\t[0.         0.03369997 0.07235569 0.11612685 0.1650374  0.21894866\n\t\t\t\t\t 0.27753626 0.34027302 0.40641993 0.47502707 0.54494577 0.61485281\n\t\t\t\t\t 0.68328653 0.74869396 0.80948709 0.86410559 0.9110827  0.94911031\n\t\t\t\t\t 0.97709942 0.99423184 1.         0.99423184 0.97709942 0.94911031\n\t\t\t\t\t 0.9110827  0.86410559 0.80948709 0.74869396 0.68328653 0.61485281\n\t\t\t\t\t 0.54494577 0.47502707 0.40641993 0.34027302 0.27753626 0.21894866\n\t\t\t\t\t 0.1650374  0.11612685 0.07235569 0.03369997]\n\t\t\t\tWaveform Q DragCorrection):\n\t\t\t\t\t[ 0.          0.0006403   0.0013024   0.00197416  0.0026406   0.00328423\n\t\t\t\t\t  0.00388551  0.00442355  0.00487704  0.0052253   0.00544946  0.00553368\n\t\t\t\t\t  0.00546629  0.00524086  0.00485692  0.00432053  0.00364433  0.00284733\n\t\t\t\t\t  0.0019542   0.00099423 -0.         -0.00099423 -0.0019542  -0.00284733\n\t\t\t\t\t -0.00364433 -0.00432053 -0.00485692 -0.00524086 -0.00546629 -0.00553368\n\t\t\t\t\t -0.00544946 -0.0052253  -0.00487704 -0.00442355 -0.00388551 -0.00328423\n\t\t\t\t\t -0.0026406  -0.00197416 -0.0013024  -0.0006403 ]\n\t\t\tSync:\n\t\t\t\tbuses: None\n\t\t\tMeasure:\n\t\t\t\tbus: readout\n\t\t\t\tsave_adc: False\n\t\t\t\trotation: None\n\t\t\t\tdemodulation: True\n\t\t\t\tWaveform I Square:\n\t\t\t\t\t[0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5\n\t\t\t\t\t 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5\n\t\t\t\t\t 0.5 0.5 0.5 0.5]\n\t\t\t\tWaveform Q Square):\n\t\t\t\t\t[0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0.\n\t\t\t\t\t 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0. 0.]\n\t\t\t\tWeights I Square:\n\t\t\t\t\t[1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1.\n\t\t\t\t\t 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1.]\n\t\t\t\tWeights Q Square:\n\t\t\t\t\t[1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1.\n\t\t\t\t\t 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1. 1.]\n\t\t\tWait:\n\t\t\t\tbus: readout\n\t\t\t\tduration: 200\n"""
    return (qp, qp_string)


class TestQProgram(TestStructuredProgram):
    """Unit tests checking the QProgram attributes and methods"""

    @pytest.fixture
    def instance(self):
        return QProgram()

    def test_str_replaces_variable_repr_with_none(self):
        """A Variable's repr embeds its UUID (e.g. `Variable(uuid=UUID(...), ...)`), so __str__
        must replace such attribute values with `None` instead of leaking the UUID."""
        qp = QProgram()
        gain = qp.variable(label="gain", domain=Domain.Voltage)
        qp.set_gain(bus="drive_bus", gain=gain)

        result = str(qp)

        assert "gain: None\n" in result
        assert "UUID" not in result

    def test_with_bus_mapping_remaps_weight_duration_keys(self):
        """with_bus_mapping must remap qblox.weight_duration keys, otherwise threshold programming
        can never find the duration for a mapped bus."""
        weights_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qp = QProgram()
        qp.qblox.acquire(bus="readout", weights=weights_wf)

        mapped_qp = qp.with_bus_mapping(bus_mapping={"readout": "readout_q0_bus"})

        assert mapped_qp.qblox.weight_duration == {"readout_q0_bus": [120]}

    def test_with_bus_mapping_merges_weight_duration_on_target_collision(self):
        """When two source buses map onto the same target bus (e.g. multiplexed readout), their
        weight_duration entries must both survive, not have one silently overwrite the other."""
        weights_q0 = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        weights_q1 = IQPair(I=Square(amplitude=1.0, duration=300), Q=Square(amplitude=0.0, duration=300))
        qp = QProgram()
        qp.qblox.acquire(bus="readout_q0", weights=weights_q0)
        qp.qblox.acquire(bus="readout_q1", weights=weights_q1)

        mapped_qp = qp.with_bus_mapping(
            bus_mapping={"readout_q0": "feedline_bus", "readout_q1": "feedline_bus"}
        )

        assert mapped_qp.qblox.weight_duration == {"feedline_bus": [120, 300]}

    def test_resolve_weight_duration_integers(self):
        """Integer durations are passed through unchanged; no calibration needed."""
        weights_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qp = QProgram()
        qp.qblox.acquire(bus="readout", weights=weights_wf)
        resolved = qp.with_resolved_weight_duration(calibration=None)
        assert resolved.qblox.weight_duration == {"readout": [120]}

    def test_resolve_weight_duration_does_not_mutate_the_original_qprogram(self):
        """The original QProgram must be left untouched -- callers may reuse it across multiple
        execute_qprogram calls (e.g. with different Calibration instances), and resolving weight_duration
        in place would silently poison later calls."""
        weights_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qp = QProgram()
        qp.qblox.acquire(bus="readout", weights="optimal_weights")
        calibration = Calibration()
        calibration.add_weights(bus="readout", name="optimal_weights", weights=weights_wf)
        resolved = qp.with_resolved_weight_duration(calibration=calibration)
        assert qp.qblox.weight_duration == {"readout": ["optimal_weights"]}
        assert resolved.qblox.weight_duration == {"readout": [120]}
        assert resolved is not qp

    def test_resolve_weight_duration_with_calibrated_weights(self):
        """String weight names are resolved to their integer duration from calibration."""
        calibration = Calibration()
        calibration.add_weights(
            bus="feedline_input_output_bus",
            name="optimal_weights",
            weights=IQPair(I=Square(amplitude=1.0, duration=300), Q=Square(amplitude=0.0, duration=300)),
        )
        qp = QProgram()
        qp.qblox.acquire(bus="feedline_input_output_bus", weights="optimal_weights")
        resolved = qp.with_resolved_weight_duration(calibration=calibration)
        assert resolved.qblox.weight_duration == {"feedline_input_output_bus": [300]}

    def test_resolve_weight_duration_scopes_lookup_to_the_entrys_own_bus(self):
        """When two buses register a weight under the same name with different durations, resolving
        must use the duration registered for the entry's own bus, not whichever bus is found first."""
        calibration = Calibration()
        calibration.add_weights(
            bus="feedline_input_output_bus",
            name="optimal_weights",
            weights=IQPair(I=Square(amplitude=1.0, duration=300), Q=Square(amplitude=0.0, duration=300)),
        )
        calibration.add_weights(
            bus="feedline_input_output_bus_2",
            name="optimal_weights",
            weights=IQPair(I=Square(amplitude=1.0, duration=999), Q=Square(amplitude=0.0, duration=999)),
        )
        qp = QProgram()
        qp.qblox.acquire(bus="feedline_input_output_bus_2", weights="optimal_weights")
        resolved = qp.with_resolved_weight_duration(calibration=calibration)
        assert resolved.qblox.weight_duration == {"feedline_input_output_bus_2": [999]}

    def test_resolve_weight_duration_uses_the_mapped_bus_for_calibration_lookup(self):
        """When bus_mapping is given, calibration must be looked up under the mapped (physical) bus,
        matching how the rest of the compile pipeline resolves calibration after applying bus_mapping --
        not the logical bus name the QProgram was written against."""
        calibration = Calibration()
        calibration.add_weights(
            bus="feedline_input_output_bus",
            name="optimal_weights",
            weights=IQPair(I=Square(amplitude=1.0, duration=300), Q=Square(amplitude=0.0, duration=300)),
        )
        qp = QProgram()
        qp.qblox.acquire(bus="readout", weights="optimal_weights")
        resolved = qp.with_resolved_weight_duration(
            calibration=calibration, bus_mapping={"readout": "feedline_input_output_bus"}
        )
        # the dict stays keyed by the logical bus name -- with_bus_mapping remaps the keys later
        assert resolved.qblox.weight_duration == {"readout": [300]}

    def test_resolve_weight_duration_calibration_none_raises(self):
        """A calibrated weight name with calibration=None must raise ValueError, not AttributeError."""
        qp = QProgram()
        qp.qblox.acquire(bus="readout", weights="optimal_weights")
        with pytest.raises(ValueError, match=re.escape("Calibrated weight 'optimal_weights' requires a calibration object, but none was provided.")):
            qp.with_resolved_weight_duration(calibration=None)

    def test_resolve_weight_duration_weight_not_found_raises(self):
        """A calibrated weight name absent from calibration must raise ValueError."""
        calibration = Calibration()
        calibration.add_weights(
            bus="feedline_input_output_bus",
            name="other_weights",
            weights=IQPair(I=Square(amplitude=1.0, duration=300), Q=Square(amplitude=0.0, duration=300)),
        )
        qp = QProgram()
        qp.qblox.acquire(bus="feedline_input_output_bus", weights="optimal_weights")
        with pytest.raises(ValueError, match=re.escape("Calibrated weight 'optimal_weights' not found in calibration.")):
            qp.with_resolved_weight_duration(calibration=calibration)

    def test_with_bus_mapping_method(self):
        """Test with_bus_mapping method"""
        qp = QProgram()
        with qp.average(1000):
            qp.wait(bus="drive_bus", duration=100)
            qp.sync(buses=["drive_bus", "readout_bus"])
            qp.play(bus="drive_bus", waveform=Square(1.0, 100))

        new_qp = qp.with_bus_mapping(bus_mapping={"drive_bus": "drive_q0_bus", "readout_bus": "readout_q0_bus"})

        assert len(new_qp.buses) == 2
        assert "drive_bus" not in new_qp.buses
        assert "readout_bus" not in new_qp.buses
        assert "drive_q0_bus" in new_qp.buses
        assert "readout_q0_bus" in new_qp.buses

        assert new_qp.body.elements[0].elements[0].bus == "drive_q0_bus"
        assert new_qp.body.elements[0].elements[1].buses[0] == "drive_q0_bus"
        assert new_qp.body.elements[0].elements[1].buses[1] == "readout_q0_bus"
        assert new_qp.body.elements[0].elements[2].bus == "drive_q0_bus"

        self_mapping_qp = qp.with_bus_mapping(bus_mapping={"drive_bus": "drive_bus", "readout_bus": "readout_bus"})

        assert len(self_mapping_qp.buses) == 2
        assert "drive_bus" in self_mapping_qp.buses
        assert "readout_bus" in self_mapping_qp.buses

        assert self_mapping_qp.body.elements[0].elements[0].bus == "drive_bus"
        assert self_mapping_qp.body.elements[0].elements[1].buses[0] == "drive_bus"
        assert self_mapping_qp.body.elements[0].elements[1].buses[1] == "readout_bus"
        assert self_mapping_qp.body.elements[0].elements[2].bus == "drive_bus"

        non_existant_mapping_qp = qp.with_bus_mapping(
            bus_mapping={"non_existant": "drive_bus", "non_existant_readout": "readout_bus"}
        )

        assert len(non_existant_mapping_qp.buses) == 2
        assert "drive_bus" in non_existant_mapping_qp.buses
        assert "readout_bus" in non_existant_mapping_qp.buses

        assert non_existant_mapping_qp.body.elements[0].elements[0].bus == "drive_bus"
        assert non_existant_mapping_qp.body.elements[0].elements[1].buses[0] == "drive_bus"
        assert non_existant_mapping_qp.body.elements[0].elements[1].buses[1] == "readout_bus"
        assert non_existant_mapping_qp.body.elements[0].elements[2].bus == "drive_bus"

    def test_with_distortions_method(self):
        """Test with_distortions applies distortions to the right buses and waveforms."""
        distortion = ExponentialCorrection(tau_exponential=1.0, amp=0.5)

        flux_wf_0 = Square(amplitude=1.0, duration=100)
        flux_wf_1 = Square(amplitude=0.5, duration=100)
        drive_wf = IQDrag(amplitude=1.0, duration=100, num_sigmas=4, drag_coefficient=0.1)
        readout_wf = IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100))
        weights = IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=1.0, duration=100))

        qp = QProgram()
        with qp.average(1000):
            qp.play(bus="flux_q0", waveform=flux_wf_0)
            qp.play(bus="flux_q1", waveform=flux_wf_1)
            qp.play(bus="drive_q0", waveform=drive_wf)
            qp.measure(bus="readout", waveform=readout_wf, weights=weights)

        new_qp = qp.with_distortions(
            bus_distortions={"flux_q0": [distortion], "flux_q1": [distortion], "drive_q0": [distortion]}
        )

        play_flux_0, play_flux_1, play_drive, measure = new_qp.body.elements[0].elements

        # A real (single) waveform becomes an Arbitrary holding the distorted envelope.
        assert isinstance(play_flux_0.waveform, Arbitrary)
        np.testing.assert_allclose(play_flux_0.waveform.envelope(), distortion.apply(flux_wf_0.envelope()))

        # Every distorted bus is handled, not just the last one (regression: dict built inside the bus loop).
        assert isinstance(play_flux_1.waveform, Arbitrary)
        np.testing.assert_allclose(play_flux_1.waveform.envelope(), distortion.apply(flux_wf_1.envelope()))

        # An IQ waveform that is not an IQPair (IQDrag) is handled without raising (regression: UnboundLocalError).
        assert isinstance(play_drive.waveform, IQPair)
        assert isinstance(play_drive.waveform.I, Arbitrary)
        assert isinstance(play_drive.waveform.Q, Arbitrary)
        np.testing.assert_allclose(play_drive.waveform.I.envelope(), distortion.apply(drive_wf.get_I().envelope()))
        np.testing.assert_allclose(play_drive.waveform.Q.envelope(), distortion.apply(drive_wf.get_Q().envelope()))

        # A bus that is not in the mapping is left untouched.
        assert isinstance(measure.waveform, IQPair)
        assert isinstance(measure.waveform.I, Square)

        # The original QProgram is left unchanged.
        orig_flux_0, orig_flux_1, orig_drive, orig_measure = qp.body.elements[0].elements
        assert isinstance(orig_flux_0.waveform, Square)
        assert isinstance(orig_flux_1.waveform, Square)
        assert isinstance(orig_drive.waveform, IQDrag)
        assert isinstance(orig_measure.waveform, IQPair)

    def test_with_distortions_applies_multiple_distortions_in_order(self):
        """Test with_distortions chains multiple distortions on the same bus in order."""
        first = ExponentialCorrection(tau_exponential=1.0, amp=0.5)
        second = ExponentialCorrection(tau_exponential=2.0, amp=0.3)

        flux_wf = Square(amplitude=1.0, duration=100)

        qp = QProgram()
        qp.play(bus="flux_q0", waveform=flux_wf)

        new_qp = qp.with_distortions(bus_distortions={"flux_q0": [first, second]})

        expected = second.apply(first.apply(flux_wf.envelope()))
        assert isinstance(new_qp.body.elements[0].waveform, Arbitrary)
        np.testing.assert_allclose(new_qp.body.elements[0].waveform.envelope(), expected)

    def test_with_distortions_raises_for_measure_reset_control_bus(self):
        """Test with_distortions raises when a MeasureReset's control_bus has distortions configured.

        The reset_pulse of a MeasureReset is played on control_bus at compile time, outside of the
        QProgram tree with_distortions traverses, so it cannot be distorted here.
        """
        distortion = ExponentialCorrection(tau_exponential=1.0, amp=0.5)
        square_wf = Square(amplitude=1.0, duration=100)

        qp = QProgram()
        with qp.average(1000):
            qp.qblox.measure_reset(
                bus="readout_bus",
                waveform=IQPair(square_wf, square_wf),
                weights=IQPair(I=square_wf, Q=square_wf),
                control_bus="drive_bus",
                reset_pulse=IQPair(square_wf, square_wf),
            )

        with pytest.raises(
            NotImplementedError,
            match=re.escape(
                "Applying pulse distortions to the control bus of a `MeasureReset` (active reset) "
                "operation is not supported, but bus 'drive_bus' has distortions configured."
            ),
        ):
            qp.with_distortions(bus_distortions={"drive_bus": [distortion]})

        # Distortions on the readout bus (the MeasureReset's main `waveform`) are unaffected.
        new_qp = qp.with_distortions(bus_distortions={"readout_bus": [distortion]})
        measure_reset = new_qp.body.elements[0].elements[0]
        assert isinstance(measure_reset.waveform, IQPair)
        assert isinstance(measure_reset.waveform.I, Arbitrary)

    def test_with_calibration_method(self):
        """Test with_bus_mapping method"""
        xgate = IQDrag(amplitude=1.0, duration=40, num_sigmas=4.5, drag_coefficient=-4.5)
        drag_reset = IQDrag(amplitude=0.5, duration=40, num_sigmas=4.5, drag_coefficient=-4.5)
        readout = IQPair(I=Square(1.0, 200), Q=Square(1.0, 200))
        weights = IQPair(I=Square(1.0, 2000), Q=Square(1.0, 2000))

        calibration = Calibration()
        calibration.add_waveform(bus="drive_q0_bus", name="xgate", waveform=xgate)
        calibration.add_waveform(bus="readout_q0_bus", name="readout", waveform=readout)
        calibration.add_weights(bus="readout_q0_bus", name="weights", weights=weights)
        calibration.add_waveform(bus="drive_q0_bus", name="drag_reset", waveform=drag_reset)

        qp = QProgram()
        with qp.average(1000):
            qp.play(bus="drive_q0_bus", waveform="xgate")
            qp.qblox.play(bus="drive_q0_bus", waveform="xgate", wait_time=100)
            qp.qblox.acquire(bus="readout_q0_bus", weights="weights")
            qp.measure(bus="readout_q0_bus", waveform="readout", weights=weights)
            qp.measure(bus="readout_q0_bus", waveform=readout, weights="weights")
            qp.measure(bus="readout_q0_bus", waveform="readout", weights="weights")
            qp.quantum_machines.measure(bus="readout_q0_bus", waveform="readout", weights=weights, rotation=np.pi)
            qp.quantum_machines.measure(bus="readout_q0_bus", waveform=readout, weights="weights", rotation=np.pi)
            qp.quantum_machines.measure(bus="readout_q0_bus", waveform="readout", weights="weights", rotation=np.pi)
            qp.qblox.measure_reset(
                bus="readout_q0_bus",
                waveform="readout",
                weights="weights",
                control_bus="drive_q0_bus",
                reset_pulse="drag_reset",
            )

        # Check that qp has named operations
        assert qp.has_calibrated_waveforms_or_weights() is True
        assert isinstance(qp.body.elements[0].elements[0], PlayWithCalibratedWaveform)
        assert qp.body.elements[0].elements[0].waveform == "xgate"
        assert isinstance(qp.body.elements[0].elements[1], PlayWithCalibratedWaveform)
        assert qp.body.elements[0].elements[1].waveform == "xgate"
        assert isinstance(qp.body.elements[0].elements[2], AcquireWithCalibratedWeights)
        assert qp.body.elements[0].elements[2].weights == "weights"
        assert isinstance(qp.body.elements[0].elements[3], MeasureWithCalibratedWaveform)
        assert qp.body.elements[0].elements[3].waveform == "readout"
        assert isinstance(qp.body.elements[0].elements[4], MeasureWithCalibratedWeights)
        assert qp.body.elements[0].elements[4].weights == "weights"
        assert isinstance(qp.body.elements[0].elements[5], MeasureWithCalibratedWaveformWeights)
        assert qp.body.elements[0].elements[5].waveform == "readout"
        assert qp.body.elements[0].elements[5].weights == "weights"
        assert isinstance(qp.body.elements[0].elements[6], MeasureWithCalibratedWaveform)
        assert qp.body.elements[0].elements[6].waveform == "readout"
        assert isinstance(qp.body.elements[0].elements[7], MeasureWithCalibratedWeights)
        assert qp.body.elements[0].elements[7].weights == "weights"
        assert isinstance(qp.body.elements[0].elements[8], MeasureWithCalibratedWaveformWeights)
        assert qp.body.elements[0].elements[8].waveform == "readout"
        assert qp.body.elements[0].elements[8].weights == "weights"
        assert isinstance(qp.body.elements[0].elements[9], MeasureResetCalibrated)
        assert qp.body.elements[0].elements[9].waveform == "readout"
        assert qp.body.elements[0].elements[9].weights == "weights"
        assert qp.body.elements[0].elements[9].control_bus == "drive_q0_bus"
        assert qp.body.elements[0].elements[9].reset_pulse == "drag_reset"

        new_qp = qp.with_calibration(calibration=calibration)

        # Check that qp remain unchanged
        assert qp.has_calibrated_waveforms_or_weights() is True
        assert isinstance(qp.body.elements[0].elements[0], PlayWithCalibratedWaveform)
        assert qp.body.elements[0].elements[0].waveform == "xgate"
        assert isinstance(qp.body.elements[0].elements[1], PlayWithCalibratedWaveform)
        assert qp.body.elements[0].elements[1].waveform == "xgate"
        assert isinstance(qp.body.elements[0].elements[2], AcquireWithCalibratedWeights)
        assert qp.body.elements[0].elements[2].weights == "weights"
        assert isinstance(qp.body.elements[0].elements[3], MeasureWithCalibratedWaveform)
        assert qp.body.elements[0].elements[3].waveform == "readout"
        assert isinstance(qp.body.elements[0].elements[4], MeasureWithCalibratedWeights)
        assert qp.body.elements[0].elements[4].weights == "weights"
        assert isinstance(qp.body.elements[0].elements[5], MeasureWithCalibratedWaveformWeights)
        assert qp.body.elements[0].elements[5].waveform == "readout"
        assert qp.body.elements[0].elements[5].weights == "weights"
        assert isinstance(qp.body.elements[0].elements[6], MeasureWithCalibratedWaveform)
        assert qp.body.elements[0].elements[6].waveform == "readout"
        assert isinstance(qp.body.elements[0].elements[7], MeasureWithCalibratedWeights)
        assert qp.body.elements[0].elements[7].weights == "weights"
        assert isinstance(qp.body.elements[0].elements[8], MeasureWithCalibratedWaveformWeights)
        assert qp.body.elements[0].elements[8].waveform == "readout"
        assert qp.body.elements[0].elements[8].weights == "weights"
        assert isinstance(qp.body.elements[0].elements[9], MeasureResetCalibrated)
        assert qp.body.elements[0].elements[9].waveform == "readout"
        assert qp.body.elements[0].elements[9].weights == "weights"
        assert qp.body.elements[0].elements[9].control_bus == "drive_q0_bus"
        assert qp.body.elements[0].elements[9].reset_pulse == "drag_reset"

        # Check that new_qp has no named operations
        assert new_qp.has_calibrated_waveforms_or_weights() is False
        assert isinstance(new_qp.body.elements[0].elements[0], Play)
        assert isinstance(new_qp.body.elements[0].elements[1], Play)
        assert isinstance(new_qp.body.elements[0].elements[2], Acquire)
        assert isinstance(new_qp.body.elements[0].elements[3], Measure)
        assert isinstance(new_qp.body.elements[0].elements[4], Measure)
        assert isinstance(new_qp.body.elements[0].elements[5], Measure)
        assert isinstance(new_qp.body.elements[0].elements[6], Measure)
        assert isinstance(new_qp.body.elements[0].elements[7], Measure)
        assert isinstance(new_qp.body.elements[0].elements[8], Measure)
        assert isinstance(new_qp.body.elements[0].elements[9], MeasureReset)

    def test_with_calibration_method_block(self):
        """Test with_calibration block method"""
        drag_reset = IQDrag(amplitude=0.5, duration=40, num_sigmas=4.5, drag_coefficient=-4.5)
        readout = IQPair(I=Square(1.0, 200), Q=Square(1.0, 200))
        weights = IQPair(I=Square(1.0, 2000), Q=Square(1.0, 2000))

        calibration = Calibration()
        calibration.add_waveform(bus="readout", name="readout", waveform=readout)
        calibration.add_weights(bus="readout", name="weights", weights=weights)
        calibration.add_waveform(bus="drive", name="drag_reset", waveform=drag_reset)

        measure_qp_block = QProgram()
        measure_qp_block.qblox.measure_reset(
            bus="readout", waveform="readout", weights="weights", control_bus="drive", reset_pulse="drag_reset"
        )
        calibration.add_block("reset", measure_qp_block.body)
        reset_block = calibration.get_block(name="reset")

        qp = QProgram()
        with qp.average(1000):
            qp.insert_block(reset_block)

        assert qp.has_calibrated_waveforms_or_weights() is True
        assert isinstance(qp.body.elements[0].elements[0], MeasureResetCalibrated)
        assert qp.body.elements[0].elements[0].waveform == "readout"
        assert qp.body.elements[0].elements[0].weights == "weights"
        assert qp.body.elements[0].elements[0].control_bus == "drive"
        assert qp.body.elements[0].elements[0].reset_pulse == "drag_reset"

        new_qp = qp.with_calibration(calibration=calibration)

        assert isinstance(new_qp.body.elements[0].elements[0], MeasureReset)

    def test_with_calibration_keeps_measure_reset_padding_after_measure(self):
        calibration = Calibration()
        calibration.add_waveform(bus="readout", name="readout", waveform=IQPair(I=Square(1.0, 200), Q=Square(1.0, 200)))
        calibration.add_weights(bus="readout", name="weights", weights=IQPair(I=Square(1.0, 2000), Q=Square(1.0, 2000)))
        calibration.add_waveform(
            bus="drive", name="drag_reset", waveform=IQDrag(amplitude=0.5, duration=40, num_sigmas=4.5, drag_coefficient=-4.5)
        )

        qp = QProgram()
        qp.qblox.measure_reset(
            bus="readout",
            waveform="readout",
            weights="weights",
            control_bus="drive",
            reset_pulse="drag_reset",
            padding_after_measure=1000,
        )

        new_qp = qp.with_calibration(calibration=calibration)

        assert isinstance(new_qp.body.elements[0], MeasureReset)
        assert new_qp.body.elements[0].padding_after_measure == 1000

    def test_average_method(self):
        """Test acquire_loop method"""
        qp = QProgram()
        with qp.average(shots=1000) as loop:
            # __enter__
            assert isinstance(loop, Average)
            assert loop.shots == 1000
            assert qp._active_block is loop
        # __exit__
        assert len(qp._body.elements) == 1
        assert qp._body.elements[0] is loop
        assert qp._active_block is qp._body

    def test_play_method(self):
        """Test play method"""
        one_wf = Square(amplitude=1.0, duration=40)
        zero_wf = Square(amplitude=0.0, duration=40)
        qp = QProgram()
        qp.play(bus="flux", waveform=one_wf)
        qp.play(bus="drive", waveform=IQPair(I=one_wf, Q=zero_wf))

        assert len(qp._active_block.elements) == 2
        assert len(qp._body.elements) == 2
        assert isinstance(qp._body.elements[0], Play)
        assert qp._body.elements[0].bus == "flux"
        assert np.equal(qp._body.elements[0].waveform, one_wf)
        assert isinstance(qp._body.elements[1], Play)
        assert qp._body.elements[1].bus == "drive"
        assert np.equal(qp._body.elements[1].waveform.I, one_wf)
        assert np.equal(qp._body.elements[1].waveform.Q, zero_wf)

    def test_wait_method(self):
        """Test wait method"""
        qp = QProgram()
        qp.wait(bus="drive", duration=100)

        assert len(qp._active_block.elements) == 1
        assert len(qp._body.elements) == 1
        assert isinstance(qp._body.elements[0], Wait)
        assert qp._body.elements[0].bus == "drive"
        assert qp._body.elements[0].duration == 100

    def test_wait_trigger_method(self):
        """Test wait trigger method"""
        qp = QProgram()
        qp.wait_trigger(bus="flux_1", duration=100)
        qp.wait_trigger(bus="flux_2", duration=100, port=1)

        assert len(qp._active_block.elements) == 2
        assert len(qp._body.elements) == 2
        assert isinstance(qp._body.elements[0], WaitTrigger)
        assert qp._body.elements[0].bus == "flux_1"
        assert qp._body.elements[0].duration == 100
        assert qp._body.elements[0].port == None

        assert isinstance(qp._body.elements[1], WaitTrigger)
        assert qp._body.elements[1].bus == "flux_2"
        assert qp._body.elements[1].duration == 100
        assert qp._body.elements[1].port == 1

    def test_wait_trigger_method_with_bus_mapping(self):
        """Test wait trigger method with bus mapping remaps the wait_trigger buses."""
        qp = QProgram()
        qp.wait_trigger(bus="flux_1", duration=100)
        qp.wait_trigger(bus="flux_2", duration=100, port=1)

        new_qp = qp.with_bus_mapping(bus_mapping={"flux_1": "flux_x", "flux_2": "flux_z"})
        assert len(new_qp._active_block.elements) == 2
        assert len(new_qp._body.elements) == 2
        assert isinstance(new_qp._body.elements[0], WaitTrigger)
        assert new_qp._body.elements[0].bus == "flux_x"
        assert new_qp._body.elements[0].duration == 100
        assert new_qp._body.elements[0].port == None

        assert isinstance(new_qp._body.elements[1], WaitTrigger)
        assert new_qp._body.elements[1].bus == "flux_z"
        assert new_qp._body.elements[1].duration == 100
        assert new_qp._body.elements[1].port == 1

    def test_measure_method(self):
        """Test measure method"""
        one_wf = Square(amplitude=1.0, duration=40)
        zero_wf = Square(amplitude=0.0, duration=40)
        qp = QProgram()
        qp.measure(bus="readout", waveform=IQPair(one_wf, zero_wf), weights=IQPair(one_wf, zero_wf))

        assert len(qp._active_block.elements) == 1
        assert len(qp._body.elements) == 1
        assert isinstance(qp._body.elements[0], Measure)
        assert qp._body.elements[0].bus == "readout"
        assert np.equal(qp._body.elements[0].waveform.I, one_wf)
        assert np.equal(qp._body.elements[0].waveform.Q, zero_wf)
        assert np.equal(qp._body.elements[0].weights.I, one_wf)
        assert np.equal(qp._body.elements[0].weights.Q, zero_wf)
        assert qp.qblox.weight_duration == {"readout": [40]}

    def test_acquire_method(self):
        """Test acquire method"""
        one_wf = Square(amplitude=1.0, duration=40)
        zero_wf = Square(amplitude=0.0, duration=40)
        qp = QProgram()
        qp.qblox.acquire(bus="readout", weights=IQPair(I=one_wf, Q=zero_wf))

        assert len(qp._active_block.elements) == 1
        assert len(qp._body.elements) == 1
        assert isinstance(qp._body.elements[0], Acquire)
        assert qp._body.elements[0].bus == "readout"
        assert np.equal(qp._body.elements[0].weights.I, one_wf)
        assert np.equal(qp._body.elements[0].weights.Q, zero_wf)

    def test_weight_duration_single_acquisition(self):
        """A single acquire populates the bus list with one entry."""
        weights_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qp = QProgram()
        qp.qblox.acquire(bus="readout", weights=weights_wf)
        assert qp.qblox.weight_duration == {"readout": [120]}

    def test_weight_duration_multiple_acquisitions_same_bus(self):
        """Multiple acquires on the same bus append to the list in order."""
        w1 = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        w2 = IQPair(I=Square(amplitude=1.0, duration=200), Q=Square(amplitude=0.0, duration=200))
        qp = QProgram()
        qp.qblox.acquire(bus="readout", weights=w1)
        qp.qblox.acquire(bus="readout", weights=w2)
        assert qp.qblox.weight_duration == {"readout": [120, 200]}

    def test_weight_duration_multiple_buses(self):
        """Different buses have independent lists."""
        w1 = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        w2 = IQPair(I=Square(amplitude=1.0, duration=200), Q=Square(amplitude=0.0, duration=200))
        qp = QProgram()
        qp.qblox.acquire(bus="readout_a", weights=w1)
        qp.qblox.acquire(bus="readout_b", weights=w2)
        assert qp.qblox.weight_duration == {"readout_a": [120], "readout_b": [200]}

    def test_qdac_methods(self):
        """Test acquire method"""
        one_wf = Square(amplitude=1.0, duration=40)
        qp = QProgram()
        qp.qdac.play(bus="flux", waveform=one_wf, dwell=2, delay=0, repetitions=100)

        assert len(qp._active_block.elements) == 1
        assert len(qp._body.elements) == 1
        assert isinstance(qp._body.elements[0], Play)
        assert qp._body.elements[0].bus == "flux"
        assert np.equal(qp._body.elements[0].waveform, one_wf)

    def test_sync_method(self):
        """Test sync method"""
        qp = QProgram()
        qp.sync(buses=["drive", "flux"])

        assert len(qp._active_block.elements) == 1
        assert len(qp._body.elements) == 1
        assert isinstance(qp._body.elements[0], Sync)
        assert qp._body.elements[0].buses == ["drive", "flux"]

    def test_reset_phase(self):
        """Test reset_nco_phase method"""
        qp = QProgram()
        qp.reset_phase(bus="drive")

        assert len(qp._active_block.elements) == 1
        assert len(qp._body.elements) == 1
        assert isinstance(qp._body.elements[0], ResetPhase)
        assert qp._body.elements[0].bus == "drive"

    def test_set_phase(self):
        """Test set_nco_phase method"""
        qp = QProgram()
        qp.set_phase(bus="drive", phase=2 * np.pi)

        assert len(qp._active_block.elements) == 1
        assert len(qp._body.elements) == 1
        assert isinstance(qp._body.elements[0], SetPhase)
        assert qp._body.elements[0].bus == "drive"
        assert qp._body.elements[0].phase == 2 * np.pi

    def test_set_frequency(self):
        """Test set_nco_frequency method"""
        qp = QProgram()
        qp.set_frequency(bus="drive", frequency=1e6)

        assert len(qp._active_block.elements) == 1
        assert len(qp._body.elements) == 1
        assert isinstance(qp._body.elements[0], SetFrequency)
        assert qp._body.elements[0].bus == "drive"
        assert qp._body.elements[0].frequency == 1e6

    def test_set_gain(self):
        """Test set_awg_gain method"""
        qp = QProgram()
        qp.set_gain(bus="drive", gain=1.0)

        assert len(qp._active_block.elements) == 1
        assert len(qp._body.elements) == 1
        assert isinstance(qp._body.elements[0], SetGain)
        assert qp._body.elements[0].bus == "drive"
        assert qp._body.elements[0].gain == 1.0

    def test_set_offset(self):
        """Test set_awg_offset method"""
        qp = QProgram()
        qp.set_offset(bus="drive", offset_path0=1.0, offset_path1=0.0)

        assert len(qp._active_block.elements) == 1
        assert len(qp._body.elements) == 1
        assert isinstance(qp._body.elements[0], SetOffset)
        assert qp._body.elements[0].bus == "drive"
        assert qp._body.elements[0].offset_path0 == 1.0
        assert qp._body.elements[0].offset_path1 == 0.0

    def test_with_crosstalk_multi_variable_offset(self):
        """Test with_crosstalk_qblox covers the multi-variable branch in handle_offset
        and handle_gain when len(variable_list) > 1."""
        # Build a 2x2 crosstalk matrix between flux_bus_0 and flux_bus_1
        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)

        # Test handle_offset
        qp = QProgram()
        offset_0 = qp.variable(label="offset_0", domain=Domain.Voltage)
        offset_1 = qp.variable(label="offset_1", domain=Domain.Voltage)

        # Nested loops
        with qp.for_loop(variable=offset_0, start=0.0, stop=0.5, step=0.1):
            with qp.for_loop(variable=offset_1, start=0.0, stop=0.5, step=0.1):
                qp.set_offset(bus="flux_bus_0", offset_path0=offset_0, offset_path1=0.0)
                qp.set_offset(bus="flux_bus_1", offset_path0=offset_1, offset_path1=0.0)

        new_qp = qp.with_crosstalk_qblox(crosstalk)
        assert new_qp is not None

        # Test handle_gain
        qp2 = QProgram()
        gain_0 = qp2.variable(label="gain_0", domain=Domain.Voltage)
        gain_1 = qp2.variable(label="gain_1", domain=Domain.Voltage)

        with qp2.for_loop(variable=gain_0, start=0.0, stop=0.5, step=0.1):
            with qp2.for_loop(variable=gain_1, start=0.0, stop=0.5, step=0.1):
                qp2.set_gain(bus="flux_bus_0", gain=gain_0)
                qp2.set_gain(bus="flux_bus_1", gain=gain_1)

        new_qp2 = qp2.with_crosstalk_qblox(crosstalk)
        assert new_qp2 is not None

    def test_with_crosstalk_non_linear(self):
        """Test with_crosstalk_qblox covers the non-linear implementation."""
        # Build a 2x2 crosstalk matrix between flux_bus_0 and flux_bus_1
        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)
        non_linear_crosstalk = NonLinearCrosstalkMatrix.from_linear(crosstalk)
        non_linear_crosstalk.set_non_linear_params("flux2", "flux1", beta_c=0.8, amplitude=0.5)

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

        new_qp = qp.with_crosstalk_qblox(non_linear_crosstalk)
        assert new_qp is not None

        assert isinstance(new_qp.body.elements[0], SetOffset)
        assert math.isclose(new_qp.body.elements[0].offset_path0, 0.0)
        assert new_qp.body.elements[0].bus == "flux1"
        assert isinstance(new_qp.body.elements[1], SetOffset)
        assert math.isclose(new_qp.body.elements[1].offset_path0, 0.0)
        assert new_qp.body.elements[1].bus == "flux2"
        assert isinstance(new_qp.body.elements[2], Wait)
        assert new_qp.body.elements[2].bus == "drive"
        assert isinstance(new_qp.body.elements[3], Wait)
        assert new_qp.body.elements[3].bus == "flux1"
        assert isinstance(new_qp.body.elements[4], Wait)
        assert new_qp.body.elements[4].bus == "flux2"
        assert isinstance(new_qp.body.elements[5], SetGain)
        assert math.isclose(new_qp.body.elements[5].gain, 0.3471177904070214)
        assert new_qp.body.elements[5].bus == "flux1"
        assert isinstance(new_qp.body.elements[6], Play)
        assert isinstance(new_qp.body.elements[6].waveform, Square)
        assert new_qp.body.elements[6].bus == "flux1"
        #Check that Square pulses are normalized
        assert math.isclose(new_qp.body.elements[6].waveform.amplitude, 1.0)
        assert isinstance(new_qp.body.elements[7], SetGain)
        assert new_qp.body.elements[7].bus == "flux2"
        assert math.isclose(new_qp.body.elements[7].gain, 0.5442355808140428)
        assert isinstance(new_qp.body.elements[8], Play)
        assert isinstance(new_qp.body.elements[8].waveform, Square)
        assert new_qp.body.elements[8].bus == "flux2"
        assert isinstance(new_qp.body.elements[9], Play)
        assert new_qp.body.elements[9].bus == "drive"
        assert isinstance(new_qp.body.elements[10], Sync)
        assert new_qp.body.elements[10].buses == ["drive", "readout"]
        assert isinstance(new_qp.body.elements[11], Measure)
        assert new_qp.body.elements[11].bus == "readout"
        assert isinstance(new_qp.body.elements[12], Sync)
        # Repeat loop for second iteration
        assert isinstance(new_qp.body.elements[13], SetOffset)
        assert math.isclose(new_qp.body.elements[13].offset_path0,0.3471177904070214)
        assert new_qp.body.elements[13].bus == "flux1"
        assert isinstance(new_qp.body.elements[14], SetOffset)
        assert math.isclose(new_qp.body.elements[14].offset_path0, 0.5442355808140428)
        assert new_qp.body.elements[14].bus == "flux2"
        assert isinstance(new_qp.body.elements[15], Wait)
        assert new_qp.body.elements[15].bus == "drive"
        assert isinstance(new_qp.body.elements[16], Wait)
        assert new_qp.body.elements[16].bus == "flux1"
        assert isinstance(new_qp.body.elements[17], Wait)
        assert new_qp.body.elements[17].bus == "flux2"
        assert isinstance(new_qp.body.elements[18], SetGain)
        assert math.isclose(new_qp.body.elements[18].gain,0.08143146795214351)
        assert new_qp.body.elements[18].bus == "flux1"
        assert isinstance(new_qp.body.elements[19], Play)
        assert isinstance(new_qp.body.elements[19].waveform, Square)
        assert new_qp.body.elements[19].bus == "flux1"
        #Check that Square pulses are normalized
        assert math.isclose(new_qp.body.elements[19].waveform.amplitude, 1.0)
        assert isinstance(new_qp.body.elements[20], SetGain)
        assert new_qp.body.elements[20].bus == "flux2"
        assert math.isclose(new_qp.body.elements[20].gain, 0.012862935904286998)
        assert isinstance(new_qp.body.elements[21], Play)
        assert isinstance(new_qp.body.elements[21].waveform, Square)
        assert new_qp.body.elements[21].bus == "flux2"
        assert isinstance(new_qp.body.elements[22], Play)
        assert new_qp.body.elements[22].bus == "drive"
        assert isinstance(new_qp.body.elements[23], Sync)
        assert new_qp.body.elements[23].buses == ["drive", "readout"]
        assert isinstance(new_qp.body.elements[24], Measure)
        assert new_qp.body.elements[24].bus == "readout"
        assert isinstance(new_qp.body.elements[25], Sync)

    def test_with_crosstalk_non_linear_set_offset_after_loop(self):
        """Test with_crosstalk_qblox covers the non-linear implementation repeating consecutive offsets and plays."""
        # Build a 2x2 crosstalk matrix between flux_bus_0 and flux_bus_1
        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)
        non_linear_crosstalk = NonLinearCrosstalkMatrix.from_linear(crosstalk)
        non_linear_crosstalk.set_non_linear_params("flux2", "flux1", beta_c=0.8, amplitude=0.5)

        square_wf = Square(amplitude=0.1, duration=50)
        square_iq = IQPair(I=square_wf, Q=square_wf)
        qp = QProgram()
        offset = qp.variable(label="offset", domain=Domain.Voltage)
        with qp.for_loop(variable=offset, start=0, stop=0.9, step=0.1):
            qp.set_offset(bus="flux1", offset_path0=offset)
            qp.set_offset(bus="flux2", offset_path0=0.1)
            qp.play(bus="drive", waveform=square_iq)
            qp.sync(["drive", "readout"])
            qp.measure(bus="readout", waveform=square_iq, weights=square_iq)
        qp.set_offset(bus="flux1", offset_path0=0)
        qp.set_offset(bus="flux2", offset_path0=0)

        new_qp = qp.with_crosstalk_qblox(non_linear_crosstalk)
        assert new_qp is not None
        # FIRST ITERATION
        assert isinstance(new_qp.body.elements[0], SetOffset)
        assert math.isclose(new_qp.body.elements[0].offset_path0, 0.05)
        assert new_qp.body.elements[0].bus == "flux1"
        assert isinstance(new_qp.body.elements[1], SetOffset)
        assert math.isclose(new_qp.body.elements[1].offset_path0, 0.1)
        assert new_qp.body.elements[1].bus == "flux2"
        assert isinstance(new_qp.body.elements[2], Play)
        assert new_qp.body.elements[2].bus == "drive"
        assert isinstance(new_qp.body.elements[3], Sync)
        assert new_qp.body.elements[3].buses == ["drive", "readout"]
        assert isinstance(new_qp.body.elements[4], Measure)
        assert new_qp.body.elements[4].bus == "readout"
        assert isinstance(new_qp.body.elements[5], Sync)
        # LAST ITERATION
        assert isinstance(new_qp.body.elements[54], SetOffset)
        assert math.isclose(new_qp.body.elements[54].offset_path0, 0.7028822095929785)
        assert new_qp.body.elements[54].bus == "flux1"
        assert isinstance(new_qp.body.elements[55], SetOffset)
        assert math.isclose(new_qp.body.elements[55].offset_path0, 0.05576441918595704)
        assert new_qp.body.elements[55].bus == "flux2"
        assert isinstance(new_qp.body.elements[56], Play)
        assert new_qp.body.elements[56].bus == "drive"
        assert isinstance(new_qp.body.elements[57], Sync)
        assert new_qp.body.elements[57].buses == ["drive", "readout"]
        assert isinstance(new_qp.body.elements[58], Measure)
        assert new_qp.body.elements[58].bus == "readout"
        assert isinstance(new_qp.body.elements[59], Sync)
        # FINISHING OFFSETS TO 0
        assert isinstance(new_qp.body.elements[60], SetOffset)
        assert math.isclose(new_qp.body.elements[60].offset_path0, 0.0)
        assert new_qp.body.elements[60].bus == "flux1"
        assert isinstance(new_qp.body.elements[61], SetOffset)
        assert math.isclose(new_qp.body.elements[61].offset_path0, 0.0)
        assert new_qp.body.elements[61].bus == "flux2"

    def test_with_crosstalk_non_linear_offset_loop_after_offset_loop(self):
        """Test with_crosstalk_qblox covers the non-linear implementation repeating consecutive offsets and plays."""
        # Build a 2x2 crosstalk matrix between flux_bus_0 and flux_bus_1
        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)
        non_linear_crosstalk = NonLinearCrosstalkMatrix.from_linear(crosstalk)
        non_linear_crosstalk.set_non_linear_params("flux2", "flux1", beta_c=0.8, amplitude=0.5)

        square_wf = Square(amplitude=0.1, duration=50)
        square_iq = IQPair(I=square_wf, Q=square_wf)
        qp = QProgram()
        offset = qp.variable(label="offset", domain=Domain.Voltage)
        with qp.for_loop(variable=offset, start=0, stop=0.9, step=0.1):
            qp.set_offset(bus="flux1", offset_path0=offset)
            qp.set_offset(bus="flux2", offset_path0=0.1)
            qp.play(bus="drive", waveform=square_iq)
            qp.sync(["drive", "readout"])
            qp.measure(bus="readout", waveform=square_iq, weights=square_iq)
        with qp.for_loop(variable=offset, start=0.9, stop=0, step=-0.1):
            qp.set_offset(bus="flux1", offset_path0=offset)
            qp.set_offset(bus="flux2", offset_path0=0.1)
            qp.play(bus="drive", waveform=square_iq)
            qp.sync(["drive", "readout"])
            qp.measure(bus="readout", waveform=square_iq, weights=square_iq)

        new_qp = qp.with_crosstalk_qblox(non_linear_crosstalk)
        assert new_qp is not None
        # FIRST ITERATION FIRST LOOP
        assert isinstance(new_qp.body.elements[0], SetOffset)
        assert math.isclose(new_qp.body.elements[0].offset_path0, 0.05)
        assert new_qp.body.elements[0].bus == "flux1"
        assert isinstance(new_qp.body.elements[1], SetOffset)
        assert math.isclose(new_qp.body.elements[1].offset_path0, 0.1)
        assert new_qp.body.elements[1].bus == "flux2"
        assert isinstance(new_qp.body.elements[2], Play)
        assert new_qp.body.elements[2].bus == "drive"
        assert isinstance(new_qp.body.elements[3], Sync)
        assert new_qp.body.elements[3].buses == ["drive", "readout"]
        assert isinstance(new_qp.body.elements[4], Measure)
        assert new_qp.body.elements[4].bus == "readout"
        assert isinstance(new_qp.body.elements[5], Sync)
        # LAST ITERATION FIRST LOOP
        assert isinstance(new_qp.body.elements[54], SetOffset)
        assert math.isclose(new_qp.body.elements[54].offset_path0, 0.7028822095929785)
        assert new_qp.body.elements[54].bus == "flux1"
        assert isinstance(new_qp.body.elements[55], SetOffset)
        assert math.isclose(new_qp.body.elements[55].offset_path0, 0.05576441918595704)
        assert new_qp.body.elements[55].bus == "flux2"
        assert isinstance(new_qp.body.elements[56], Play)
        assert new_qp.body.elements[56].bus == "drive"
        assert isinstance(new_qp.body.elements[57], Sync)
        assert new_qp.body.elements[57].buses == ["drive", "readout"]
        assert isinstance(new_qp.body.elements[58], Measure)
        assert new_qp.body.elements[58].bus == "readout"
        assert isinstance(new_qp.body.elements[59], Sync)
        # FIRST ITERATION SECOND LOOP
        assert isinstance(new_qp.body.elements[60], SetOffset)
        assert math.isclose(new_qp.body.elements[60].offset_path0, 0.7028822095929785)
        assert new_qp.body.elements[60].bus == "flux1"
        assert isinstance(new_qp.body.elements[61], SetOffset)
        assert math.isclose(new_qp.body.elements[61].offset_path0, 0.05576441918595704)
        assert new_qp.body.elements[61].bus == "flux2"
        assert isinstance(new_qp.body.elements[62], Play)
        assert new_qp.body.elements[62].bus == "drive"
        assert isinstance(new_qp.body.elements[63], Sync)
        assert new_qp.body.elements[63].buses == ["drive", "readout"]
        assert isinstance(new_qp.body.elements[64], Measure)
        assert new_qp.body.elements[64].bus == "readout"
        assert isinstance(new_qp.body.elements[65], Sync)
        # LAST ITERATION SECOND LOOP
        assert isinstance(new_qp.body.elements[114], SetOffset)
        assert math.isclose(new_qp.body.elements[114].offset_path0, 0.05)
        assert new_qp.body.elements[114].bus == "flux1"
        assert isinstance(new_qp.body.elements[115], SetOffset)
        assert math.isclose(new_qp.body.elements[115].offset_path0, 0.1)
        assert new_qp.body.elements[115].bus == "flux2"
        assert isinstance(new_qp.body.elements[116], Play)
        assert new_qp.body.elements[116].bus == "drive"
        assert isinstance(new_qp.body.elements[117], Sync)
        assert new_qp.body.elements[117].buses == ["drive", "readout"]
        assert isinstance(new_qp.body.elements[118], Measure)
        assert new_qp.body.elements[118].bus == "readout"
        assert isinstance(new_qp.body.elements[119], Sync)

    def test_with_crosstalk_non_linear_repeat_offset_play(self):
        """Test with_crosstalk_qblox covers the non-linear implementation repeating consecutive offsets and plays."""
        # Build a 2x2 crosstalk matrix between flux_bus_0 and flux_bus_1
        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)
        non_linear_crosstalk = NonLinearCrosstalkMatrix.from_linear(crosstalk)
        non_linear_crosstalk.set_non_linear_params("flux2", "flux1", beta_c=0.8, amplitude=0.5)

        square_wf = Square(amplitude=0.1, duration=50)
        square_iq = IQPair(I=square_wf, Q=square_wf)
        qp = QProgram()
        offset = qp.variable(label="offset", domain=Domain.Voltage)
        with qp.for_loop(variable=offset, start=0, stop=0.1, step=0.08):
            qp.set_offset(bus="flux1", offset_path0=offset)
            qp.wait(bus="drive", duration=10)
            qp.wait(bus="flux1", duration=10)
            qp.wait(bus="flux2", duration=10)
            qp.set_offset(bus="flux1", offset_path0=0.1)
            qp.wait(bus="drive", duration=10)
            qp.wait(bus="flux1", duration=10)
            qp.wait(bus="flux2", duration=10)
            qp.play(bus="flux1", waveform=square_wf)
            qp.play(bus="flux1", waveform=square_wf)
            qp.play(bus="drive", waveform=square_iq)
            qp.sync(["drive", "readout"])
            qp.measure(bus="readout", waveform=square_iq, weights=square_iq)

        new_qp = qp.with_crosstalk_qblox(non_linear_crosstalk)
        assert new_qp is not None

        assert isinstance(new_qp.body.elements[0], SetOffset)
        assert math.isclose(new_qp.body.elements[0].offset_path0, 0.0)
        assert new_qp.body.elements[0].bus == "flux1"
        assert isinstance(new_qp.body.elements[1], SetOffset)
        assert math.isclose(new_qp.body.elements[1].offset_path0, 0.0)
        assert new_qp.body.elements[1].bus == "flux2"
        assert isinstance(new_qp.body.elements[2], Wait)
        assert new_qp.body.elements[2].bus == "drive"
        assert isinstance(new_qp.body.elements[3], Wait)
        assert new_qp.body.elements[3].bus == "flux1"
        assert isinstance(new_qp.body.elements[4], Wait)
        assert new_qp.body.elements[4].bus == "flux2"
        # New offsets are called after waits
        assert isinstance(new_qp.body.elements[5], SetOffset)
        assert math.isclose(new_qp.body.elements[5].offset_path0, 0.3471177904070214)
        assert new_qp.body.elements[5].bus == "flux1"
        assert isinstance(new_qp.body.elements[6], SetOffset)
        assert math.isclose(new_qp.body.elements[6].offset_path0, 0.5442355808140428)
        assert new_qp.body.elements[6].bus == "flux2"
        assert isinstance(new_qp.body.elements[7], Wait)
        assert new_qp.body.elements[7].bus == "drive"
        assert isinstance(new_qp.body.elements[8], Wait)
        assert new_qp.body.elements[8].bus == "flux1"
        assert isinstance(new_qp.body.elements[9], Wait)
        assert new_qp.body.elements[9].bus == "flux2"
        assert isinstance(new_qp.body.elements[10], SetGain)
        assert math.isclose(new_qp.body.elements[10].gain, 0.08143146795214351)
        assert new_qp.body.elements[10].bus == "flux1"
        assert isinstance(new_qp.body.elements[11], Play)
        assert isinstance(new_qp.body.elements[11].waveform, Square)
        assert new_qp.body.elements[11].bus == "flux1"
        #Check that Square pulses are normalized
        assert math.isclose(new_qp.body.elements[11].waveform.amplitude, 1.0)
        assert isinstance(new_qp.body.elements[12], SetGain)
        assert new_qp.body.elements[12].bus == "flux2"
        assert math.isclose(new_qp.body.elements[12].gain, 0.012862935904286998)
        assert isinstance(new_qp.body.elements[13], Play)
        assert isinstance(new_qp.body.elements[13].waveform, Square)
        # Play structure is repeated (because there's two consecutive plays with the same bus)
        assert isinstance(new_qp.body.elements[14], SetGain)
        assert new_qp.body.elements[14].bus == "flux1"
        assert math.isclose(new_qp.body.elements[14].gain, 0.08143146795214351)
        assert isinstance(new_qp.body.elements[15], Play)
        assert isinstance(new_qp.body.elements[15].waveform, Square)
        assert new_qp.body.elements[15].bus == "flux1"
        assert isinstance(new_qp.body.elements[16], SetGain)
        assert new_qp.body.elements[16].bus == "flux2"
        assert math.isclose(new_qp.body.elements[16].gain, 0.012862935904286998)
        assert isinstance(new_qp.body.elements[17], Play)
        assert isinstance(new_qp.body.elements[17].waveform, Square)
        assert new_qp.body.elements[17].bus == "flux2"
        assert isinstance(new_qp.body.elements[18], Play)
        assert new_qp.body.elements[18].bus == "drive"
        assert isinstance(new_qp.body.elements[19], Sync)
        assert new_qp.body.elements[19].buses == ["drive", "readout"]
        assert isinstance(new_qp.body.elements[20], Measure)
        assert new_qp.body.elements[20].bus == "readout"
        assert isinstance(new_qp.body.elements[21], Sync)
        # The loop repeats itself until 47 iterations,
        # we focus here on the initial offsets being modified and the last point
        assert isinstance(new_qp.body.elements[22], SetOffset)
        assert math.isclose(new_qp.body.elements[22].offset_path0, 0.3471177904070214)
        assert new_qp.body.elements[22].bus == "flux1"
        assert isinstance(new_qp.body.elements[23], SetOffset)
        assert math.isclose(new_qp.body.elements[23].offset_path0, 0.5442355808140428)
        assert new_qp.body.elements[23].bus == "flux2"
        assert isinstance(new_qp.body.elements[24], Wait)
        assert new_qp.body.elements[24].bus == "drive"
        assert isinstance(new_qp.body.elements[25], Wait)
        assert new_qp.body.elements[25].bus == "flux1"
        assert isinstance(new_qp.body.elements[26], Wait)
        assert new_qp.body.elements[26].bus == "flux2"
        # New offsets are called after waits (again)
        assert isinstance(new_qp.body.elements[27], SetOffset)
        assert math.isclose(new_qp.body.elements[27].offset_path0, 0.3471177904070214)
        assert new_qp.body.elements[27].bus == "flux1"
        assert isinstance(new_qp.body.elements[28], SetOffset)
        assert math.isclose(new_qp.body.elements[28].offset_path0, 0.5442355808140428)
        # ...
        assert isinstance(new_qp.body.elements[43], Sync)

    def test_with_crosstalk_non_linear_convert_arbitrary_play(self):
        """Test with_crosstalk_qblox covers the non-linear implementation repeating consecutive offsets and plays."""
        # Build a 2x2 crosstalk matrix between flux_bus_0 and flux_bus_1
        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)
        non_linear_crosstalk = NonLinearCrosstalkMatrix.from_linear(crosstalk)
        non_linear_crosstalk.set_non_linear_params("flux2", "flux1", beta_c=0.8, amplitude=0.5)

        gauss_wf = Gaussian(amplitude=0.1, duration=50, num_sigmas=4)
        square_wf = Square(amplitude=0.1, duration=50)
        square_iq = IQPair(I=square_wf, Q=square_wf)
        qp = QProgram()
        qp.play(bus="flux1", waveform=gauss_wf)
        qp.play(bus="drive", waveform=square_iq)
        qp.sync(["drive", "readout"])
        qp.measure(bus="readout", waveform=square_iq, weights=square_iq)

        new_qp = qp.with_crosstalk_qblox(non_linear_crosstalk)
        assert new_qp is not None
        assert isinstance(new_qp.body.elements[0], SetGain)
        assert math.isclose(new_qp.body.elements[0].gain, 1)
        assert new_qp.body.elements[0].bus == "flux1"
        assert isinstance(new_qp.body.elements[1], SetOffset)
        assert math.isclose(new_qp.body.elements[1].offset_path0, 0.0)
        assert new_qp.body.elements[1].bus == "flux1"
        assert isinstance(new_qp.body.elements[2], Play)
        assert isinstance(new_qp.body.elements[2].waveform, Arbitrary)
        assert new_qp.body.elements[2].bus == "flux1"
        assert isinstance(new_qp.body.elements[3], SetGain)
        assert new_qp.body.elements[3].bus == "flux2"
        assert math.isclose(new_qp.body.elements[3].gain, 1)
        assert isinstance(new_qp.body.elements[4], SetOffset)
        assert new_qp.body.elements[4].bus == "flux2"
        assert math.isclose(new_qp.body.elements[4].offset_path0, 0.0)
        assert isinstance(new_qp.body.elements[5], Play)
        assert isinstance(new_qp.body.elements[5].waveform, Arbitrary)
        assert new_qp.body.elements[5].bus == "flux2"
        assert isinstance(new_qp.body.elements[6], Play)
        assert new_qp.body.elements[6].bus == "drive"
        assert isinstance(new_qp.body.elements[7], Sync)
        assert new_qp.body.elements[7].buses == ["drive", "readout"]
        assert isinstance(new_qp.body.elements[8], Measure)
        assert new_qp.body.elements[8].bus == "readout"
        assert isinstance(new_qp.body.elements[9], Sync)

    def test_with_crosstalk_non_linear_play_before_loop(self):
        """Test with_crosstalk_qblox covers the non-linear implementation playing a pulse before a loop."""
        # Build a 2x2 crosstalk matrix between flux_bus_0 and flux_bus_1
        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)
        non_linear_crosstalk = NonLinearCrosstalkMatrix.from_linear(crosstalk)
        non_linear_crosstalk.set_non_linear_params("flux2", "flux1", beta_c=0.8, amplitude=0.5)

        square_wf = Square(amplitude=0.1, duration=50)
        gauss_wf = Gaussian(amplitude=0.7, duration=50, num_sigmas=4)
        square_iq = IQPair(I=square_wf, Q=square_wf)
        qp = QProgram()
        offset = qp.variable(label="offset", domain=Domain.Voltage)
        qp.play(bus="flux1", waveform=gauss_wf)
        qp.sync()
        with qp.for_loop(variable=offset, start=0, stop=0.1, step=0.08):
            qp.set_offset(bus="flux1", offset_path0=offset)
            qp.play(bus="flux1", waveform=gauss_wf)
            qp.play(bus="drive", waveform=square_iq)
            qp.sync(["drive", "readout"])
            qp.measure(bus="readout", waveform=square_iq, weights=square_iq)

        new_qp = qp.with_crosstalk_qblox(non_linear_crosstalk)
        assert new_qp is not None
        assert isinstance(new_qp.body.elements[0], SetGain)
        assert math.isclose(new_qp.body.elements[0].gain, 1)
        assert new_qp.body.elements[0].bus == "flux1"
        assert isinstance(new_qp.body.elements[1], SetOffset)
        assert math.isclose(new_qp.body.elements[1].offset_path0, 0.0)
        assert new_qp.body.elements[1].bus == "flux1"
        assert isinstance(new_qp.body.elements[2], Play)
        assert isinstance(new_qp.body.elements[2].waveform, Arbitrary)
        assert new_qp.body.elements[2].bus == "flux1"
        assert isinstance(new_qp.body.elements[3], SetGain)
        assert new_qp.body.elements[3].bus == "flux2"
        assert math.isclose(new_qp.body.elements[3].gain, 1)
        assert isinstance(new_qp.body.elements[4], SetOffset)
        assert new_qp.body.elements[4].bus == "flux2"
        assert math.isclose(new_qp.body.elements[4].offset_path0, 0.0)
        assert isinstance(new_qp.body.elements[5], Play)
        assert isinstance(new_qp.body.elements[5].waveform, Arbitrary)
        assert new_qp.body.elements[5].bus == "flux2"
        assert isinstance(new_qp.body.elements[6], Sync)
        # Here the loop begins
        assert isinstance(new_qp.body.elements[7 ], SetOffset)
        assert math.isclose(new_qp.body.elements[7 ].offset_path0, 0.0)
        assert new_qp.body.elements[7 ].bus == "flux1"
        assert isinstance(new_qp.body.elements[8], SetOffset)
        assert math.isclose(new_qp.body.elements[8].offset_path0, 0.0)
        assert isinstance(new_qp.body.elements[9], SetGain)
        assert math.isclose(new_qp.body.elements[9].gain, 1)
        assert new_qp.body.elements[9].bus == "flux1"
        assert isinstance(new_qp.body.elements[10], Play)
        assert isinstance(new_qp.body.elements[10].waveform, Arbitrary)
        assert new_qp.body.elements[10].bus == "flux1"
        assert isinstance(new_qp.body.elements[11], SetGain)
        assert new_qp.body.elements[11].bus == "flux2"
        assert math.isclose(new_qp.body.elements[11].gain, 1)
        assert isinstance(new_qp.body.elements[12], Play)
        assert isinstance(new_qp.body.elements[12].waveform, Arbitrary)
        assert new_qp.body.elements[12].bus == "flux2"
        assert isinstance(new_qp.body.elements[13], Play)
        assert new_qp.body.elements[13].bus == "drive"
        assert isinstance(new_qp.body.elements[14], Sync)
        assert new_qp.body.elements[14].buses == ["drive", "readout"]
        assert isinstance(new_qp.body.elements[15], Measure)
        assert new_qp.body.elements[15].bus == "readout"
        assert isinstance(new_qp.body.elements[16], Sync)
        # ... second iteration of the loop
        assert isinstance(new_qp.body.elements[26], Sync)

    def test_with_crosstalk_non_linear_skips_sync_after_conditional(self):
        """Test with_crosstalk_qblox does not append the usual trailing loop Sync when a flux loop
        iteration's last element is a qp.if_trigger() block: that Conditional already self-times its
        own exit, and a Sync placed right after it would touch the gated bus outside the block, which
        the Qblox pre-pass forbids."""
        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)
        non_linear_crosstalk = NonLinearCrosstalkMatrix.from_linear(crosstalk)
        non_linear_crosstalk.set_non_linear_params("flux2", "flux1", beta_c=0.8, amplitude=0.5)

        square_wf = Square(amplitude=0.1, duration=50)
        qp = QProgram()
        offset = qp.variable(label="offset", domain=Domain.Voltage)
        with qp.for_loop(variable=offset, start=0, stop=0.08, step=0.08):
            qp.set_offset(bus="flux1", offset_path0=offset)
            qp.set_gain(bus="flux2", gain=0.05)
            qp.play(bus="flux1", waveform=square_wf)
            qp.play(bus="flux2", waveform=square_wf)
            with qp.if_trigger(expected_wait_time_ns=2252):
                qp.wait(bus="readout", duration=100)

        new_qp = qp.with_crosstalk_qblox(non_linear_crosstalk)

        # Two iterations of 7 elements each (no Sync inserted between them): SetOffset(flux1),
        # SetOffset(flux2), SetGain(flux1), Play(flux1), SetGain(flux2), Play(flux2), then each
        # iteration's own Conditional.
        assert len(new_qp.body.elements) == 14
        assert isinstance(new_qp.body.elements[6], Conditional)
        assert isinstance(new_qp.body.elements[7], SetOffset)
        assert isinstance(new_qp.body.elements[13], Conditional)
        assert new_qp.body.elements[13].expected_wait_time_ns == 2252

    def test_with_crosstalk_linear_repeated_bus_restarts_flux_vector(self):
        """Test with_crosstalk_qblox restarts the flux vector when a bus is played again on the linear path."""
        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)

        square_wf = Square(amplitude=0.1, duration=40)
        long_square_wf = Square(amplitude=0.1, duration=400)
        qp = QProgram()
        qp.play(bus="flux1", waveform=square_wf)
        qp.play(bus="flux2", waveform=square_wf)
        qp.play(bus="flux1", waveform=long_square_wf)

        new_qp = qp.with_crosstalk_qblox(crosstalk)

        assert len(new_qp.body.elements) == 4
        # First group: flux1 and flux2 played together.
        assert isinstance(new_qp.body.elements[0], Play)
        assert new_qp.body.elements[0].bus == "flux1"
        assert math.isclose(new_qp.body.elements[0].waveform.amplitude, 0.15)
        assert new_qp.body.elements[0].waveform.duration == 40
        assert isinstance(new_qp.body.elements[1], Play)
        assert new_qp.body.elements[1].bus == "flux2"
        assert math.isclose(new_qp.body.elements[1].waveform.amplitude, 0.15)
        assert new_qp.body.elements[1].waveform.duration == 40
        # Second group: repeated flux1 compensated with flux2 back at zero.
        assert isinstance(new_qp.body.elements[2], Play)
        assert new_qp.body.elements[2].bus == "flux2"
        assert math.isclose(new_qp.body.elements[2].waveform.amplitude, 0.05)
        assert new_qp.body.elements[2].waveform.duration == 400
        assert isinstance(new_qp.body.elements[3], Play)
        assert new_qp.body.elements[3].bus == "flux1"
        assert math.isclose(new_qp.body.elements[3].waveform.amplitude, 0.1)
        assert new_qp.body.elements[3].waveform.duration == 400

    def test_with_crosstalk_linear_repeated_bus_keeps_flux_vector_offset(self):
        """Test with_crosstalk_qblox keeps the flux vector when a bus offset is set again on the linear path."""
        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)

        qp = QProgram()
        qp.set_offset(bus="flux1", offset_path0=0.1)
        qp.set_offset(bus="flux2", offset_path0=0.2)
        qp.wait(bus="flux1", duration=100)
        qp.wait(bus="flux2", duration=100)
        qp.set_offset(bus="flux1", offset_path0=0.3)

        new_qp = qp.with_crosstalk_qblox(crosstalk)

        assert len(new_qp.body.elements) == 6
        # First group: flux1 and flux2 set together.
        assert isinstance(new_qp.body.elements[0], SetOffset)
        assert new_qp.body.elements[0].bus == "flux1"
        assert math.isclose(new_qp.body.elements[0].offset_path0, 0.2)
        assert isinstance(new_qp.body.elements[1], SetOffset)
        assert new_qp.body.elements[1].bus == "flux2"
        assert math.isclose(new_qp.body.elements[1].offset_path0, 0.25)
        assert isinstance(new_qp.body.elements[2], Wait)
        assert isinstance(new_qp.body.elements[3], Wait)
        # Second group: the flux vector is maintained, so flux2 persists when flux1 is set again.
        assert isinstance(new_qp.body.elements[4], SetOffset)
        assert new_qp.body.elements[4].bus == "flux2"
        assert math.isclose(new_qp.body.elements[4].offset_path0, 0.35)
        assert isinstance(new_qp.body.elements[5], SetOffset)
        assert new_qp.body.elements[5].bus == "flux1"
        assert math.isclose(new_qp.body.elements[5].offset_path0, 0.4)

    def test_with_crosstalk_linear_repeated_offset_group_is_not_overwritten(self):
        """Test with_crosstalk_qblox keeps each offset group's value when offsets are set again without a wait."""
        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)

        qp = QProgram()
        qp.set_offset(bus="flux1", offset_path0=0.15)
        qp.set_offset(bus="flux2", offset_path0=0.15)
        qp.wait(bus="readout", duration=400)
        qp.sync()
        qp.set_offset(bus="flux1", offset_path0=0.0)
        qp.set_offset(bus="flux2", offset_path0=0.0)
        qp.play(bus="flux1", waveform=Square(amplitude=0.1, duration=40))
        qp.play(bus="flux2", waveform=Square(amplitude=0.1, duration=40))
        qp.set_offset(bus="flux1", offset_path0=0.15)
        qp.set_offset(bus="flux2", offset_path0=0.15)
        qp.wait(bus="readout", duration=400)

        new_qp = qp.with_crosstalk_qblox(crosstalk)

        offsets = [element for element in new_qp.body.elements if isinstance(element, SetOffset)]
        assert [offset.bus for offset in offsets] == ["flux1", "flux2"] * 3
        assert all(math.isclose(offset.offset_path0, 0.225) for offset in offsets[:2])
        assert all(math.isclose(offset.offset_path0, 0.0) for offset in offsets[2:4])
        assert all(math.isclose(offset.offset_path0, 0.225) for offset in offsets[4:])

    def test_with_crosstalk_linear_repeated_bus_keeps_flux_vector_gain(self):
        """Test with_crosstalk_qblox keeps the flux vector when a bus gain is set again on the linear path."""
        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], inverse_xtalk_array)

        qp = QProgram()
        qp.set_gain(bus="flux1", gain=0.1)
        qp.set_gain(bus="flux2", gain=0.2)
        qp.wait(bus="flux1", duration=100)
        qp.wait(bus="flux2", duration=100)
        qp.set_gain(bus="flux1", gain=0.3)

        new_qp = qp.with_crosstalk_qblox(crosstalk)

        assert len(new_qp.body.elements) == 6
        # First group: flux1 and flux2 set together.
        assert isinstance(new_qp.body.elements[0], SetGain)
        assert new_qp.body.elements[0].bus == "flux1"
        assert math.isclose(new_qp.body.elements[0].gain, 0.2)
        assert isinstance(new_qp.body.elements[1], SetGain)
        assert new_qp.body.elements[1].bus == "flux2"
        assert math.isclose(new_qp.body.elements[1].gain, 0.25)
        assert isinstance(new_qp.body.elements[2], Wait)
        assert isinstance(new_qp.body.elements[3], Wait)
        # Second group: the flux vector is maintained, so flux2 persists when flux1 is set again.
        assert isinstance(new_qp.body.elements[4], SetGain)
        assert new_qp.body.elements[4].bus == "flux2"
        assert math.isclose(new_qp.body.elements[4].gain, 0.35)
        assert isinstance(new_qp.body.elements[5], SetGain)
        assert new_qp.body.elements[5].bus == "flux1"
        assert math.isclose(new_qp.body.elements[5].gain, 0.4)

    @pytest.mark.parametrize(
        "crosstalk_type",
        [pytest.param(CrosstalkMatrix, id="linear_path"), pytest.param(NonLinearCrosstalkMatrix, id="non_linear_path")]
    )
    def test_with_crosstalk_qblox_adds_corrected_buses(self, crosstalk_type):
        """Test with_crosstalk_qblox adds the buses of the elements added to `qprogram.buses`."""
        inverse_xtalk_array = np.linalg.inv([[1, 0.5], [0.5, 1]])
        crosstalk = crosstalk_type.from_array(["flux1", "flux2"], inverse_xtalk_array)

        qp = QProgram()
        qp.set_offset(bus="flux1", offset_path0=0.15)
        qp.wait(bus="flux1", duration=50)

        new_qp = qp.with_crosstalk_qblox(crosstalk)
        assert new_qp.buses == {"flux1", "flux2"}

        qp = QProgram()
        qp.play(bus="flux1", waveform=Square(0.1, 50))

        new_qp = qp.with_crosstalk_qblox(crosstalk)
        assert new_qp.buses == {"flux1", "flux2"}

    @staticmethod
    def _for_loop_steps(block):
        """All ForLoop step values (including those inside Parallel blocks) reachable from ``block``."""
        steps = []
        for element in block.elements:
            if isinstance(element, Parallel):
                steps += [loop.step for loop in element.loops]
                steps += TestQProgram._for_loop_steps(element)
            elif isinstance(element, Block):
                steps += TestQProgram._for_loop_steps(element)
        return steps

    def test_with_crosstalk_qblox_offset_flux_vs_flux_unequal_length_loops(self):
        """Nested flux-vs-flux offset loops of different lengths must not raise: the per-bus arrays
        are accumulated without an eager element-wise cross product and compensated via decomposition."""
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], np.linalg.inv([[1, 0.5], [0.5, 1]]))
        square_wf = Square(amplitude=0.1, duration=50)
        qp = QProgram()
        offset_1 = qp.variable(label="offset_1", domain=Domain.Voltage)
        offset_2 = qp.variable(label="offset_2", domain=Domain.Voltage)
        with qp.for_loop(variable=offset_1, start=-0.19, stop=0.19, step=0.01):  # 39 points
            with qp.for_loop(variable=offset_2, start=-0.18, stop=0.19, step=0.01):  # 38 points
                qp.set_offset(bus="flux1", offset_path0=offset_1)
                qp.set_offset(bus="flux2", offset_path0=offset_2)
                qp.play(bus="flux1", waveform=square_wf)

        new_qp = qp.with_crosstalk_qblox(crosstalk)
        assert new_qp is not None

        # The two nested loops survive with their different lengths (previously this raised).
        outer = new_qp.body.elements[0]
        assert isinstance(outer, Parallel)
        inner = next(element for element in outer.elements if isinstance(element, Parallel))
        assert {for_loop_iterations(loop.start, loop.stop, loop.step) for loop in outer.loops} == {39}
        assert {for_loop_iterations(loop.start, loop.stop, loop.step) for loop in inner.loops} == {38}

        # Both flux buses are compensated at the innermost level, each combining the two variables.
        inner_offsets = [element for element in inner.elements if isinstance(element, SetOffset)]
        assert {offset.bus for offset in inner_offsets} == {"flux1", "flux2"}
        assert all(isinstance(offset.offset_path0, VariableExpression) for offset in inner_offsets)

    @pytest.mark.parametrize("start, stop, step", [(0.0, 1.0, 0.3), (1.0, 0.0, -0.3)])
    def test_with_crosstalk_qblox_loop_step_not_dividing_range(self, start, stop, step):
        """A step that doesn't divide the range gives 4 points in both directions, and the compensated loops keep
        them."""
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], np.linalg.inv([[1, 0.5], [0.5, 1]]))
        qp = QProgram()
        offset = qp.variable(label="offset", domain=Domain.Voltage)
        with qp.for_loop(variable=offset, start=start, stop=stop, step=step):
            qp.set_offset(bus="flux1", offset_path0=offset)
            qp.play(bus="flux1", waveform=Square(amplitude=0.1, duration=50))

        compensated = qp.with_crosstalk_qblox(crosstalk)

        parallel = compensated.body.elements[0]
        assert isinstance(parallel, Parallel)
        assert {for_loop_iterations(loop.start, loop.stop, loop.step) for loop in parallel.loops} == {4}

    def test_with_crosstalk_qblox_offsets_across_loop_levels_carried_and_summed(self):
        """flux_1 offset set in the outer loop and flux_2 in the inner one: the outer level keeps its
        compensated offsets for the time before the inner loop, and each innermost offset combines both
        variables' contributions (a VariableExpression)."""
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], np.linalg.inv([[1, 0.5], [0.5, 1]]))
        square_wf = Square(amplitude=0.1, duration=50)

        def build():
            qp = QProgram()
            offset_1 = qp.variable(label="offset_1", domain=Domain.Voltage)
            offset_2 = qp.variable(label="offset_2", domain=Domain.Voltage)
            with qp.for_loop(variable=offset_1, start=0.0, stop=0.1, step=0.01):
                qp.set_offset(bus="flux1", offset_path0=offset_1)
                # Set explicitly: otherwise flux2 keeps the inner loop's last value from the previous iteration.
                qp.set_offset(bus="flux2", offset_path0=0.0)
                qp.wait(bus="flux1", duration=100)
                with qp.for_loop(variable=offset_2, start=0.0, stop=0.1, step=0.01):
                    qp.set_offset(bus="flux2", offset_path0=offset_2)
                    qp.play(bus="flux1", waveform=square_wf)
                    qp.wait(bus="flux1", duration=100)
            return qp

        new_qp = build().with_crosstalk_qblox(crosstalk)
        outer = new_qp.body.elements[0]
        assert isinstance(outer, Parallel)
        assert {element.bus for element in outer.elements if isinstance(element, SetOffset)} == {"flux1", "flux2"}
        inner = next(element for element in outer.elements if isinstance(element, Parallel))
        inner_offsets = [element for element in inner.elements if isinstance(element, SetOffset)]
        assert {offset.bus for offset in inner_offsets} == {"flux1", "flux2"}
        # Each innermost offset combines the outer (a1) and inner (a2) contributions.
        assert all(isinstance(offset.offset_path0, VariableExpression) for offset in inner_offsets)
        assert_compensated(build(), new_qp, crosstalk)

    def test_with_crosstalk_qblox_identity_matrix_across_levels_drops_zero_terms(self):
        """An identity matrix has zero cross-terms: no constant (step-0) compensation loop survives
        and each innermost offset is swept by a single variable, matching having no crosstalk."""
        identity = CrosstalkMatrix().from_array(["flux1", "flux2"], np.eye(2))
        square_wf = Square(amplitude=0.1, duration=50)
        qp = QProgram()
        offset_1 = qp.variable(label="offset_1", domain=Domain.Voltage)
        offset_2 = qp.variable(label="offset_2", domain=Domain.Voltage)
        with qp.for_loop(variable=offset_1, start=0.0, stop=0.1, step=0.01):
            qp.set_offset(bus="flux1", offset_path0=offset_1)
            with qp.for_loop(variable=offset_2, start=0.0, stop=0.1, step=0.01):
                qp.set_offset(bus="flux2", offset_path0=offset_2)
                qp.play(bus="flux1", waveform=square_wf)

        new_qp = qp.with_crosstalk_qblox(identity)
        assert all(step != 0 for step in self._for_loop_steps(new_qp.body))
        outer = new_qp.body.elements[0]
        inner = next(element for element in outer.elements if isinstance(element, Parallel))
        inner_offsets = [element for element in inner.elements if isinstance(element, SetOffset)]
        # No cross-term: each offset depends on a single variable, not a sum.
        assert all(
            isinstance(offset.offset_path0, Variable) and not isinstance(offset.offset_path0, VariableExpression)
            for offset in inner_offsets
        )

    def test_with_crosstalk_qblox_same_level_identity_skips_zero_cross_offsets(self):
        """Both offsets set at the same (innermost) level under an identity matrix: with more than one
        swept variable in scope, each bus's zero cross-term is skipped from the summed offset, so every
        offset depends on a single variable (no VariableExpression) and no step-0 loop is produced."""
        identity = CrosstalkMatrix().from_array(["flux1", "flux2"], np.eye(2))
        square_wf = Square(amplitude=0.1, duration=50)
        qp = QProgram()
        offset_1 = qp.variable(label="offset_1", domain=Domain.Voltage)
        offset_2 = qp.variable(label="offset_2", domain=Domain.Voltage)
        with qp.for_loop(variable=offset_1, start=0.0, stop=0.1, step=0.01):
            with qp.for_loop(variable=offset_2, start=0.0, stop=0.1, step=0.01):
                qp.set_offset(bus="flux1", offset_path0=offset_1)
                qp.set_offset(bus="flux2", offset_path0=offset_2)
                qp.play(bus="flux1", waveform=square_wf)

        new_qp = qp.with_crosstalk_qblox(identity)
        assert all(step != 0 for step in self._for_loop_steps(new_qp.body))
        inner = next(element for element in new_qp.body.elements[0].elements if isinstance(element, Parallel))
        inner_offsets = [element for element in inner.elements if isinstance(element, SetOffset)]
        assert {offset.bus for offset in inner_offsets} == {"flux1", "flux2"}
        assert all(
            isinstance(offset.offset_path0, Variable) and not isinstance(offset.offset_path0, VariableExpression)
            for offset in inner_offsets
        )

    def test_with_crosstalk_qblox_same_level_identity_skips_zero_cross_gains(self):
        """Same as above but for gains set at the same innermost level: the zero cross-term of each
        bus is skipped from the summed gain, leaving a single-variable gain per bus."""
        identity = CrosstalkMatrix().from_array(["flux1", "flux2"], np.eye(2))
        square_wf = Square(amplitude=0.1, duration=50)
        qp = QProgram()
        gain_1 = qp.variable(label="gain_1", domain=Domain.Voltage)
        gain_2 = qp.variable(label="gain_2", domain=Domain.Voltage)
        with qp.for_loop(variable=gain_1, start=0.0, stop=0.1, step=0.01):
            with qp.for_loop(variable=gain_2, start=0.0, stop=0.1, step=0.01):
                qp.set_gain(bus="flux1", gain=gain_1)
                qp.set_gain(bus="flux2", gain=gain_2)
                qp.play(bus="flux1", waveform=square_wf)

        new_qp = qp.with_crosstalk_qblox(identity)
        assert all(step != 0 for step in self._for_loop_steps(new_qp.body))
        inner = next(element for element in new_qp.body.elements[0].elements if isinstance(element, Parallel))
        inner_gains = [element for element in inner.elements if isinstance(element, SetGain)]
        assert {gain.bus for gain in inner_gains} == {"flux1", "flux2"}
        assert all(
            isinstance(gain.gain, Variable) and not isinstance(gain.gain, VariableExpression) for gain in inner_gains
        )

    def test_with_crosstalk_qblox_offsets_across_three_loop_levels(self):
        """Three nested flux loops (flux1/flux2 coupled, flux3 independent): a contribution carried
        through more than one enclosing level reaches the innermost block, and every level matches
        the uncompensated program numerically."""
        matrix = np.linalg.inv([[1, 0.5, 0], [0.5, 1, 0], [0, 0, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2", "flux3"], matrix)
        square_wf = Square(amplitude=0.1, duration=50)
        qp = QProgram()
        offset_1 = qp.variable(label="offset_1", domain=Domain.Voltage)
        offset_2 = qp.variable(label="offset_2", domain=Domain.Voltage)
        with qp.for_loop(variable=offset_1, start=0.0, stop=0.1, step=0.01):
            with qp.for_loop(variable=offset_2, start=0.0, stop=0.1, step=0.01):
                qp.set_offset(bus="flux1", offset_path0=offset_1)
                qp.set_offset(bus="flux2", offset_path0=offset_2)
                qp.play(bus="flux1", waveform=square_wf)

        new_qp = qp.with_crosstalk_qblox(identity)
        assert all(step != 0 for step in self._for_loop_steps(new_qp.body))
        inner = next(element for element in new_qp.body.elements[0].elements if isinstance(element, Parallel))
        inner_offsets = [element for element in inner.elements if isinstance(element, SetOffset)]
        assert {offset.bus for offset in inner_offsets} == {"flux1", "flux2"}
        assert all(
            isinstance(offset.offset_path0, Variable) and not isinstance(offset.offset_path0, VariableExpression)
            for offset in inner_offsets
        )

    def test_with_crosstalk_qblox_same_level_identity_skips_zero_cross_gains(self):
        """Same as above but for gains set at the same innermost level: the zero cross-term of each
        bus is skipped from the summed gain, leaving a single-variable gain per bus."""
        identity = CrosstalkMatrix().from_array(["flux1", "flux2"], np.eye(2))
        square_wf = Square(amplitude=0.1, duration=50)
        qp = QProgram()
        gain_1 = qp.variable(label="gain_1", domain=Domain.Voltage)
        gain_2 = qp.variable(label="gain_2", domain=Domain.Voltage)
        with qp.for_loop(variable=gain_1, start=0.0, stop=0.1, step=0.01):
            with qp.for_loop(variable=gain_2, start=0.0, stop=0.1, step=0.01):
                qp.set_gain(bus="flux1", gain=gain_1)
                qp.set_gain(bus="flux2", gain=gain_2)
                qp.play(bus="flux1", waveform=square_wf)

        new_qp = qp.with_crosstalk_qblox(identity)
        assert all(step != 0 for step in self._for_loop_steps(new_qp.body))
        inner = next(element for element in new_qp.body.elements[0].elements if isinstance(element, Parallel))
        inner_gains = [element for element in inner.elements if isinstance(element, SetGain)]
        assert {gain.bus for gain in inner_gains} == {"flux1", "flux2"}
        assert all(
            isinstance(gain.gain, Variable) and not isinstance(gain.gain, VariableExpression) for gain in inner_gains
        )

    def test_with_crosstalk_qblox_offsets_across_three_loop_levels(self):
        """Three nested flux loops (flux1/flux2 coupled, flux3 independent): a contribution carried
        through more than one enclosing level reaches the innermost block, and every level matches
        the uncompensated program numerically."""
        matrix = np.linalg.inv([[1, 0.5, 0], [0.5, 1, 0], [0, 0, 1]])
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2", "flux3"], matrix)
        square_wf = Square(amplitude=0.1, duration=50)

        def build():
            qp = QProgram()
            a1 = qp.variable(label="a1", domain=Domain.Voltage)
            a2 = qp.variable(label="a2", domain=Domain.Voltage)
            a3 = qp.variable(label="a3", domain=Domain.Voltage)
            with qp.for_loop(variable=a1, start=0.0, stop=0.1, step=0.02):
                qp.set_offset(bus="flux1", offset_path0=a1)
                with qp.for_loop(variable=a2, start=0.0, stop=0.1, step=0.02):
                    qp.set_offset(bus="flux2", offset_path0=a2)
                    with qp.for_loop(variable=a3, start=0.0, stop=0.1, step=0.02):
                        qp.set_offset(bus="flux3", offset_path0=a3)
                        qp.play(bus="flux1", waveform=square_wf)
                        qp.wait(bus="flux1", duration=100)
            return qp

        assert_compensated(build(), build().with_crosstalk_qblox(crosstalk), crosstalk)

    def test_with_crosstalk_qblox_gains_across_loop_levels_carried_and_summed(self):
        """Gains behave like offsets: the outer level keeps its compensated gains, and the gains in
        the inner block combine both loops."""
        crosstalk = CrosstalkMatrix().from_array(["flux1", "flux2"], np.linalg.inv([[1, 0.5], [0.5, 1]]))
        square_wf = Square(amplitude=0.1, duration=50)

        def build():
            qp = QProgram()
            gain_1 = qp.variable(label="gain_1", domain=Domain.Voltage)
            gain_2 = qp.variable(label="gain_2", domain=Domain.Voltage)
            with qp.for_loop(variable=gain_1, start=0.0, stop=0.1, step=0.01):
                qp.set_gain(bus="flux1", gain=gain_1)
                with qp.for_loop(variable=gain_2, start=0.0, stop=0.1, step=0.01):
                    qp.set_gain(bus="flux2", gain=gain_2)
                    qp.play(bus="flux1", waveform=square_wf)
                    qp.wait(bus="flux1", duration=100)
            return qp

        new_qp = build().with_crosstalk_qblox(crosstalk)
        outer = new_qp.body.elements[0]
        assert {element.bus for element in outer.elements if isinstance(element, SetGain)} == {"flux1", "flux2"}
        inner = next(element for element in outer.elements if isinstance(element, Parallel))
        inner_gains = [element for element in inner.elements if isinstance(element, SetGain)]
        assert {gain.bus for gain in inner_gains} == {"flux1", "flux2"}
        assert all(isinstance(gain.gain, VariableExpression) for gain in inner_gains)
        assert_compensated(build(), new_qp, crosstalk, quantity="gain")

    def test_with_crosstalk_qblox_gain_identity_matrix_drops_zero_terms(self):
        """Identity matrix with gains: zero cross-terms compile to a constant gain (no step-0 loop),
        and each innermost gain is swept by a single variable."""
        identity = CrosstalkMatrix().from_array(["flux1", "flux2"], np.eye(2))
        square_wf = Square(amplitude=0.1, duration=50)
        qp = QProgram()
        gain_1 = qp.variable(label="gain_1", domain=Domain.Voltage)
        gain_2 = qp.variable(label="gain_2", domain=Domain.Voltage)
        with qp.for_loop(variable=gain_1, start=0.0, stop=0.1, step=0.01):
            qp.set_gain(bus="flux1", gain=gain_1)
            with qp.for_loop(variable=gain_2, start=0.0, stop=0.1, step=0.01):
                qp.set_gain(bus="flux2", gain=gain_2)
                qp.play(bus="flux1", waveform=square_wf)

        new_qp = qp.with_crosstalk_qblox(identity)
        assert all(step != 0 for step in self._for_loop_steps(new_qp.body))
        inner = next(element for element in new_qp.body.elements[0].elements if isinstance(element, Parallel))
        inner_gains = [element for element in inner.elements if isinstance(element, SetGain)]
        assert all(
            isinstance(gain.gain, Variable) and not isinstance(gain.gain, VariableExpression) for gain in inner_gains
        )

    def test_set_markers(self):
        qp = QProgram()
        qp.qblox.set_markers(bus="drive", mask="0111")

        assert len(qp._active_block.elements) == 1
        assert len(qp._body.elements) == 1
        assert isinstance(qp._body.elements[0], SetMarkers)
        assert qp._body.elements[0].bus == "drive"
        assert qp._body.elements[0].mask == "0111"

        with pytest.raises(AttributeError):
            qp.qblox.set_markers(bus="drive", mask="1234")

        with pytest.raises(AttributeError):
            qp.qblox.set_markers(bus="drive", mask="0111011")

    def test_operation_with_variable_of_wrong_domain_raises_error(self):
        """Test that any operation when used with a variable of wrong domain raises an error."""
        qp = QProgram()
        frequency = qp.variable(label="frequency", domain=Domain.Frequency)
        phase = qp.variable(label="phase", domain=Domain.Phase)
        voltage = qp.variable(label="gain", domain=Domain.Voltage)
        time = qp.variable(label="time", domain=Domain.Time)
        scalar = qp.variable(label="float_scalar", domain=Domain.Scalar, type=float)

        all_types = {frequency, phase, voltage, time, scalar}

        for var in all_types - {frequency}:
            with pytest.raises(ValueError):
                qp.set_frequency(bus="drive", frequency=var)

        for var in all_types - {phase}:
            with pytest.raises(ValueError):
                qp.set_phase(bus="drive", phase=var)

        for var in all_types - {voltage}:
            with pytest.raises(ValueError):
                qp.set_offset(bus="drive", offset_path0=var, offset_path1=var)

        for var in all_types - {voltage}:
            with pytest.raises(ValueError):
                qp.set_gain(bus="drive", gain=var)

        for var in all_types - {time}:
            with pytest.raises(ValueError):
                qp.wait(bus="drive", duration=var)

        for amplitude_var, duration_var in set(product(all_types, repeat=2)) - {(voltage, time)}:
            with pytest.raises(ValueError):
                _ = Square(amplitude=amplitude_var, duration=duration_var)

        for amplitude_var, duration_var, num_sigmas_var in set(product(all_types, repeat=3)) - {
            (voltage, time, scalar)
        }:
            with pytest.raises(ValueError):
                _ = Gaussian(amplitude=amplitude_var, duration=duration_var, num_sigmas=num_sigmas_var)

        for var in all_types - {scalar}:
            with pytest.raises(ValueError):
                _ = GaussianDragCorrection(drag_coefficient=var, amplitude=1.0, duration=40, num_sigmas=2.5)

        for amplitude_var, duration_var, num_sigmas_var, drag_coefficient_var in set(product(all_types, repeat=4)) - {
            (voltage, time, scalar, scalar)
        }:
            with pytest.raises(ValueError):
                _ = IQDrag(
                    amplitude=amplitude_var,
                    duration=duration_var,
                    num_sigmas=num_sigmas_var,
                    drag_coefficient=drag_coefficient_var,
                )

    # TODO: qililab.utils.serialization.DeserializationError: Failed to deserialize YAML string: 'Voltage-4' is not a valid Domain
    # def test_serialization_deserialization(self):
    #     """Test serialization and deserialization works."""
    #     file = "test_serialization_deserialization_qprogram.yml"
    #     qp = QProgram()
    #     gain = qp.variable(label="gain", domain=Domain.Voltage)
    #     with qp.for_loop(variable=gain, start=0.0, stop=1.0, step=0.1):
    #         qp.set_gain(bus="drive_bus", gain=gain)
    #         qp.play(bus="drive_bus", waveform=IQPair(I=Square(1.0, 200), Q=Square(1.0, 200)))

    #     serialized = serialize(qp)
    #     deserialized_qprogram = deserialize(serialized, QProgram)

    #     assert isinstance(deserialized_qprogram, QProgram)

    #     serialize_to(qp, file=file)
    #     deserialized_qprogram = deserialize_from(file, QProgram)

    #     assert isinstance(deserialized_qprogram, QProgram)

    #     assert isinstance(deserialized_qprogram, QProgram)

    #     os.remove(file)

    def test_measure_reset_method(self):
        """Test measure_reset method"""
        one_wf = Square(amplitude=1.0, duration=40)
        zero_wf = Square(amplitude=0.0, duration=40)
        qp = QProgram()
        qp.qblox.measure_reset(
            bus="readout",
            waveform=IQPair(one_wf, zero_wf),
            weights=IQPair(one_wf, zero_wf),
            control_bus="control",
            reset_pulse=IQPair(one_wf, zero_wf),
        )

        # Should append a single MeasureReset operation
        assert len(qp._active_block.elements) == 1
        assert len(qp._body.elements) == 1

        op = qp._body.elements[0]
        assert isinstance(op, MeasureReset)
        # Check measurement settings
        assert op.bus == "readout"
        assert np.equal(op.waveform.I, one_wf)
        assert np.equal(op.waveform.Q, zero_wf)
        assert np.equal(op.weights.I, one_wf)
        assert np.equal(op.weights.Q, zero_wf)
        # Check reset settings
        assert op.control_bus == "control"
        assert np.equal(op.reset_pulse.I, one_wf)
        assert np.equal(op.reset_pulse.Q, zero_wf)
        # Defaults for trigger, ADC saving and padding after the measurement
        assert op.trigger_address == 1
        assert not op.save_adc
        assert op.padding_after_measure == 400

        # Interface flags updated
        assert qp.qblox.weight_duration == {"readout": [40]}

    def test_with_bus_mapping_measure_reset(self):
        """Test with_bus_mapping method"""
        qp = QProgram()
        square_wf = Square(1, 200)
        drag = IQDrag(1, 40, 2, 2)
        with qp.average(1000):
            qp.qblox.measure_reset(
                bus="readout_bus",
                waveform=IQPair(square_wf, square_wf),
                weights=IQPair(I=square_wf, Q=square_wf),
                control_bus="drive_bus",
                reset_pulse=drag,
            )

        new_qp = qp.with_bus_mapping(bus_mapping={"drive_bus": "drive_q0_bus", "readout_bus": "readout_q0_bus"})
        assert len(new_qp.buses) == 2
        assert "drive_bus" not in new_qp.buses
        assert "readout_bus" not in new_qp.buses
        assert "drive_q0_bus" in new_qp.buses
        assert "readout_q0_bus" in new_qp.buses

        assert new_qp.body.elements[0].elements[0].bus == "readout_q0_bus"
        assert new_qp.body.elements[0].elements[0].control_bus == "drive_q0_bus"

        self_mapping_qp = qp.with_bus_mapping(bus_mapping={"drive_bus": "drive_bus", "readout_bus": "readout_bus"})

        assert len(self_mapping_qp.buses) == 2
        assert "drive_bus" in self_mapping_qp.buses
        assert "readout_bus" in self_mapping_qp.buses

        assert self_mapping_qp.body.elements[0].elements[0].bus == "readout_bus"
        assert self_mapping_qp.body.elements[0].elements[0].control_bus == "drive_bus"

        non_existant_mapping_qp = qp.with_bus_mapping(
            bus_mapping={"non_existant": "drive_bus", "non_existant_readout": "readout_bus"}
        )

        assert len(non_existant_mapping_qp.buses) == 2
        assert "drive_bus" in non_existant_mapping_qp.buses
        assert "readout_bus" in non_existant_mapping_qp.buses

        assert non_existant_mapping_qp.body.elements[0].elements[0].bus == "readout_bus"
        assert non_existant_mapping_qp.body.elements[0].elements[0].control_bus == "drive_bus"

    def test_measure_reset_raises_error(self):
        """Test that calling measure reset with a combination of calibrated and non calibrated parameters raises an error"""
        drag_reset = IQDrag(amplitude=0.5, duration=40, num_sigmas=4.5, drag_coefficient=-4.5)
        readout = IQPair(I=Square(1.0, 200), Q=Square(1.0, 200))
        weights = IQPair(I=Square(1.0, 2000), Q=Square(1.0, 2000))

        calibration = Calibration()
        calibration.add_waveform(bus="readout_q0_bus", name="readout", waveform=readout)
        calibration.add_weights(bus="readout_q0_bus", name="weights", weights=weights)

        with pytest.raises(
            NotImplementedError,
            match="For the waveform, weight, and reset pulse, you must either use the calibration file for all three or not use it at all.",
        ):
            qp = QProgram()
            with qp.average(1000):
                qp.qblox.measure_reset(bus="readout_q0_bus", waveform="readout", weights="weights", control_bus="drive_q0_bus", reset_pulse=drag_reset)

    def test_wait_with_numpy_int_stores_python_int(self):
        qp = QProgram()
        qp.wait(bus="drive", duration=np.int64(100))
        assert qp._body.elements[0].duration == 100
        assert type(qp._body.elements[0].duration) is int

    def test_wait_trigger_with_numpy_int_stores_python_int(self):
        qp = QProgram()
        qp.wait_trigger(bus="drive", duration=np.int64(100))
        assert qp._body.elements[0].duration == 100
        assert type(qp._body.elements[0].duration) is int

    def test_if_trigger_creates_conditional_block_with_expected_wait_time(self):
        qp = QProgram()
        with qp.if_trigger(expected_wait_time_ns=2252):
            qp.wait(bus="readout", duration=100)

        conditional = qp._body.elements[0]
        assert isinstance(conditional, Conditional)
        assert conditional.expected_wait_time_ns == 2252
        assert len(conditional.elements) == 1

    def test_if_trigger_default_expected_wait_time_is_none(self):
        qp = QProgram()
        with qp.if_trigger():
            qp.wait(bus="readout", duration=100)

        conditional = qp._body.elements[0]
        assert isinstance(conditional, Conditional)
        assert conditional.expected_wait_time_ns is None

    def test_wait_trigger_then_if_trigger_raises_error(self):
        qp = QProgram()
        qp.wait_trigger(bus="drive", duration=100)
        with pytest.raises(
            NotImplementedError, match="if_trigger\\(\\) cannot be used together with wait_trigger in the same QProgram."
        ):
            qp.if_trigger()

    def test_if_trigger_then_wait_trigger_raises_error(self):
        qp = QProgram()
        with qp.if_trigger():
            qp.wait(bus="readout", duration=100)
        with pytest.raises(
            NotImplementedError, match="wait_trigger cannot be used together with if_trigger\\(\\) in the same QProgram."
        ):
            qp.wait_trigger(bus="drive", duration=100)

    def test_measure_reset_then_if_trigger_raises_error(self):
        qp = QProgram()
        qp.qblox.measure_reset(
            bus="readout2",
            waveform=IQPair(I=Square(1.0, 1000), Q=Square(0.0, 1000)),
            weights=IQPair(I=Square(1.0, 2000), Q=Square(0.0, 2000)),
            control_bus="drive",
            reset_pulse=IQDrag(amplitude=1.0, duration=100, num_sigmas=5, drag_coefficient=1.5),
        )
        with pytest.raises(
            NotImplementedError,
            match="if_trigger\\(\\) cannot be used together with qp.qblox.measure_reset\\(\\) in the same QProgram.",
        ):
            qp.if_trigger()

    def test_if_trigger_then_measure_reset_raises_error(self):
        qp = QProgram()
        with qp.if_trigger():
            qp.wait(bus="readout", duration=100)
        waveform = IQPair(I=Square(1.0, 1000), Q=Square(0.0, 1000))
        weights = IQPair(I=Square(1.0, 2000), Q=Square(0.0, 2000))
        reset_pulse = IQDrag(amplitude=1.0, duration=100, num_sigmas=5, drag_coefficient=1.5)
        with pytest.raises(
            NotImplementedError,
            match="qp.qblox.measure_reset\\(\\) cannot be used together with if_trigger\\(\\) in the same QProgram.",
        ):
            qp.qblox.measure_reset(
                bus="readout2",
                waveform=waveform,
                weights=weights,
                control_bus="drive",
                reset_pulse=reset_pulse,
            )

    def test_measure_herald_method(self):
        one_wf = Square(amplitude=1.0, duration=40)
        zero_wf = Square(amplitude=0.0, duration=40)
        qp = QProgram()
        qp.qblox.measure_herald(bus="readout", waveform=IQPair(one_wf, zero_wf), weights=IQPair(one_wf, zero_wf))

        (op,) = qp._body.elements
        assert isinstance(op, MeasureHerald)
        assert op.bus == "readout"
        assert np.equal(op.waveform.I, one_wf)
        assert np.equal(op.weights.Q, zero_wf)
        assert op.max_attempts == 20
        assert op.padding_after_measure == 200
        assert qp.buses == {"readout"}
        assert qp.qblox.weight_duration == {"readout": [40]}

    def test_measure_herald_with_calibration(self):
        readout = IQPair(I=Square(1.0, 200), Q=Square(0.0, 200))
        weights = IQPair(I=Square(1.0, 2000), Q=Square(0.0, 2000))
        calibration = Calibration()
        calibration.add_waveform(bus="readout_q0_bus", name="readout", waveform=readout)
        calibration.add_weights(bus="readout_q0_bus", name="weights", weights=weights)

        qp = QProgram()
        with qp.average(1000):
            qp.qblox.measure_herald(
                bus="readout_q0_bus", waveform="readout", weights="weights", max_attempts=7, padding_after_measure=1000
            )

        assert qp.has_calibrated_waveforms_or_weights() is True
        assert isinstance(qp.body.elements[0].elements[0], MeasureHeraldCalibrated)
        assert qp.qblox.weight_duration == {"readout_q0_bus": ["weights"]}

        new_qp = qp.with_calibration(calibration=calibration)

        assert isinstance(qp.body.elements[0].elements[0], MeasureHeraldCalibrated)
        assert new_qp.has_calibrated_waveforms_or_weights() is False
        herald = new_qp.body.elements[0].elements[0]
        assert isinstance(herald, MeasureHerald)
        assert herald.waveform is calibration.get_waveform(bus="readout_q0_bus", name="readout")
        assert herald.weights is calibration.get_weights(bus="readout_q0_bus", name="weights")
        assert herald.max_attempts == 7
        assert herald.padding_after_measure == 1000

    def test_measure_herald_with_distortions(self):
        qp = QProgram()
        qp.qblox.measure_herald(
            bus="readout",
            waveform=IQPair(I=Square(1.0, 100), Q=Square(0.0, 100)),
            weights=IQPair(I=Square(1.0, 100), Q=Square(0.0, 100)),
        )

        new_qp = qp.with_distortions(bus_distortions={"readout": [ExponentialCorrection(tau_exponential=1.0, amp=0.5)]})

        herald = new_qp.body.elements[0]
        assert isinstance(herald.waveform, IQPair)
        assert isinstance(herald.waveform.I, Arbitrary)
        assert isinstance(herald.waveform.Q, Arbitrary)

    def test_measure_herald_mixing_calibrated_and_not_raises_error(self):
        qp = QProgram()
        with pytest.raises(
            NotImplementedError,
            match="For the waveform and weights, you must either use the calibration file for both or not use it at all.",
        ):
            qp.qblox.measure_herald(bus="readout", waveform="readout", weights=IQPair(I=Square(1.0, 100), Q=Square(0.0, 100)))

    def test_measure_herald_without_attempts_raises_error(self):
        qp = QProgram()
        with pytest.raises(
            ValueError, match=re.escape("qp.qblox.measure_herald() needs at least 1 attempt, got max_attempts=0.")
        ):
            qp.qblox.measure_herald(bus="readout", waveform="readout", weights="weights", max_attempts=0)

    @staticmethod
    def _use_trigger_mode(qp: QProgram, mode: str) -> None:
        if mode == "wait_trigger":
            qp.wait_trigger(bus="drive", duration=100)
        elif mode == "if_trigger":
            with qp.if_trigger():
                qp.wait(bus="drive", duration=100)
        else:
            qp.qblox.measure_reset(
                bus="readout2", waveform="readout", weights="weights", control_bus="drive", reset_pulse="reset"
            )

    @pytest.mark.parametrize(
        "mode, name",
        [("wait_trigger", "wait_trigger"), ("if_trigger", "if_trigger()"), ("measure_reset", "qp.qblox.measure_reset()")],
    )
    def test_trigger_mode_then_measure_herald_raises_error(self, mode: str, name: str):
        qp = QProgram()
        self._use_trigger_mode(qp, mode)
        with pytest.raises(
            NotImplementedError,
            match=re.escape(f"qp.qblox.measure_herald() cannot be used together with {name} in the same QProgram."),
        ):
            qp.qblox.measure_herald(bus="readout", waveform="readout", weights="weights")

    @pytest.mark.parametrize(
        "mode, name",
        [("wait_trigger", "wait_trigger"), ("if_trigger", "if_trigger()"), ("measure_reset", "qp.qblox.measure_reset()")],
    )
    def test_measure_herald_then_trigger_mode_raises_error(self, mode: str, name: str):
        qp = QProgram()
        qp.qblox.measure_herald(bus="readout", waveform="readout", weights="weights")
        with pytest.raises(
            NotImplementedError,
            match=re.escape(f"{name} cannot be used together with qp.qblox.measure_herald() in the same QProgram."),
        ):
            self._use_trigger_mode(qp, mode)

    def test_set_offset_with_numpy_float_stores_python_float(self):
        qp = QProgram()
        qp.set_offset(bus="drive", offset_path0=np.float64(0.5), offset_path1=np.float64(0.1))
        assert qp._body.elements[0].offset_path0 == pytest.approx(0.5)
        assert qp._body.elements[0].offset_path1 == pytest.approx(0.1)
        assert type(qp._body.elements[0].offset_path0) is float
        assert type(qp._body.elements[0].offset_path1) is float

    def test_set_trigger_with_numpy_int_stores_python_int(self):
        qp = QProgram()
        qp.set_trigger(bus="drive", duration=np.int64(100), outputs=1)
        assert qp._body.elements[0].duration == 100
        assert type(qp._body.elements[0].duration) is int

    def test_set_frequency_with_numpy_float_stores_python_float(self):
        qp = QProgram()
        qp.set_frequency(bus="drive", frequency=np.float64(1e6))
        assert qp._body.elements[0].frequency == pytest.approx(1e6)
        assert type(qp._body.elements[0].frequency) is float

    def test_set_phase_with_numpy_float_stores_python_float(self):
        qp = QProgram()
        qp.set_phase(bus="drive", phase=np.float64(1.5))
        assert qp._body.elements[0].phase == pytest.approx(1.5)
        assert type(qp._body.elements[0].phase) is float

    def test_set_gain_with_numpy_float_stores_python_float(self):
        qp = QProgram()
        qp.set_gain(bus="drive", gain=np.float64(0.5))
        assert qp._body.elements[0].gain == pytest.approx(0.5)
        assert type(qp._body.elements[0].gain) is float

    def test_for_loop_with_numpy_bounds_stores_python_scalars(self):
        qp = QProgram()
        freq = qp.variable(label="freq", domain=Domain.Frequency)
        with qp.for_loop(variable=freq, start=np.float64(1e6), stop=np.float64(10e6), step=np.float64(1e6)):
            # body is irrelevant; only the loop bounds' types are under test
            pass
        loop = qp._body.elements[0]
        assert type(loop.start) is float
        assert type(loop.stop) is float
        assert type(loop.step) is float

    def test_average_with_numpy_int_stores_python_int(self):
        qp = QProgram()
        with qp.average(shots=np.int64(1000)):
            # body is irrelevant; only the shots type is under test
            pass
        loop = qp._body.elements[0]
        assert loop.shots == 1000
        assert type(loop.shots) is int
