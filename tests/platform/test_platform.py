"""Tests for the Platform class."""

import copy
import io
import re
import warnings
from builtins import ExceptionGroup
from pathlib import Path
from queue import Queue
from types import MethodType, SimpleNamespace
from unittest.mock import ANY, MagicMock, call, create_autospec, patch
import logging

import numpy as np
import pytest
import xarray as xr
from qprogram import MeasurementHandle
from qprogram.operations.operation import MeasurementField
from qililab.data_management import build_platform as platform_build_platform
from qililab.qprogram import QbloxCompilationOutput
from qililab.qprogram.compilers.qdac_compiler import QdacCompilationOutput
from qililab.qprogram.qprogram import QProgramCompilationOutput
from qpysequence import Sequence, Waveforms
from ruamel.yaml import YAML
from tests.data import (
    Galadriel,
    SauronQDevil,
    SauronSpiRack,
    SauronYokogawa,
)

from tests.test_utils import build_platform, compare_objects, is_q1asm_equal


from qililab import save_platform
from qililab.constants import DEFAULT_PLATFORM_NAME
from qililab.instrument_controllers import InstrumentControllers
from qililab.instrument_controllers.qblox import QbloxClusterController
from qililab.instruments import SGS100A
from qililab.instruments.instruments import Instruments
from qililab.instruments.qblox import QbloxModule
from qililab.instruments.qblox.qblox_qrm import QbloxQRM
from qililab.instruments.qdevil import QDevilQDac2
from qililab.platform import Bus, Buses, Platform, Session
from qililab.qprogram import Calibration, Experiment, QProgram, QbloxCompilationOutput
from qililab.qprogram.crosstalk.crosstalk_matrix import CrosstalkMatrix, NonLinearCrosstalkMatrix
from qililab.result.database import get_db_manager
from qililab.settings import AnalogCompilationSettings, DigitalCompilationSettings, Runcard
from qililab.settings.digital.gate_event import GateEvent
from qililab.typings.enums import InstrumentName, Parameter
from qililab import Arbitrary, Chained, IQDrag, IQPair, Ramp, Square
from qililab.qprogram.namespace import QililabQbloxNamespace


def _raw_acquisition(
    path0: list[float],
    path1: list[float],
    threshold: list[float] | None = None,
    scope: tuple[list[float], list[float]] | None = None,
) -> dict:
    """Return an acquisition as the QRM returns it."""
    return {
        "bins": {
            "integration": {"path0": path0, "path1": path1},
            "threshold": threshold if threshold is not None else [0.0] * len(path0),
            "avg_cnt": [1] * len(path0),
        },
        "scope": {"path0": {"data": scope[0] if scope else []}, "path1": {"data": scope[1] if scope else []}},
    }

@pytest.fixture(name="platform")
def fixture_platform():
    return build_platform(runcard=Galadriel.runcard)


@pytest.fixture(name="platform_qblox_qdac")
def fixture_platform_qblox_qdac():
    return platform_build_platform(runcard="tests/runcards/qblox_and_qdac.yml")

@pytest.fixture(name="platform_qblox_qdacs")
def fixture_platform_qblox_qdacs():
    return platform_build_platform(runcard="tests/runcards/qblox_and_qdacs.yml")

@pytest.fixture(name="platform_qblox_qdacs_no_trigger")
def fixture_platform_qblox_qdacs_no_trigger():
    return platform_build_platform(runcard="tests/runcards/qblox_and_qdacs_no_trigger.yml")


@pytest.fixture(name="platform_rf_switch")
def fixture_platform_rf_switch():
    return platform_build_platform("tests/runcards/rf_switch_qcm_rohde.yml")


@pytest.fixture(name="platform_spi")
def fixture_platform_spi():
    return build_platform(runcard=SauronSpiRack.runcard)


@pytest.fixture(name="platform_qdevil")
def fixture_platform_qdevil():
    return build_platform(runcard=SauronQDevil.runcard)


@pytest.fixture(name="platform_yokogawa")
def fixture_platform_yokogawa():
    return build_platform(runcard=SauronYokogawa.runcard)


@pytest.fixture(name="runcard")
def fixture_runcard():
    return Runcard(**copy.deepcopy(Galadriel.runcard))


@pytest.fixture(name="platform_with_orphan_digital_bus")
def fixture_platform_with_orphan_digital_bus():
    """
    Platform fixture where a bus alias is defined in runcard.digital.buses
    but not in the main runcard.buses list.
    The input 'runcard' is a deepcopy from Galadriel.runcard.
    """
    # Start from base Galadriel runcard
    runcard = copy.deepcopy(Galadriel.runcard)

    # Adding an orphan digital flux bus to the platform
    # Notice the need to be flux, since those are the ones that get always loaded when compiling.
    orphan_alias = "orphan_digital_q2_flux_bus_that_does_not_exist_in_main_buses"
    runcard["digital"]["buses"][orphan_alias] = {
        "line": "flux",
        "qubits": [2],
        "delay": 0,
        "distortions": [],
    }

    # Ensure the orphan_alias is NOT in the main runcard.buses list.
    # For Galadriel.runcard, a unique name like this won't exist in the main buses.
    return build_platform(runcard)

@pytest.fixture(name="platform_galadriel_no_filter")
def fixture_platform_galadriel_no_filter():
    """
    Platform fixture where a bus alias is defined in runcard.digital.buses
    but not in the main runcard.buses list.
    The input 'runcard' is a deepcopy from Galadriel.runcard.
    """
    # Start from base Galadriel runcard
    runcard = copy.deepcopy(Galadriel.runcard)
    del runcard["instruments"][0]["filters"]

    return build_platform(runcard)

@pytest.fixture(name="qblox_results")
def fixture_qblox_results():
    return [
        {
            "scope": {
                "path0": {"data": [], "out-of-range": False, "avg_cnt": 0},
                "path1": {"data": [], "out-of-range": False, "avg_cnt": 0},
            },
            "bins": {
                "integration": {"path0": [1], "path1": [1]},
                "threshold": [0],
                "avg_cnt": [1],
            },
            "qubit": 0,
            "measurement": 0,
        },
        {
            "scope": {
                "path0": {"data": [], "out-of-range": False, "avg_cnt": 0},
                "path1": {"data": [], "out-of-range": False, "avg_cnt": 0},
            },
            "bins": {
                "integration": {"path0": [1], "path1": [1]},
                "threshold": [1],
                "avg_cnt": [1],
            },
            "qubit": 0,
            "measurement": 1,
        },
        {
            "scope": {
                "path0": {"data": [], "out-of-range": False, "avg_cnt": 0},
                "path1": {"data": [], "out-of-range": False, "avg_cnt": 0},
            },
            "bins": {
                "integration": {"path0": [1], "path1": [1]},
                "threshold": [2],
                "avg_cnt": [1],
            },
            "qubit": 1,
            "measurement": 0,
        },
        {
            "scope": {
                "path0": {"data": [], "out-of-range": False, "avg_cnt": 0},
                "path1": {"data": [], "out-of-range": False, "avg_cnt": 0},
            },
            "bins": {
                "integration": {"path0": [1], "path1": [1]},
                "threshold": [3],
                "avg_cnt": [1],
            },
            "qubit": 1,
            "measurement": 1,
        },
    ]

@pytest.fixture(name="raw_measurement_data_intertwined")
def fixture_raw_measurement_data_intertwined() -> dict:
    """Dictionary of raw measurement data as returned from QRM instruments."""
    return {"bins": {"integration": {"path0": [1, 2, 3, 4], "path1": [5, 6, 7, 8]}, "threshold": [0.1, 0.2, 0.3, 0.4], "avg_cnt":[]}, "scope": {"path0":{"data": []}, "path1":{"data": []}}}


@pytest.fixture(name="raw_measurement_data_intertwined_scope")
def fixture_raw_measurement_data_intertwinescope() -> dict:
    """Dictionary of raw measurement data as returned from QRM instruments."""
    return {"bins": {"integration": {"path0": [], "path1": []}, "threshold": [], "avg_cnt":[]}, "scope": {"path0":{"data": [1, 2, 3, 4]}, "path1":{"data": [5, 6, 7, 8]}}}

@pytest.fixture(name="calibration")
def get_calibration():
    readout_duration = 2000
    readout_amplitude = 1.0
    r_wf_I = Square(amplitude=readout_amplitude, duration=readout_duration)
    r_wf_Q = Square(amplitude=0.0, duration=readout_duration)
    readout_waveform = IQPair(I=r_wf_I, Q=r_wf_Q)
    weights_shape = Square(amplitude=1, duration=readout_duration)
    weights = IQPair(I=weights_shape, Q=weights_shape)

    measurement_qp = QProgram()
    measurement_qp.measure(bus="readout_bus", waveform=readout_waveform, weights=weights)

    calibration = Calibration()
    calibration.add_block(name="measurement", block=measurement_qp.body)

    return calibration


@pytest.fixture(name="calibration_with_preparation_block")
def get_calibration_with_preparation_block():
    readout_duration = 2000
    readout_amplitude = 1.0
    r_wf_I = Square(amplitude=readout_amplitude, duration=readout_duration)
    r_wf_Q = Square(amplitude=0.0, duration=readout_duration)
    readout_waveform = IQPair(I=r_wf_I, Q=r_wf_Q)
    weights_shape = Square(amplitude=1, duration=readout_duration)
    weights = IQPair(I=weights_shape, Q=weights_shape)

    preparation_wf = Chained(
        waveforms=[Ramp(from_amplitude=0.0, to_amplitude=1.0, duration=100), Square(amplitude=1.0, duration=200)]
    )
    preparation_qp = QProgram()
    preparation_qp.play(bus="flux_line_phix_q0", waveform=preparation_wf)
    preparation_qp.play(bus="flux_line_phiz_q0", waveform=preparation_wf)

    measurement_qp = QProgram()
    measurement_qp.measure(bus="readout_bus", waveform=readout_waveform, weights=weights)

    calibration = Calibration()
    calibration.add_block(name="preparation", block=preparation_qp.body)
    calibration.add_block(name="measurement", block=measurement_qp.body)

    return calibration


class TestPlatformInitialization:
    """Unit tests for the Platform class initialization"""

    def test_init_method(self, runcard):
        """Test initialization of the class"""
        platform = Platform(runcard=runcard)

        assert platform.name == runcard.name
        assert isinstance(platform.name, str)
        assert isinstance(platform.digital_compilation_settings, DigitalCompilationSettings)
        assert isinstance(platform.analog_compilation_settings, AnalogCompilationSettings)
        assert isinstance(platform.instruments, Instruments)
        assert isinstance(platform.instrument_controllers, InstrumentControllers)
        assert isinstance(platform.buses, Buses)
        assert isinstance(platform.qblox_active_filter_exponential, list)
        assert isinstance(platform.qblox_active_filter_fir, bool)
        assert isinstance(platform.qblox_alias_module, list)
        assert platform._connected_to_instruments is False


class TestPlatform:
    """Unit tests checking the Platform class."""

    def test_platform_name(self, platform: Platform):
        """Test platform name."""
        assert platform.name == DEFAULT_PLATFORM_NAME

    def test_initial_setup_no_instrument_connection(self, platform: Platform):
        """Test platform raises and error if no instrument connection."""
        platform._connected_to_instruments = False
        with pytest.raises(
            AttributeError, match="Can not do initial_setup without being connected to the instruments."
        ):
            platform.initial_setup()

    def test_set_flux_parameter_qblox_channel0(self, platform: Platform, monkeypatch: pytest.MonkeyPatch):
        """Test platform sets the expected parameter for each QBlox output channel."""
        alias_to_parameter = {
            "flux_line_q0_bus": Parameter.OFFSET_OUT0,
            "flux_line_q1_bus": Parameter.OFFSET_OUT1,
            "flux_line_q2_bus": Parameter.OFFSET_OUT2,
            "flux_line_q3_bus": Parameter.OFFSET_OUT3,
        }

        for alias, expected_parameter in alias_to_parameter.items():
            bus = platform.get_element(alias=alias)
            set_parameter_mock = MagicMock()
            monkeypatch.setattr(bus, "set_parameter", set_parameter_mock)

            platform.set_crosstalk(CrosstalkMatrix.from_buses(buses={alias: {alias: 0.1}}))
            platform.set_parameter(alias=alias, parameter=Parameter.FLUX, value=0.14)

            set_parameter_mock.assert_called_once_with(parameter=expected_parameter, value=ANY)

    def test_set_flux_parameter_spi(self, platform_spi: Platform, monkeypatch: pytest.MonkeyPatch):
        """Test SPI buses use current when setting flux."""
        bus = platform_spi.get_element(alias="spi_bus")
        set_parameter_mock = MagicMock()
        monkeypatch.setattr(bus, "set_parameter", set_parameter_mock)

        platform_spi.set_crosstalk(CrosstalkMatrix.from_buses(buses={"spi_bus": {"spi_bus": 0.1}}))
        platform_spi.set_parameter(alias="spi_bus", parameter=Parameter.FLUX, value=0.14)

        set_parameter_mock.assert_called_once_with(parameter=Parameter.CURRENT, value=ANY)

    def test_set_flux_parameter_qdevil(self, platform_qdevil: Platform, monkeypatch: pytest.MonkeyPatch):
        """Test QDevil buses use voltage when setting flux."""
        bus = platform_qdevil.get_element(alias="qdac_bus")
        set_parameter_mock = MagicMock()
        monkeypatch.setattr(bus, "set_parameter", set_parameter_mock)

        platform_qdevil.set_crosstalk(CrosstalkMatrix.from_buses(buses={"qdac_bus": {"qdac_bus": 0.1}}))
        platform_qdevil.set_parameter(alias="qdac_bus", parameter=Parameter.FLUX, value=0.14)

        set_parameter_mock.assert_called_once_with(parameter=Parameter.VOLTAGE, value=ANY)

    def test_set_flux_parameter_with_set_crosstalk(self, platform: Platform):
        """Test platform set FLUX parameter when crosstalk is given."""
        crosstalk_matrix = CrosstalkMatrix.from_buses(buses={"drive_line_q0_bus": {"drive_line_q0_bus": 0.1}})
        platform.set_crosstalk(crosstalk_matrix)
        platform.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.FLUX, value=0.14, channel_id=0)
        assert platform.crosstalk == crosstalk_matrix
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.FLUX, channel_id=0) == 0.14

    def test_set_flux_parameter_with_wrong_bus_raises_error(self, platform: Platform):
        """Test error raising when platform set FLUX alias is the wrong bus."""
        alias = "drive_line_q1_bus"
        crosstalk_matrix = CrosstalkMatrix.from_buses(buses={"drive_line_q0_bus": {"drive_line_q0_bus": 0.1}})
        error_string = f"{alias} not inside crosstalk matrix\n{crosstalk_matrix}"
        platform.set_crosstalk(crosstalk_matrix)
        with pytest.raises(ValueError, match=error_string):
            platform.set_parameter(alias=alias, parameter=Parameter.FLUX, value=0.14, channel_id=0)

    def test_set_flux_parameter_without_crosstalk_matrix_raises_error(self, platform: Platform):
        """Test error raised when the crostalk is not set"""
        error_string = "Crosstalk matrix has not been set"
        with pytest.raises(ValueError, match=error_string):
            platform.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.FLUX, value=0.14, channel_id=0)

    def test_set_flux_parameter_without_instruments_raises_error(self, platform_yokogawa: Platform):
        """Test error raised when the instruments do not match the flux parameter"""
        error_string = "Flux bus must have one of these instruments:\nQCM, QRM, QRM-RF, QCM-RF, D5a, S4g, qdevil_qdac2"
        with pytest.raises(ReferenceError, match=error_string):
            crosstalk_matrix = CrosstalkMatrix.from_buses(
                buses={"yokogawa_gs200_current_bus": {"yokogawa_gs200_current_bus": 0.1}}
            )
            platform_yokogawa.set_crosstalk(crosstalk=crosstalk_matrix)
            platform_yokogawa.set_parameter(
                alias="yokogawa_gs200_current_bus",
                parameter=Parameter.FLUX,
                value=0.14,
                channel_id=0,
            )

    def test_set_flux_parameter_too_many_instruments_raises_error(self, platform: Platform):
        """Test error raised when there is more than one instrument affected by the flux"""
        error_string = "Flux bus must not have more than one of these instruments:\nQCM, QRM, QRM-RF, QCM-RF, D5a, S4g, qdevil_qdac2"
        with pytest.raises(NotImplementedError, match=error_string):
            crosstalk_matrix = CrosstalkMatrix.from_buses(
                buses={"flux_line_too_many_instr": {"flux_line_too_many_instr": 0.1}}
            )
            platform.set_crosstalk(crosstalk=crosstalk_matrix)
            platform.set_parameter(
                alias="flux_line_too_many_instr",
                parameter=Parameter.FLUX,
                value=0.14,
                channel_id=0,
            )

    def test_set_flux_to_zero(self, platform: Platform):
        """Test set_flux_to_zero function."""
        crosstalk_matrix = CrosstalkMatrix.from_buses(
            buses={
                "drive_line_q0_bus": {"drive_line_q0_bus": 1.0, "flux_line_q1_bus": 0.1},
                "flux_line_q1_bus": {"drive_line_q0_bus": 0.1, "flux_line_q1_bus": 1.0},
            }
        )
        platform.set_crosstalk(crosstalk_matrix)
        platform.set_flux_to_zero()
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.FLUX) == 0.0
        assert platform.get_parameter(alias="flux_line_q1_bus", parameter=Parameter.FLUX) == 0.0

    def test_set_flux_to_zero_without_crosstalk_raises_error(self, platform: Platform):
        """Test set_flux_to_zero function error without crosstalk."""
        error_string = "Crosstalk matrix has not been set"
        with pytest.raises(ValueError, match=error_string):
            platform.set_flux_to_zero()

    def test_set_bias_to_zero(self, platform: Platform):
        """Test set_bias_to_zero function."""
        crosstalk_matrix = CrosstalkMatrix.from_buses(
            buses={
                "drive_line_q0_bus": {"drive_line_q0_bus": 1.0, "flux_line_q1_bus": 0.1},
                "flux_line_q1_bus": {"drive_line_q0_bus": 0.1, "flux_line_q1_bus": 1.0},
            }
        )
        platform.set_crosstalk(crosstalk_matrix)
        platform.set_bias_to_zero()
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.OFFSET_OUT0) == 0.0
        assert platform.get_parameter(alias="flux_line_q1_bus", parameter=Parameter.OFFSET_OUT1) == 0.0

    def test_set_bias_to_zero_updates_tracked_flux(self, platform: Platform):
        """set_bias_to_zero must reset the tracked Parameter.FLUX, not leave it stale."""
        crosstalk_matrix = CrosstalkMatrix.from_buses(
            buses={
                "drive_line_q0_bus": {"drive_line_q0_bus": 1.0, "flux_line_q1_bus": 0.1},
                "flux_line_q1_bus": {"drive_line_q0_bus": 0.1, "flux_line_q1_bus": 1.0},
            }
        )
        platform.set_crosstalk(crosstalk_matrix)

        # Set non-zero fluxes so the flux_parameter cache holds stale values.
        platform.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.FLUX, value=0.3)
        platform.set_parameter(alias="flux_line_q1_bus", parameter=Parameter.FLUX, value=0.2)
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.FLUX) == 0.3
        assert platform.get_parameter(alias="flux_line_q1_bus", parameter=Parameter.FLUX) == 0.2

        platform.set_bias_to_zero()

        # Instrument outputs are 0 and the tracked fluxes are back in sync.
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.OFFSET_OUT0) == 0.0
        assert platform.get_parameter(alias="flux_line_q1_bus", parameter=Parameter.OFFSET_OUT1) == 0.0
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.FLUX) == 0.0
        assert platform.get_parameter(alias="flux_line_q1_bus", parameter=Parameter.FLUX) == 0.0

    def test_set_bias_to_zero_with_flux_offsets_keeps_voltage_zero(self, platform: Platform):
        """With non-zero flux offsets, voltage must stay 0 and FLUX must track the zero-bias flux."""
        crosstalk_matrix = CrosstalkMatrix.from_buses(
            buses={
                "drive_line_q0_bus": {"drive_line_q0_bus": 1.0, "flux_line_q1_bus": 0.1},
                "flux_line_q1_bus": {"drive_line_q0_bus": 0.1, "flux_line_q1_bus": 1.0},
            }
        )
        crosstalk_matrix.set_offset({"drive_line_q0_bus": 0.5, "flux_line_q1_bus": 0.2})
        platform.set_crosstalk(crosstalk_matrix)

        platform.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.FLUX, value=0.3)
        platform.set_parameter(alias="flux_line_q1_bus", parameter=Parameter.FLUX, value=0.4)
        platform.set_bias_to_zero()

        # Instrument outputs are always driven to 0 V/A, regardless of flux offsets.
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.OFFSET_OUT0) == 0.0
        assert platform.get_parameter(alias="flux_line_q1_bus", parameter=Parameter.OFFSET_OUT1) == 0.0
        # The tracked fluxes reflect the flux that corresponds to zero bias, i.e. the flux offsets.
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.FLUX) == 0.5
        assert platform.get_parameter(alias="flux_line_q1_bus", parameter=Parameter.FLUX) == 0.2

    def test_set_bias_to_zero_without_crosstalk_raises_error(self, platform: Platform):
        """Test set_bias_to_zero function error without crosstalk."""
        error_string = "Crosstalk matrix has not been set"
        with pytest.raises(ValueError, match=error_string):
            platform.set_bias_to_zero()

    def test_set_parameter_no_instrument_connection_QBLOX(self, platform: Platform):
        """Test platform raises and error if no instrument connection."""
        platform._connected_to_instruments = False
        platform.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.IF, value=0.14e6, channel_id=0)
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.IF, channel_id=0) == 0.14e6

        platform.set_crosstalk(CrosstalkMatrix.from_buses(buses={"drive_line_q0_bus": {"drive_line_q0_bus": 0.1}}))
        platform.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.FLUX, value=0.14, channel_id=0)
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.FLUX, channel_id=0) == 0.14

    def test_connect_logger(self, platform: Platform):
        platform._connected_to_instruments = True
        platform.instrument_controllers = MagicMock()
        with patch("qililab.platform.platform.logger", autospec=True) as mock_logger:
            platform.connect()
        mock_logger.info.assert_called_once_with("Already connected to the instruments")

    def test_disconnect_logger(self, platform: Platform):
        platform._connected_to_instruments = True
        platform.instrument_controllers = MagicMock()
        with patch("qililab.platform.platform.logger", autospec=True) as mock_logger:
            platform.disconnect()
        mock_logger.info.assert_called_once_with("Disconnected from instruments")

    def test_disconnect_fail_logger(self, platform: Platform):
        platform._connected_to_instruments = False
        platform.instrument_controllers = MagicMock()
        with patch("qililab.platform.platform.logger", autospec=True) as mock_logger:
            platform.disconnect()
        mock_logger.info.assert_called_once_with("Already disconnected from the instruments")

    def test_connect_success(self, platform: Platform):
        """Test the happy path of connect(), which actually connects to the instruments."""
        platform._connected_to_instruments = False
        platform.instrument_controllers = MagicMock()
        with patch("qililab.platform.platform.logger", autospec=True) as mock_logger:
            platform.connect()
        platform.instrument_controllers.connect.assert_called_once()
        assert platform._connected_to_instruments is True
        mock_logger.info.assert_called_once_with("Connected to the instruments")

    def test_initial_setup_success(self, platform: Platform):
        """Test the happy path of initial_setup(), which applies the runcard settings to connected instruments."""
        platform._connected_to_instruments = True
        platform.instrument_controllers = MagicMock()
        with patch("qililab.platform.platform.logger", autospec=True) as mock_logger:
            platform.initial_setup()
        platform.instrument_controllers.initial_setup.assert_called_once()
        mock_logger.info.assert_called_once_with("Initial setup applied to the instruments")

    def test_turn_on_instruments(self, platform: Platform):
        """Test turn_on_instruments turns on the signal-generating instruments."""
        platform.instrument_controllers = MagicMock()
        with patch("qililab.platform.platform.logger", autospec=True) as mock_logger:
            platform.turn_on_instruments()
        platform.instrument_controllers.turn_on_instruments.assert_called_once()
        mock_logger.info.assert_called_once_with("Instruments turned on")

    def test_turn_off_instruments(self, platform: Platform):
        """Test turn_off_instruments turns off the signal-generating instruments."""
        platform.instrument_controllers = MagicMock()
        with patch("qililab.platform.platform.logger", autospec=True) as mock_logger:
            platform.turn_off_instruments()
        platform.instrument_controllers.turn_off_instruments.assert_called_once()
        mock_logger.info.assert_called_once_with("Instruments turned off")

    def test_get_element_method_unknown_returns_none(self, platform: Platform):
        """Test get_element method with unknown element."""
        element = platform.get_element(alias="ABC")
        assert element is None

    # def test_get_element_with_gate(self, platform: Platform):
    #     """Test the get_element method with a gate alias."""
    #     p_gates = platform.digital_compilation_settings.keys()
    #     all(isinstance(event, GateEventSettings) for gate in p_gates for event in platform.get_element(alias=gate))

    def test_str_magic_method(self, platform: Platform):
        """Test __str__ magic method."""
        str(platform)

    def test_gates_settings_instance(self, platform: Platform):
        """Test settings instance."""
        assert isinstance(platform.digital_compilation_settings, DigitalCompilationSettings)

    def test_buses_instance(self, platform: Platform):
        """Test buses instance."""
        assert isinstance(platform.buses, Buses)

    def test_bus_0_signal_generator_instance(self, platform: Platform):
        """Test bus 0 signal generator instance."""
        element = platform.get_element(alias="rs_0")
        assert isinstance(element, SGS100A)

    def test_bus_1_awg_instance(self, platform: Platform):
        """Test bus 1 qubit readout instance."""
        element = platform.get_element(alias=f"{InstrumentName.QBLOX_QRM.value}_0")
        assert isinstance(element, QbloxModule)

    @pytest.mark.parametrize("alias", ["drive_line_q0_bus", "drive_line_q1_bus", "feedline_input_output_bus", "foobar"])
    def test_get_bus_by_alias(self, platform: Platform, alias):
        """Test get_bus_by_alias method"""
        bus = platform._get_bus_by_alias(alias)
        if alias == "foobar":
            assert bus is None
        else:
            assert bus in platform.buses

    def test_get_filter(self, platform: Platform):
        """Test Get filters"""
        #  Check that the parameters can be retrieved by bus and by module
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.EXPONENTIAL_AMPLITUDE_0, output_id=0) == 0.7
        assert platform.get_parameter(alias="QCM", parameter=Parameter.EXPONENTIAL_AMPLITUDE_0, output_id=0) == 0.7
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.EXPONENTIAL_TIME_CONSTANT_0, output_id=0) == 200
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.EXPONENTIAL_STATE_0, output_id=0) == "enabled"
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.FIR_COEFF, output_id=0)== [0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4]

        #  Check that filters marked as delay_comp in the runcard have not been changed
        assert platform.get_parameter(alias="flux_line_q3_bus", parameter=Parameter.EXPONENTIAL_STATE_0, output_id=3) == "delay_comp"
        assert platform.get_parameter(alias="flux_line_q3_bus", parameter=Parameter.EXPONENTIAL_STATE_0) == "delay_comp"

        #  Check that the state of the filters have been updated to delaycomp as needed (even for modules without filters in the runcard)
        assert platform.get_parameter(alias="flux_line_q1_bus", parameter=Parameter.EXPONENTIAL_STATE_0, output_id=1) == "delay_comp"
        assert platform.get_parameter(alias="flux_line_q2_bus", parameter=Parameter.EXPONENTIAL_STATE_0, output_id=2) == "delay_comp"
        assert platform.get_parameter(alias="QRM_0", parameter=Parameter.EXPONENTIAL_STATE_0, output_id=0) == "delay_comp"
        assert platform.get_parameter(alias="QRM_0", parameter=Parameter.FIR_STATE, output_id=0) == "delay_comp"
        assert platform.get_parameter(alias="QRM-RF", parameter=Parameter.EXPONENTIAL_STATE_0, output_id=0) == "delay_comp"
        assert platform.get_parameter(alias="QRM-RF", parameter=Parameter.FIR_STATE, output_id=0) == "delay_comp"
        assert platform.get_parameter(alias="QCM-RF", parameter=Parameter.FIR_STATE, output_id=1) == "delay_comp"
        assert platform.get_parameter(alias="QCM-RF", parameter=Parameter.EXPONENTIAL_STATE_0, output_id=1) == "delay_comp"

    def test_set_filter(self, platform: Platform):
        """Test Set filters"""
        #  Check that the parameters can be set
        platform.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.EXPONENTIAL_STATE_3, value = True, output_id=0)
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.EXPONENTIAL_STATE_3, output_id=0) == "enabled"

        platform.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.EXPONENTIAL_STATE_2, value = False, output_id=0)
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.EXPONENTIAL_STATE_2, output_id=0) == "bypassed"

        platform.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.FIR_STATE, value = True, output_id=0)
        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.FIR_STATE, output_id=0) == "enabled"

    def test_update_qblox_filter_state_fir(self, platform_galadriel_no_filter: Platform):
        """Test that the filter is created if needed"""
        platform_galadriel_no_filter.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.FIR_STATE, value = True, output_id=0)
        assert platform_galadriel_no_filter.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.FIR_STATE, output_id=0) == "enabled"


    def test_setting_filter_bypassed_give_warning(self, caplog, platform: Platform):
        #  Check that setting a filter as bypassed will actually put/leave it as delay_comp if needed
        platform.set_parameter(alias="QCM", parameter=Parameter.EXPONENTIAL_STATE_0, value="bypassed", output_id=1)
        with caplog.at_level(logging.WARNING):
            platform.get_parameter(alias="QCM", parameter=Parameter.EXPONENTIAL_STATE_0, output_id=1)
            assert ("Another exponential filter is marked as active hence it is not possible to disable this filter otherwise this would cause a delay with the other sequencers."
                in caplog.text)
        assert platform.get_parameter(alias="QCM", parameter=Parameter.EXPONENTIAL_STATE_0, output_id=1) == "delay_comp"

        platform.set_parameter(alias="QCM", parameter=Parameter.FIR_STATE, value="bypassed", output_id=0)
        with caplog.at_level(logging.WARNING):
            platform.get_parameter(alias="QCM", parameter=Parameter.FIR_STATE, output_id=0)
            assert ("Another FIR filter is marked as active hence it is not possible to disable this filter otherwise this would cause a delay with the other sequencers."
                in caplog.text)
        assert platform.get_parameter(alias="QCM", parameter=Parameter.FIR_STATE, output_id=0) == "delay_comp"

    def test_filter_parameter_with_wrong_output_id_raises_exception(self, platform: Platform):
        """Test that setting a filter parameter with an output_id>max_output of the instrument raises an Exception."""
        output_id = 10
        with pytest.raises(IndexError, match=f"Output {output_id} exceeds the maximum number of outputs of this QBlox module."):
            platform.set_parameter(alias="QCM", parameter=Parameter.EXPONENTIAL_STATE_0, value="bypassed", output_id=output_id)

        with pytest.raises(IndexError, match=f"Output {output_id} exceeds the maximum number of outputs of this QBlox module."):
            platform.set_parameter(alias="QCM", parameter=Parameter.FIR_STATE, value="bypassed", output_id=output_id)

    def test_print_platform(self, platform: Platform):
        """Test print platform."""
        assert str(platform) == str(YAML().dump(platform.to_dict(), io.BytesIO()))

    # I'm leaving this test here, because there is no test_instruments.py, but should be moved there when created
    def test_print_instruments(self, platform: Platform):
        """Test print instruments."""
        assert str(platform.instruments) == str(YAML().dump(platform.instruments._short_dict(), io.BytesIO()))

    def test_serialization(self, platform: Platform):
        """Test that a serialization of the Platform is possible"""
        runcard_dict = platform.to_dict()
        assert isinstance(runcard_dict, dict)

        new_platform = Platform(runcard=Runcard(**runcard_dict))

        is_equal, diffs = compare_objects(platform, new_platform)
        error_message = f"Platforms differ in {len(diffs)} place(s):\n"
        if not is_equal:
            for d in diffs:
                error_message += "-" + d + "\n"
            pytest.fail(error_message, is_equal)


class TestMethods:
    """Unit tests for the methods of the Platform class."""

    def test_session_success(self):
        """Test the session method when everything works successfully."""
        # Create an autospec of the Platform class
        platform = create_autospec(Platform, instance=True)

        # Manually set the session method to the real one
        platform.session = Platform.session.__get__(platform, Platform)

        # Run the session successfully
        with platform.session():
            # Simulate a successful experiment execution
            pass

        # Ensure methods were called in the correct order
        platform.connect.assert_called_once()
        platform.initial_setup.assert_called_once()
        platform.turn_on_instruments.assert_called_once()

        # Ensure cleanup is called in reverse order
        platform.turn_off_instruments.assert_called_once()
        platform.disconnect.assert_called_once()

    def test_session_logs_duration_on_success(self):
        """Test that the session method logs how long the session took when it succeeds."""
        platform = create_autospec(Platform, instance=True)
        platform.session = Platform.session.__get__(platform, Platform)

        with patch("qililab.platform.platform.logger", autospec=True) as mock_logger:
            with platform.session():
                pass

        duration_messages = [
            call.args[0] for call in mock_logger.info.call_args_list if re.match(r"^Platform session took .* seconds$", call.args[0])
        ]
        assert len(duration_messages) == 1
        assert re.match(r"^Platform session took \d+\.\d{2} seconds$", duration_messages[0])

    def test_session_yields_session_object_on_success(self):
        """Test that the session method yields a Session object populated after a successful run."""
        platform = create_autospec(Platform, instance=True)
        platform.session = Platform.session.__get__(platform, Platform)

        with platform.session() as running_session:
            pass

        assert isinstance(running_session, Session)
        assert running_session.success is True
        assert running_session.errors == []
        assert running_session.execution_time is not None
        assert running_session.execution_time >= 0

    def test_session_with_exception(self):
        """Test the session method when an exception occurs during execution."""
        # Create an autospec of the Platform class
        platform = create_autospec(Platform, instance=True)

        # Manually set the session method to the real one
        platform.session = Platform.session.__get__(platform, Platform)

        # Simulate an exception during the experiment
        with pytest.raises(AttributeError, match="Test Error"):
            with platform.session():
                raise AttributeError("Test Error")

        # Ensure methods were called in the correct order before the exception
        platform.connect.assert_called_once()
        platform.initial_setup.assert_called_once()
        platform.turn_on_instruments.assert_called_once()

        # Ensure cleanup is still called in reverse order even after the exception
        platform.turn_off_instruments.assert_called_once()
        platform.disconnect.assert_called_once()

    def test_session_logs_duration_on_exception(self):
        """Test that the session method still logs the duration when the experiment code raises."""
        platform = create_autospec(Platform, instance=True)
        platform.session = Platform.session.__get__(platform, Platform)

        def run_session_raising_error():
            with platform.session():
                raise AttributeError("Test Error")

        with patch("qililab.platform.platform.logger", autospec=True) as mock_logger:
            with pytest.raises(AttributeError, match="Test Error"):
                run_session_raising_error()

        duration_messages = [
            call.args[0] for call in mock_logger.info.call_args_list if re.match(r"^Platform session took .* seconds$", call.args[0])
        ]
        assert len(duration_messages) == 1
        assert re.match(r"^Platform session took \d+\.\d{2} seconds$", duration_messages[0])

    def test_session_yields_session_object_on_exception(self):
        """Test that the session method's Session object records failure when the experiment code raises."""
        platform = create_autospec(Platform, instance=True)
        platform.session = Platform.session.__get__(platform, Platform)

        running_session = None

        def run_session_raising_error():
            nonlocal running_session
            with platform.session() as session:
                running_session = session
                raise AttributeError("Test Error")

        with pytest.raises(AttributeError, match="Test Error"):
            run_session_raising_error()

        assert isinstance(running_session, Session)
        assert running_session.success is False
        assert len(running_session.errors) == 1
        assert isinstance(running_session.errors[0], AttributeError)
        assert str(running_session.errors[0]) == "Test Error"
        assert running_session.execution_time is not None
        assert running_session.execution_time >= 0

    def test_session_yields_session_object_on_cleanup_exception(self):
        """Test that the Session object records failure when execution succeeds but cleanup raises."""
        platform = create_autospec(Platform, instance=True)
        platform.session = Platform.session.__get__(platform, Platform)

        platform.disconnect.side_effect = Exception("Disconnect error")

        running_session = None

        def run_session_with_cleanup_error():
            nonlocal running_session
            with platform.session() as session:
                running_session = session

        with pytest.raises(Exception, match="Disconnect error"):
            run_session_with_cleanup_error()

        assert isinstance(running_session, Session)
        assert running_session.success is False
        assert len(running_session.errors) == 1
        assert isinstance(running_session.errors[0], Exception)
        assert str(running_session.errors[0]) == "Disconnect error"

    def test_session_yields_session_object_on_multiple_cleanup_exceptions(self):
        """Test that the Session object records an ExceptionGroup when multiple cleanup calls raise."""
        platform = create_autospec(Platform, instance=True)
        platform.session = Platform.session.__get__(platform, Platform)

        platform.turn_off_instruments.side_effect = Exception("Turn off instruments error")
        platform.disconnect.side_effect = Exception("Disconnect error")

        running_session = None

        def run_session_with_cleanup_errors():
            nonlocal running_session
            with platform.session() as session:
                running_session = session

        with pytest.raises(ExceptionGroup):
            run_session_with_cleanup_errors()

        assert isinstance(running_session, Session)
        assert running_session.success is False
        assert [str(error) for error in running_session.errors] == ["Turn off instruments error", "Disconnect error"]

    def test_session_yields_session_object_on_execution_and_cleanup_exceptions(self):
        """Test that the Session object records an ExceptionGroup when execution and cleanup both raise."""
        platform = create_autospec(Platform, instance=True)
        platform.session = Platform.session.__get__(platform, Platform)

        platform.turn_off_instruments.side_effect = Exception("Turn off instruments error")
        platform.disconnect.side_effect = Exception("Disconnect error")

        running_session = None

        def run_session_raising_execution_error():
            nonlocal running_session
            with platform.session() as session:
                running_session = session
                raise AttributeError("Execution error")

        with pytest.raises(ExceptionGroup):
            run_session_raising_execution_error()

        assert isinstance(running_session, Session)
        assert running_session.success is False
        assert [str(error) for error in running_session.errors] == [
            "Execution error",
            "Turn off instruments error",
            "Disconnect error",
        ]

    def test_session_yields_session_object_on_keyboard_interrupt(self):
        """Test that an interrupted session is reported as a failure and still cleans up."""
        platform = create_autospec(Platform, instance=True)
        platform.session = Platform.session.__get__(platform, Platform)

        running_session = None

        def run_session_interrupted():
            nonlocal running_session
            with platform.session() as session:
                running_session = session
                raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            run_session_interrupted()

        assert running_session.success is False
        assert len(running_session.errors) == 1
        assert isinstance(running_session.errors[0], KeyboardInterrupt)

        platform.turn_off_instruments.assert_called_once()
        platform.disconnect.assert_called_once()

    def test_session_runs_remaining_cleanup_after_interrupt_in_cleanup(self):
        """Test that an interrupt in a cleanup method does not stop the remaining cleanup methods."""
        platform = create_autospec(Platform, instance=True)
        platform.session = Platform.session.__get__(platform, Platform)

        # turn_off_instruments is the first cleanup method to run, disconnect the second
        platform.turn_off_instruments.side_effect = KeyboardInterrupt
        platform.disconnect.side_effect = Exception("Disconnect error")

        running_session = None

        def run_session_interrupted_during_cleanup():
            nonlocal running_session
            with platform.session() as session:
                running_session = session

        with pytest.raises(BaseExceptionGroup) as exc_info:
            run_session_interrupted_during_cleanup()

        # The interrupt did not prevent disconnect from running, and both errors are reported
        platform.turn_off_instruments.assert_called_once()
        platform.disconnect.assert_called_once()
        assert [type(error) for error in exc_info.value.exceptions] == [KeyboardInterrupt, Exception]
        assert running_session.success is False
        assert [type(error) for error in running_session.errors] == [KeyboardInterrupt, Exception]

    def test_session_with_exception_in_setup(self):
        """Test the session method when an error occurs before turning on instruments."""
        # Create an autospec of the Platform class
        platform = create_autospec(Platform, instance=True)

        # Manually set the session method to the real one
        platform.session = Platform.session.__get__(platform, Platform)

        # Raise an exception after connect() and initial_setup() but before turn_on_instruments()
        platform.turn_on_instruments.side_effect = Exception("Instrument failure")

        # Simulate an error after connect() and initial_setup() but before turn_on_instruments()
        with pytest.raises(Exception, match="Instrument failure"):
            with platform.session():
                # The exception will occur inside the context
                pass

        # Ensure methods were called until the point of failure
        platform.connect.assert_called_once()
        platform.initial_setup.assert_called_once()
        platform.turn_on_instruments.assert_called_once()

        # Ensure turn_off_instruments is not called, but disconnect is called
        platform.turn_off_instruments.assert_not_called()
        platform.disconnect.assert_called_once()

    def test_session_with_exception_in_cleanup(self):
        """Test the session method when an exception occurs during cleanup."""
        # Create an autospec of the Platform class
        platform = create_autospec(Platform, instance=True)

        # Manually set the session method to the real one
        platform.session = Platform.session.__get__(platform, Platform)

        # Simulate turn_off_instruments failing
        platform.turn_off_instruments.side_effect = Exception("Turn off instruments error")

        # Simulate no exception during the experiment, but failure during cleanup
        with pytest.raises(Exception, match="Turn off instruments error"):
            with platform.session():
                # No exception during the experiment
                pass

        # Ensure methods were called in the correct order
        platform.connect.assert_called_once()
        platform.initial_setup.assert_called_once()
        platform.turn_on_instruments.assert_called_once()

        # Ensure the exception is raised in cleanup
        platform.turn_off_instruments.assert_called_once()
        platform.disconnect.assert_called_once()

    def test_session_with_multiple_exceptions_in_cleanup(self):
        """Test the session method when multiple exceptions occur during cleanup."""
        # Create an autospec of the Platform class
        platform = create_autospec(Platform, instance=True)

        # Manually set the session method to the real one
        platform.session = Platform.session.__get__(platform, Platform)

        # Simulate turn_off_instruments and disconnect failing
        platform.turn_off_instruments.side_effect = Exception("Turn off instruments error")
        platform.disconnect.side_effect = Exception("Disconnect error")

        with pytest.raises(ExceptionGroup) as exc_info:
            with platform.session():
                pass

        # Ensure ExceptionGroup has captured all exceptions
        assert len(exc_info.value.exceptions) == 2
        assert str(exc_info.value.exceptions[0]) == "Turn off instruments error"
        assert str(exc_info.value.exceptions[1]) == "Disconnect error"

        # Ensure methods were called in the correct order
        platform.connect.assert_called_once()
        platform.initial_setup.assert_called_once()
        platform.turn_on_instruments.assert_called_once()
        platform.turn_off_instruments.assert_called_once()
        platform.disconnect.assert_called_once()

    def test_session_with_exception_and_cleanup_errors(self):
        """Test the session method when both an execution error and cleanup errors occur together."""
        # Create an autospec of the Platform class
        platform = create_autospec(Platform, instance=True)

        # Manually set the session method to the real one
        platform.session = Platform.session.__get__(platform, Platform)

        # Simulate turn_off_instruments and disconnect failing during cleanup
        platform.turn_off_instruments.side_effect = Exception("Turn off instruments error")
        platform.disconnect.side_effect = Exception("Disconnect error")

        def run_session_raising_execution_error():
            with platform.session():
                raise AttributeError("Execution error")

        with pytest.raises(ExceptionGroup) as exc_info:
            run_session_raising_execution_error()

        # Ensure the ExceptionGroup contains the execution error followed by the cleanup errors
        assert len(exc_info.value.exceptions) == 3
        assert str(exc_info.value.exceptions[0]) == "Execution error"
        assert str(exc_info.value.exceptions[1]) == "Turn off instruments error"
        assert str(exc_info.value.exceptions[2]) == "Disconnect error"

        # Ensure methods were called in the correct order
        platform.connect.assert_called_once()
        platform.initial_setup.assert_called_once()
        platform.turn_on_instruments.assert_called_once()
        platform.turn_off_instruments.assert_called_once()
        platform.disconnect.assert_called_once()

    def test_execute_experiment(self, override_settings):
        """Test the execute_experiment method of the Platform class."""
        # Create an autospec of the Platform class
        platform = create_autospec(Platform, instance=True)

        # Manually set the execute_experiment method to the real one
        platform.execute_experiment = MethodType(Platform.execute_experiment, platform)

        # Mock database manager
        mock_database = MagicMock()
        mock_database.database_schema = "qaas"
        platform.db_manager = mock_database
        platform.save_experiment_results_in_database = True

        # Create an autospec of the Experiment class and Calibration class
        mock_experiment = create_autospec(Experiment)

        expected_results_path = "mock/results/path/data.h5"

        # Mock the ExperimentExecutor to ensure it's used correctly
        with patch("qililab.platform.platform.ExperimentExecutor") as MockExecutor:
            # Mock instance of ExperimentExecutor
            mock_executor_instance = MockExecutor.return_value
            mock_executor_instance.execute.return_value = expected_results_path

            # Call the method under test
            platform.db_manager = None
            with override_settings(
                experiment_results_save_in_database=False,
                experiment_live_plot_enabled=False,
                experiment_live_plot_on_slurm=False,
            ):
                results_path = platform.execute_experiment(experiment=mock_experiment)

            # Check that ExperimentExecutor was instantiated with the correct arguments
            MockExecutor.assert_called_once_with(
                platform=platform,
                experiment=mock_experiment,
                job_id=None,
                sample=None,
                cooldown=None,
            )

            # Ensure the execute method was called on the ExperimentExecutor instance
            mock_executor_instance.execute.assert_called_once()

            # Ensure that execute_experiment returns the correct value
            assert results_path == expected_results_path

    def test_execute_experiment_raises_reference_error(self, override_settings):
        """Test that execute() raises ReferenceError when get_db_manager() fails."""

        # Create an autospec of the Platform class
        platform = create_autospec(Platform, instance=True)

        # Manually set the execute_experiment method to the real one
        platform.execute_experiment = MethodType(Platform.execute_experiment, platform)

        platform.db_manager = None
        platform.save_experiment_results_in_database = True

        # Create an autospec of the Experiment class and Calibration class
        mock_experiment = create_autospec(Experiment)

        expected_results_path = "mock/results/path/data.h5"

        with override_settings(
            experiment_results_save_in_database=True,
            experiment_live_plot_enabled=False,
            experiment_live_plot_on_slurm=False,
        ):
            with patch.object(platform, "load_db_manager", side_effect=ReferenceError):
                with pytest.raises(
                    ReferenceError, match="Missing initialization information at the desired database '.ini' path."
                ):
                    # Mock the ExperimentExecutor to ensure it's used correctly
                    with patch("qililab.platform.platform.ExperimentExecutor") as MockExecutor:
                        # Mock instance of ExperimentExecutor
                        mock_executor_instance = MockExecutor.return_value
                        mock_executor_instance.execute.return_value = expected_results_path

                        platform.execute_experiment(experiment=mock_experiment)

    def test_execute_experiment_loads_qaas_db_manager(self, override_settings):
        """Test that execute_experiment loads a 'qaas' database manager when none is loaded."""
        platform = create_autospec(Platform, instance=True)
        platform.execute_experiment = MethodType(Platform.execute_experiment, platform)
        platform.db_manager = None

        mock_experiment = create_autospec(Experiment)

        with override_settings(
            experiment_results_save_in_database=True,
            experiment_live_plot_enabled=False,
            experiment_live_plot_on_slurm=False,
        ):
            with patch.object(platform, "load_db_manager") as mock_load_db_manager:
                with patch("qililab.platform.platform.ExperimentExecutor"):
                    platform.execute_experiment(experiment=mock_experiment, job_id=1, sample="sample", cooldown="cd")

        mock_load_db_manager.assert_called_once_with(database_schema="qaas")

    def test_execute_qprogram_with_qblox(self, platform: Platform):
        """Test that the execute method compiles the qprogram, calls the buses to run and return the results."""
        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        readout_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        weights_wf = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
        qprogram = QProgram()
        qprogram.play(bus="drive_line_q0_bus", waveform=drive_wf)
        qprogram.play(bus="drive_line_q1_bus", waveform=drive_wf)
        qprogram.sync()
        qprogram.play(bus="feedline_input_output_bus", waveform=readout_wf)
        qprogram.play(bus="feedline_input_output_bus_1", waveform=readout_wf)
        m0 = qprogram.qblox.acquire(bus="feedline_input_output_bus", weights=weights_wf)
        m1 = qprogram.qblox.acquire(bus="feedline_input_output_bus_1", weights=weights_wf)

        with (
            patch("qililab.platform.platform.open", create=True) as patched_open,
            patch.object(Bus, "upload_qpysequence") as upload,
            patch.object(Bus, "run") as run,
            patch.object(Bus, "acquire_qprogram_results") as acquire_qprogram_results,
            patch.object(QbloxModule, "sync_sequencer") as sync_sequencer,
            patch.object(QbloxModule, "desync_sequencer") as desync_sequencer,
        ):
            acquire_qprogram_results.return_value = [_raw_acquisition(path0=[1.0], path1=[2.0])]
            first_execution_results = platform.execute_qprogram(qprogram=qprogram)

            acquire_qprogram_results.return_value = [_raw_acquisition(path0=[4.0], path1=[5.0])]
            second_execution_results = platform.execute_qprogram(qprogram=qprogram)

            _ = platform.execute_qprogram(qprogram=qprogram, debug=True)

        # assert upload executed at each call (4 because there are 4 buses)
        assert upload.call_count == 12

        # assert run executed all three times (12 because there are 4 buses)
        assert run.call_count == 12
        # only readout buses
        assert acquire_qprogram_results.call_count == 6
        # called as many times as run
        assert sync_sequencer.call_count == 12
        assert desync_sequencer.call_count == 12
        acquire_qprogram_results.assert_called_with(acquisitions=ANY, channel_id=ANY, scope=False)
        assert [(record.bus, record.name) for record in first_execution_results.measurements] == [
            ("feedline_input_output_bus", "m0"),
            ("feedline_input_output_bus_1", "m1"),
        ]
        assert first_execution_results.get(m0).dims == ("IQ",)
        assert first_execution_results.get(m0).values.tolist() == [1.0, 2.0]
        assert first_execution_results.get(m1).values.tolist() == [1.0, 2.0]
        assert second_execution_results.get(m0).values.tolist() == [4.0, 5.0]
        assert second_execution_results.get(m1).values.tolist() == [4.0, 5.0]

        # assure only one debug was called
        assert patched_open.call_count == 1

    def test_execute_qprogram_with_qblox_and_qdac(self, platform_qblox_qdac: Platform):
        """Test that the execute method compiles the qprogram, calls the buses to run and return the results."""
        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        readout_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        weights_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qdac_wf = Square(amplitude=1.0, duration=100)
        qprogram = QProgram()
        qprogram.qdac.play(bus="qdac_bus_1", waveform=qdac_wf, dwell=2)
        qprogram.qdac.set_offset(bus="qdac_bus_2", offset=1)
        qprogram.qdac.set_trigger(bus="qdac_bus_1", duration=10e-6, outputs=[1])
        qprogram.play(bus="drive", waveform=drive_wf)
        measurement = qprogram.measure(bus="resonator", waveform=readout_wf, weights=weights_wf)

        with (
            patch("qililab.platform.platform.open", create=True) as patched_open,
            patch.object(Bus, "upload_qpysequence") as upload,
            patch.object(Bus, "run") as run,
            patch.object(Bus, "acquire_qprogram_results") as acquire_qprogram_results,
            patch.object(QbloxModule, "sync_sequencer") as sync_sequencer,
            patch.object(QbloxModule, "desync_sequencer") as desync_sequencer,
            # Mock Qdac functions without connecting
            patch.object(QDevilQDac2, "upload_voltage_list") as upload_voltage_list,
            patch.object(QDevilQDac2, "set_start_marker_external_trigger") as set_start_marker_external_trigger,
            patch.object(QDevilQDac2, "start") as start,
        ):
            acquire_qprogram_results.return_value = [_raw_acquisition(path0=[1.0], path1=[2.0])]
            first_execution_results = platform_qblox_qdac.execute_qprogram(qprogram=qprogram)

            acquire_qprogram_results.return_value = [_raw_acquisition(path0=[4.0], path1=[5.0])]
            second_execution_results = platform_qblox_qdac.execute_qprogram(qprogram=qprogram)

            _ = platform_qblox_qdac.execute_qprogram(qprogram=qprogram, debug=True)

        # assert upload executed each time (6 because there are 2 buses)
        assert upload.call_count == 6

        # assert run executed all three times (6 because there are 2 buses)
        assert run.call_count == 6
        # only readout buses
        assert acquire_qprogram_results.call_count == 3
        # called as many times as run
        assert sync_sequencer.call_count == 6
        assert desync_sequencer.call_count == 6
        assert [(record.bus, record.name) for record in first_execution_results.measurements] == [("resonator", "m0")]
        assert first_execution_results.get(measurement).values.tolist() == [1.0, 2.0]
        assert second_execution_results.get(measurement).values.tolist() == [4.0, 5.0]
        # called as many times as executes
        assert upload_voltage_list.call_count == 3
        # called as many times as executes
        assert set_start_marker_external_trigger.call_count == 3
        # called as many times as executes
        assert start.call_count == 3

        # assure only one debug was called
        assert patched_open.call_count == 1

    def test_execute_qprogram_with_qblox_and_multiple_qdacs(self, platform_qblox_qdacs: Platform):
        """Test that the execute method compiles the qprogram, calls the buses to run and return the results."""
        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        readout_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        weights_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qdac_wf = Square(amplitude=1.0, duration=100)
        qprogram = QProgram()
        qprogram.qdac.play(bus="qdac_bus_1", waveform=qdac_wf, dwell=2)
        qprogram.qdac.set_offset(bus="qdac2_bus_1", offset=1)
        qprogram.qdac.set_trigger(bus="qdac_bus_1", duration=10e-6, outputs=[1])
        qprogram.play(bus="drive", waveform=drive_wf)
        measurement = qprogram.measure(bus="resonator", waveform=readout_wf, weights=weights_wf)

        # Retrieve the qdac_2 instrument instance from the platform to patch it directly
        qdac_2_instrument = next(
            instrument
            for instrument in platform_qblox_qdacs.instruments.elements
            if isinstance(instrument, QDevilQDac2) and instrument.alias == "qdac_2"
        )
        mock_device = MagicMock()
        mock_device.name = "qdac_2"
        qdac_2_instrument.device = mock_device
        # Simulate that channel 1 of qdac_2 already has a dc list uploaded
        qdac_2_instrument._cache_dc = {"qdac_2_1": True}

        with (
            patch("qililab.platform.platform.open", create=True) as patched_open,
            patch.object(Bus, "upload_qpysequence") as upload,
            patch.object(Bus, "run") as run,
            patch.object(Bus, "acquire_qprogram_results") as acquire_qprogram_results,
            patch.object(QbloxModule, "sync_sequencer") as sync_sequencer,
            patch.object(QbloxModule, "desync_sequencer") as desync_sequencer,
            # Mock Qdac functions without connecting
            patch.object(QDevilQDac2, "upload_voltage_list") as upload_voltage_list,
            patch.object(QDevilQDac2, "set_out_external_trigger") as set_out_external_trigger,
            patch.object(QDevilQDac2, "set_in_external_trigger") as set_in_external_trigger,
            patch.object(QDevilQDac2, "set_start_marker_external_trigger") as set_start_marker_external_trigger,
            patch.object(QDevilQDac2, "start") as start,
        ):
            acquire_qprogram_results.return_value = [_raw_acquisition(path0=[1.0], path1=[2.0])]
            first_execution_results = platform_qblox_qdacs.execute_qprogram(qprogram=qprogram)

            acquire_qprogram_results.return_value = [_raw_acquisition(path0=[4.0], path1=[5.0])]
            second_execution_results = platform_qblox_qdacs.execute_qprogram(qprogram=qprogram)

            _ = platform_qblox_qdacs.execute_qprogram(qprogram=qprogram, debug=True)

        # assert upload executed each time (6 because there are 2 buses)
        assert upload.call_count == 6

        # assert run executed all three times (6 because there are 2 buses)
        assert run.call_count == 6
        # only readout buses
        assert acquire_qprogram_results.call_count == 3
        # called as many times as run
        assert sync_sequencer.call_count == 6
        assert desync_sequencer.call_count == 6
        assert [(record.bus, record.name) for record in first_execution_results.measurements] == [("resonator", "m0")]
        assert first_execution_results.get(measurement).values.tolist() == [1.0, 2.0]
        assert second_execution_results.get(measurement).values.tolist() == [4.0, 5.0]
        # called as many times as executes
        assert upload_voltage_list.call_count == 3
        # called as many times as executes
        assert set_out_external_trigger.call_count == 3
        # called as many times as executes
        assert set_in_external_trigger.call_count == 3
        # called as many times as executes
        assert set_start_marker_external_trigger.call_count == 3
        # called as many times as executes
        assert start.call_count == 6

        # assure only one debug was called
        assert patched_open.call_count == 1

    def test_execute_qprogram_with_qblox_and_multiple_qdacs_raises_error(self, platform_qblox_qdacs_no_trigger: Platform):
        """Test that the execute method compiles the qprogram, calls the buses to run and return the results."""
        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        readout_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        weights_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qdac_wf = Square(amplitude=1.0, duration=100)
        qprogram = QProgram()
        qprogram.qdac.play(bus="qdac_bus_1", waveform=qdac_wf, dwell=2)
        qprogram.qdac.set_offset(bus="qdac2_bus_1", offset=1)
        qprogram.qdac.set_trigger(bus="qdac_bus_1", duration=10e-6, outputs=[1])
        qprogram.play(bus="drive", waveform=drive_wf)
        qprogram.measure(bus="resonator", waveform=readout_wf, weights=weights_wf)

        error_text = "Multiple QDAC-II instruments used but no Output trigger instrument given."
        with pytest.raises(ValueError, match=error_text):
            platform_qblox_qdacs_no_trigger.execute_qprogram(qprogram=qprogram)

    def test_execute_qprogram_with_qblox_and_qdac_back(self, platform_qblox_qdac: Platform):
        """Test that the execute method compiles the qprogram, calls the buses to run and return the results."""
        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        readout_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        weights_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qdac_wf = Square(amplitude=1.0, duration=100)
        qprogram = QProgram()
        qprogram.qdac.play(bus="qdac_bus_1", waveform=qdac_wf, dwell=2)
        qprogram.qdac.set_offset(bus="qdac_bus_2", offset=1)
        qprogram.qdac.wait_trigger(bus="qdac_bus_1", port=1)
        qprogram.play(bus="drive", waveform=drive_wf)
        measurement = qprogram.measure(bus="resonator", waveform=readout_wf, weights=weights_wf)

        with (
            patch("qililab.platform.platform.open", create=True) as patched_open,
            patch.object(Bus, "upload_qpysequence") as upload,
            patch.object(Bus, "run") as run,
            patch.object(Bus, "acquire_qprogram_results") as acquire_qprogram_results,
            patch.object(QbloxModule, "sync_sequencer") as sync_sequencer,
            patch.object(QbloxModule, "desync_sequencer") as desync_sequencer,
            # Mock Qdac functions without connecting
            patch.object(QDevilQDac2, "upload_voltage_list") as upload_voltage_list,
            patch.object(QDevilQDac2, "set_in_external_trigger") as set_in_external_trigger,
            patch.object(QDevilQDac2, "start") as start,
        ):
            acquire_qprogram_results.return_value = [_raw_acquisition(path0=[1.0], path1=[2.0])]
            first_execution_results = platform_qblox_qdac.execute_qprogram(qprogram=qprogram)

            acquire_qprogram_results.return_value = [_raw_acquisition(path0=[4.0], path1=[5.0])]
            second_execution_results = platform_qblox_qdac.execute_qprogram(qprogram=qprogram)

            _ = platform_qblox_qdac.execute_qprogram(qprogram=qprogram, debug=True)

        # assert upload executed each time (6 because there are 2 buses)
        assert upload.call_count == 6

        # assert run executed all three times (6 because there are 2 buses)
        assert run.call_count == 6
        # only readout buses
        assert acquire_qprogram_results.call_count == 3
        # called as many times as run
        assert sync_sequencer.call_count == 6
        assert desync_sequencer.call_count == 6
        assert [(record.bus, record.name) for record in first_execution_results.measurements] == [("resonator", "m0")]
        assert first_execution_results.get(measurement).values.tolist() == [1.0, 2.0]
        assert second_execution_results.get(measurement).values.tolist() == [4.0, 5.0]
        # called as many times as executes
        assert upload_voltage_list.call_count == 3
        # called as many times as executes
        assert set_in_external_trigger.call_count == 3
        # called as many times as executes
        assert start.call_count == 3

        # assure only one debug was called
        assert patched_open.call_count == 1

    def test_compile_and_execute_qprogram_with_qdac_triggering_qblox_wait_trigger(self, platform_qblox_qdac: Platform):
        """The QDAC fires a trigger the Qblox buses wait on: the compiled Q1ASM and QDAC calls (identical when the
        same QProgram is compiled again), the external trigger enabled on the cluster, and the QDAC started after
        the Qblox buses run."""
        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        readout_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        ramp_wf = Arbitrary(samples=np.array([0.0, 0.1, 0.2, 0.3, 0.2, 0.1, 0.0]))
        qprogram = QProgram()
        qprogram.qdac.play(bus="qdac_bus_1", waveform=ramp_wf, dwell=2)
        qprogram.qdac.set_trigger(bus="qdac_bus_1", duration=10e-6, position="start", outputs=[1])
        qprogram.qdac.set_offset(bus="qdac_bus_2", offset=0.1)
        with qprogram.average(10):
            qprogram.qblox.wait_trigger(bus="drive", duration=100)
            qprogram.play(bus="drive", waveform=drive_wf)
            qprogram.sync()
            qprogram.measure(bus="resonator", waveform=readout_wf, weights=readout_wf)

        with (
            patch.object(QDevilQDac2, "upload_voltage_list") as upload_voltage_list,
            patch.object(QDevilQDac2, "set_start_marker_external_trigger") as set_start_marker_external_trigger,
            patch.object(QDevilQDac2, "set_parameter") as set_parameter,
        ):
            output = platform_qblox_qdac.compile_qprogram(qprogram=qprogram)
            second_output = platform_qblox_qdac.compile_qprogram(qprogram=qprogram)

        drive_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             10, R0
            avg_0:
                            wait_trigger     15, 100
                            play             0, 1, 40
                            wait             160
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        resonator_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             10, R0
            avg_0:
                            wait_trigger     15, 100
                            wait             40
                            play             0, 1, 40
                            acquire_weighed  0, 0, 0, 1, 120
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        for compiled in (output, second_output):
            assert is_q1asm_equal(compiled.qblox.sequences["drive"], drive_str)
            assert is_q1asm_equal(compiled.qblox.sequences["resonator"], resonator_str)
            assert compiled.qblox.requires_external_trigger is True
            assert compiled.qdac.trigger_position == "front"
        assert upload_voltage_list.call_args_list == 2 * [
            call(waveform=ramp_wf, channel_id=1, dwell_us=2, sync_delay_s=0, repetitions=1, stepped=False)
        ]
        assert set_start_marker_external_trigger.call_args_list == 2 * [
            call(channel_id=1, out_port=1, trigger="trigger_qdac_bus_1_1_start", width_s=10e-6)
        ]
        assert set_parameter.call_args_list == 2 * [call(parameter=Parameter.VOLTAGE, value=0.1, channel_id=2)]

        with (
            patch.object(Bus, "upload_qpysequence"),
            patch.object(Bus, "run") as run,
            patch.object(Bus, "acquire_qprogram_results", return_value=[]),
            patch.object(QbloxModule, "sync_sequencer"),
            patch.object(QbloxModule, "desync_sequencer"),
            patch.object(QDevilQDac2, "start") as start,
            patch.object(QbloxClusterController, "set_ext_trigger") as set_ext_trigger,
        ):
            execution = MagicMock()
            execution.attach_mock(run, "run")
            execution.attach_mock(start, "start")
            platform_qblox_qdac.execute_compilation_output(output)

        set_ext_trigger.assert_called_once()
        assert execution.mock_calls == [call.run(), call.run(), call.start()]

    def test_compile_and_execute_qprogram_with_qdac_triggering_qblox_if_trigger(self, platform_qblox_qdac: Platform):
        """The QDAC steps a voltage list and fires a trigger per step, gating a Qblox qp.if_trigger() whose wait time
        comes from the QDAC dwell: compiled Q1ASM and QDAC calls, external trigger, QDAC started after the run."""
        ramp_wf = Arbitrary(samples=np.array([0.0, 0.1, 0.2, 0.3, 0.2, 0.1, 0.0]))
        qprogram = QProgram()
        qprogram.qdac.play(bus="qdac_bus_1", waveform=ramp_wf, dwell=3)
        qprogram.qdac.set_trigger(bus="qdac_bus_1", duration=100e-6, position="step", outputs=[1])
        with qprogram.if_trigger():
            with qprogram.average(shots=10):
                qprogram.qblox.acquire(
                    bus="resonator",
                    weights=IQPair(I=Square(amplitude=1.0, duration=100), Q=Square(amplitude=0.0, duration=100)),
                )

        with (
            patch.object(QDevilQDac2, "upload_voltage_list") as upload_voltage_list,
            patch.object(QDevilQDac2, "set_start_marker_external_trigger") as set_start_marker_external_trigger,
        ):
            output = platform_qblox_qdac.compile_qprogram(qprogram=qprogram)
            second_output = platform_qblox_qdac.compile_qprogram(qprogram=qprogram)

        resonator_str = """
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
        for compiled in (output, second_output):
            assert list(compiled.qblox.sequences) == ["resonator"]
            assert is_q1asm_equal(compiled.qblox.sequences["resonator"], resonator_str)
            assert compiled.qblox.requires_external_trigger is True
            assert compiled.qdac.trigger_position == "front"
        assert upload_voltage_list.call_args_list == 2 * [
            call(waveform=ramp_wf, channel_id=1, dwell_us=3, sync_delay_s=0, repetitions=1, stepped=False)
        ]
        assert set_start_marker_external_trigger.call_args_list == 2 * [
            call(channel_id=1, out_port=1, trigger="trigger_qdac_bus_1_1_step", width_s=100e-6, step=True)
        ]

        with (
            patch.object(Bus, "upload_qpysequence"),
            patch.object(Bus, "run") as run,
            patch.object(Bus, "acquire_qprogram_results", return_value=[]),
            patch.object(QbloxModule, "sync_sequencer"),
            patch.object(QbloxModule, "desync_sequencer"),
            patch.object(QDevilQDac2, "start") as start,
            patch.object(QbloxClusterController, "set_ext_trigger") as set_ext_trigger,
        ):
            execution = MagicMock()
            execution.attach_mock(run, "run")
            execution.attach_mock(start, "start")
            platform_qblox_qdac.execute_compilation_output(output)

        set_ext_trigger.assert_called_once()
        assert execution.mock_calls == [call.run(), call.start()]

    def test_compile_and_execute_qprogram_with_measure_reset_bus_mapping_and_calibration(
        self, platform_qblox_qdac: Platform
    ):
        """Active reset written on logical buses: the latch is enabled on the mapped control bus, and executing sets
        up the trigger network, with its trigger address, on the mapped measurement bus."""
        readout_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        calibration = Calibration()
        calibration.add_waveform(bus="resonator", name="readout", waveform=readout_wf)
        calibration.add_weights(bus="resonator", name="weights", weights=readout_wf)
        calibration.add_waveform(
            bus="drive", name="drag_reset", waveform=IQDrag(amplitude=0.5, duration=40, num_sigmas=4, drag_coefficient=0.5)
        )
        qprogram = QProgram()
        with qprogram.average(10):
            qprogram.qblox.measure_reset(
                bus="readout_bus",
                waveform="readout",
                weights="weights",
                control_bus="drive_bus",
                reset_pulse="drag_reset",
                trigger_address=3,
            )
        bus_mapping = {"readout_bus": "resonator", "drive_bus": "drive"}

        output = platform_qblox_qdac.compile_qprogram(qprogram=qprogram, bus_mapping=bus_mapping, calibration=calibration)
        second_output = platform_qblox_qdac.compile_qprogram(
            qprogram=qprogram, bus_mapping=bus_mapping, calibration=calibration
        )

        drive_str = """
            setup:
                            set_latch_en     1, 4
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             10, R0
            avg_0:
                            latch_rst        4
                            wait             156
                            wait             400
                            set_cond         1, 4, 0, 40
                            play             0, 1, 40
                            set_cond         0, 0, 0, 4
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        resonator_str = """
            setup:
                            wait_sync        4
                            set_mrk          0
                            upd_param        4

            main:
                            move             10, R0
            avg_0:
                            play             0, 1, 40
                            acquire_weighed  0, 0, 0, 1, 120
                            wait             440
                            loop             R0, @avg_0
                            set_mrk          0
                            upd_param        4
                            stop
        """
        for compiled in (output, second_output):
            assert is_q1asm_equal(compiled.qblox.sequences["drive"], drive_str)
            assert is_q1asm_equal(compiled.qblox.sequences["resonator"], resonator_str)
            assert compiled.qblox.requires_external_trigger is False
            assert compiled.qdac is None

        controller = next(
            controller
            for controller in platform_qblox_qdac.instrument_controllers.elements
            if isinstance(controller, QbloxClusterController)
        )
        with (
            patch.object(controller, "device", create=True) as device,
            patch.object(Bus, "_setup_trigger_network", autospec=True) as setup_trigger_network,
            patch.object(Bus, "upload_qpysequence"),
            patch.object(Bus, "run"),
            patch.object(Bus, "acquire_qprogram_results", return_value=[]),
            patch.object(QbloxModule, "sync_sequencer"),
            patch.object(QbloxModule, "desync_sequencer"),
            patch.object(QbloxClusterController, "set_ext_trigger") as set_ext_trigger,
        ):
            platform_qblox_qdac.execute_compilation_output(output)

        setup_trigger_network.assert_called_once_with(platform_qblox_qdac.buses.get(alias="resonator"), trigger_address=3)
        device.reset_trigger_monitor_count.assert_called_once_with(address=3)
        set_ext_trigger.assert_not_called()

    def test_execute_qprogram_with_qblox_and_qdac_no_crosstalk(self, platform_qblox_qdac: Platform, calibration:Calibration):
        """Test that the execute method compiles the qprogram, calls the buses to run and return the results."""
        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        readout_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        weights_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qdac_wf = Square(amplitude=1.0, duration=100)
        qprogram = QProgram()
        qprogram.qdac.play(bus="qdac_bus_1", waveform=qdac_wf, dwell=2)
        qprogram.qdac.set_offset(bus="qdac_bus_2", offset=1)
        qprogram.qdac.wait_trigger(bus="qdac_bus_1", port=1)
        qprogram.play(bus="drive", waveform=drive_wf)
        measurement = qprogram.measure(bus="resonator", waveform=readout_wf, weights=weights_wf)

        expected_crosstalk = CrosstalkMatrix.from_buses(buses={"qdac_bus": {"qdac_bus": 0.1}})
        platform_qblox_qdac.set_crosstalk(expected_crosstalk)
        calibration.crosstalk_matrix = platform_qblox_qdac.crosstalk

        with (
            patch("qililab.platform.platform.open", create=True) as patched_open,
            patch.object(Bus, "upload_qpysequence") as upload,
            patch.object(Bus, "run") as run,
            patch.object(Bus, "acquire_qprogram_results") as acquire_qprogram_results,
            patch.object(QbloxModule, "sync_sequencer") as sync_sequencer,
            patch.object(QbloxModule, "desync_sequencer") as desync_sequencer,
            # Mock Qdac functions without connecting
            patch.object(QDevilQDac2, "upload_voltage_list") as upload_voltage_list,
            patch.object(QDevilQDac2, "set_in_external_trigger") as set_in_external_trigger,
            patch.object(QDevilQDac2, "start") as start,
        ):
            acquire_qprogram_results.return_value = [_raw_acquisition(path0=[1.0], path1=[2.0])]
            first_execution_results = platform_qblox_qdac.execute_qprogram(qprogram=qprogram, calibration=calibration, crosstalk=False)

            acquire_qprogram_results.return_value = [_raw_acquisition(path0=[4.0], path1=[5.0])]
            second_execution_results = platform_qblox_qdac.execute_qprogram(qprogram=qprogram, crosstalk=False)

            _ = platform_qblox_qdac.execute_qprogram(qprogram=qprogram, debug=True, crosstalk=False)

        # assert upload executed each time (6 because there are 2 buses)
        assert upload.call_count == 6

        # assert run executed all three times (6 because there are 2 buses)
        assert run.call_count == 6
        # only readout buses
        assert acquire_qprogram_results.call_count == 3
        # called as many times as run
        assert sync_sequencer.call_count == 6
        assert desync_sequencer.call_count == 6
        assert [(record.bus, record.name) for record in first_execution_results.measurements] == [("resonator", "m0")]
        assert first_execution_results.get(measurement).values.tolist() == [1.0, 2.0]
        assert second_execution_results.get(measurement).values.tolist() == [4.0, 5.0]
        # called as many times as executes
        assert upload_voltage_list.call_count == 3
        # called as many times as executes
        assert set_in_external_trigger.call_count == 3
        # called as many times as executes
        assert start.call_count == 3

        # assure only one debug was called
        assert patched_open.call_count == 1

        assert calibration.crosstalk_matrix == expected_crosstalk

    def _qblox_qdac_crosstalk_qprogram(self) -> QProgram:
        """Build a QProgram that spans both Qblox (drive/resonator) and Qdac (qdac_bus_*) buses."""
        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        readout_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        weights_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qdac_wf = Square(amplitude=1.0, duration=100)
        qprogram = QProgram()
        qprogram.qdac.play(bus="qdac_bus_1", waveform=qdac_wf, dwell=2)
        qprogram.qdac.set_offset(bus="qdac_bus_2", offset=1)
        qprogram.qdac.wait_trigger(bus="qdac_bus_1", port=1)
        qprogram.play(bus="drive", waveform=drive_wf)
        qprogram.measure(bus="resonator", waveform=readout_wf, weights=weights_wf)
        return qprogram

    def test_compile_qprogram_crosstalk_false_clears_dc_and_ac_matrices(self, platform_qblox_qdac: Platform):
        """With crosstalk=False, compile_qprogram must strip BOTH the DC and AC crosstalk matrices
        from the calibration handed to the compilers, without mutating the caller's calibration."""
        qprogram = self._qblox_qdac_crosstalk_qprogram()

        dc_matrix = CrosstalkMatrix.from_buses(buses={"qdac_bus_1": {"qdac_bus_1": 0.1}})
        ac_matrix = CrosstalkMatrix.from_buses(buses={"drive": {"drive": 0.2}})
        calibration = Calibration()
        calibration.crosstalk_matrix = dc_matrix
        calibration.crosstalk_matrix_ac = ac_matrix

        captured: dict[str, Calibration] = {}

        def capture_qblox(*_args, **kwargs):
            captured["qblox"] = kwargs["calibration"]
            return MagicMock()

        def capture_qdac(*_args, **kwargs):
            captured["qdac"] = kwargs["calibration"]
            return MagicMock()

        with (
            patch("qililab.platform.platform.QbloxCompiler") as qblox_cls,
            patch("qililab.platform.platform.QdacCompiler") as qdac_cls,
        ):
            qblox_cls.return_value.compile.side_effect = capture_qblox
            qdac_cls.return_value.compile.side_effect = capture_qdac
            platform_qblox_qdac.compile_qprogram(qprogram=qprogram, calibration=calibration, crosstalk=False)

        # Both compilers receive a calibration with neither crosstalk matrix set.
        assert captured["qblox"].crosstalk_matrix is None
        assert captured["qblox"].crosstalk_matrix_ac is None
        assert captured["qdac"].crosstalk_matrix is None
        assert captured["qdac"].crosstalk_matrix_ac is None

        # The caller's calibration is left untouched (a deepcopy is stripped instead).
        assert calibration.crosstalk_matrix is dc_matrix
        assert calibration.crosstalk_matrix_ac is ac_matrix

    def test_compile_qprogram_crosstalk_true_keeps_dc_and_ac_matrices(self, platform_qblox_qdac: Platform):
        """With crosstalk=True, both matrices flow through to the compilers, which route them by
        instrument type (DC -> Qdac, AC -> Qblox)."""
        qprogram = self._qblox_qdac_crosstalk_qprogram()

        dc_matrix = CrosstalkMatrix.from_buses(buses={"qdac_bus_1": {"qdac_bus_1": 0.1}})
        ac_matrix = CrosstalkMatrix.from_buses(buses={"drive": {"drive": 0.2}})
        calibration = Calibration()
        calibration.crosstalk_matrix = dc_matrix
        calibration.crosstalk_matrix_ac = ac_matrix

        captured: dict[str, Calibration] = {}

        def capture_qblox(*_args, **kwargs):
            captured["qblox"] = kwargs["calibration"]
            return MagicMock()

        def capture_qdac(*_args, **kwargs):
            captured["qdac"] = kwargs["calibration"]
            return MagicMock()

        with (
            patch("qililab.platform.platform.QbloxCompiler") as qblox_cls,
            patch("qililab.platform.platform.QdacCompiler") as qdac_cls,
        ):
            qblox_cls.return_value.compile.side_effect = capture_qblox
            qdac_cls.return_value.compile.side_effect = capture_qdac
            platform_qblox_qdac.compile_qprogram(qprogram=qprogram, calibration=calibration, crosstalk=True)

        # No deepcopy happens, so both matrices are preserved and reach the compilers.
        assert captured["qblox"].crosstalk_matrix is dc_matrix
        assert captured["qblox"].crosstalk_matrix_ac is ac_matrix
        assert captured["qdac"].crosstalk_matrix is dc_matrix
        assert captured["qdac"].crosstalk_matrix_ac is ac_matrix

    def test_execute_qprogram_single_baseband_channel(self, platform: Platform):
        """Test that the execute method compiles the qprogram, calls the buses to run and return the results."""
        drive_wf = Square(amplitude=1.0, duration=40)
        qprogram = QProgram()
        qprogram.play(bus="drive_line_q0_bus_baseband", waveform=drive_wf)

        with (
            patch("qililab.platform.platform.open", create=True) as patched_open,
            patch.object(Bus, "upload_qpysequence") as upload,
            patch.object(Bus, "run") as run,
            patch.object(Bus, "acquire_qprogram_results") as acquire_qprogram_results,
            patch.object(QbloxModule, "sync_sequencer") as sync_sequencer,
            patch.object(QbloxModule, "desync_sequencer") as desync_sequencer,
        ):
            acquire_qprogram_results.return_value = [123]
            platform.execute_qprogram(qprogram=qprogram)

            acquire_qprogram_results.return_value = [456]
            platform.execute_qprogram(qprogram=qprogram)

            _ = platform.execute_qprogram(qprogram=qprogram, debug=True)

        # assert upload executed each time (3 because there is 1 bus)
        assert upload.call_count == 3

        # assert run executed all three times (3 because there is 1 bus)
        assert run.call_count == 3
        # called as many times as run
        assert sync_sequencer.call_count == 3
        assert desync_sequencer.call_count == 3

        # assure only one debug was called
        assert patched_open.call_count == 1

    @staticmethod
    def _build_qdac_timeout_mocks():
        """Shared mocks for the QDAC timeout-error tests below: a QbloxCompilationOutput /
        QdacCompilationOutput pair wired so that `run()` raises TimeoutError. Callers still need
        to configure `mock_bus.check_recurrent_timeout` themselves, since that's what differs
        between the two tests.

        Returns:
            tuple: (mock_output, mock_qdac_output, mock_qdac, mock_bus)
        """
        mock_output = MagicMock(spec=QbloxCompilationOutput)
        mock_qdac_output = MagicMock(spec=QdacCompilationOutput)
        mock_output.sequences = {"bus1": MagicMock()}
        mock_output.acquisitions = {"bus1": MagicMock()}

        mock_qdac_output.trigger_position = "front"
        mock_qdac = MagicMock()
        mock_qdac_output.qdacs = [mock_qdac]

        mock_bus = MagicMock()
        mock_bus.has_adc.return_value = False
        mock_bus.instruments = [MagicMock(spec=QbloxModule)]
        mock_bus.channels = [0]
        mock_bus.run.side_effect = TimeoutError("Simulated timeout")

        mock_output.qprogram = MagicMock(spec=QProgram)
        mock_output.qprogram.qblox = MagicMock(spec=QililabQbloxNamespace)
        mock_output.scopes = {}
        mock_output.trigger_network_addresses = {}
        mock_output.requires_external_trigger = False

        return mock_output, mock_qdac_output, mock_qdac, mock_bus

    def test_execute_qprogram_with_qblox_and_qdac_timeout_error(self, platform_qblox_qdac: Platform):
        """Test that the execute_qprogram method raises the exception if the qprogram failes"""
        mock_output, mock_qdac_output, _, mock_bus = self._build_qdac_timeout_mocks()
        mock_bus.check_recurrent_timeout.return_value = 3

        platform_qblox_qdac.buses.get = MagicMock(return_value=mock_bus)
        platform_qblox_qdac._qpy_sequence_cache = {}
        platform_qblox_qdac.trigger_runs = 0

        with pytest.raises(TimeoutError):
            platform_qblox_qdac._execute_qblox_compilation_output(
                output=QProgramCompilationOutput(qblox=mock_output, qdac=mock_qdac_output), debug=False
            )

        # Assert it retried 3 times (initial + 3 retries = 4 attempts)
        assert mock_bus.run.call_count == 4

    def test_execute_qprogram_with_qblox_output_ext_trigger_true(self, platform_qblox_qdac: Platform):
        """Test that executing a QProgram that requires the external trigger calls set_ext_trigger only on the
        clusters owning one of its buses."""

        # Setup mock QbloxCompilationOutput and QdacCompilationOutput
        mock_output = MagicMock(spec=QbloxCompilationOutput)
        mock_qdac_output = MagicMock(spec=QdacCompilationOutput)
        mock_output.sequences = {"bus1": MagicMock()}
        mock_output.acquisitions = {"bus1": MagicMock()}

        mock_qdac_output.trigger_position = "front"
        mock_qdac = MagicMock()
        mock_qdac_output.qdac = mock_qdac
        mock_qdac_output.qdacs = [mock_qdac]

        mock_instrument = MagicMock(spec=QbloxModule)
        mock_instrument.alias = "module_qrm"   # same alias links bus -> controller

        mock_bus = MagicMock()
        mock_bus.has_adc.return_value = False
        mock_bus.instruments = [mock_instrument]
        mock_bus.channels = [0]
        mock_bus.alias = "bus1"

        platform_qblox_qdac.buses.get = MagicMock(return_value=mock_bus)
        platform_qblox_qdac._qpy_sequence_cache = {}
        platform_qblox_qdac.trigger_runs = 0

        mock_output.qprogram = MagicMock(spec=QProgram)
        mock_output.qprogram.qblox = MagicMock(spec=QililabQbloxNamespace)
        mock_output.scopes = {}
        mock_output.trigger_network_addresses = {}
        mock_output.requires_external_trigger = True

        mock_module = MagicMock()
        mock_module.alias = "module_qrm"
        mock_controller = MagicMock(spec=QbloxClusterController)
        mock_controller.modules = [mock_module]

        unused_module = MagicMock()
        unused_module.alias = "unused_module"
        unused_controller = MagicMock(spec=QbloxClusterController)
        unused_controller.modules = [unused_module]

        platform_qblox_qdac.instrument_controllers.elements = [mock_controller, unused_controller]

        platform_qblox_qdac._execute_qblox_compilation_output(
            output=QProgramCompilationOutput(qblox=mock_output, qdac=mock_qdac_output), debug=False
        )

        mock_controller.set_ext_trigger.assert_called_once()
        unused_controller.set_ext_trigger.assert_not_called()

    @pytest.mark.parametrize(
        "execute",
        [
            lambda platform, qprogram: platform.execute_qprogram(qprogram=qprogram),
            lambda platform, qprogram: platform.execute_qprograms_parallel(qprograms=[qprogram]),
        ],
        ids=["execute_qprogram", "execute_qprograms_parallel"],
    )
    def test_execute_qprogram_with_qblox_distortions(self, platform: Platform, execute):
        """Test that the bus distortions are applied only once, in both single and parallel execution."""
        drive_wf = Square(amplitude=1.0, duration=4)
        qprogram = QProgram()
        qprogram.play(bus="drive_line_q0_bus", waveform=drive_wf)

        test_waveforms_q0 = Waveforms()
        test_waveforms_q0.add(array=[0.5, 1.0, 0.5, 0.0], index=0)
        test_waveforms_q0.add(array=[0.0, 0.0, 0.0, 0.0], index=1)

        with (
            patch("qililab.platform.platform.open", create=True),
            patch.object(Bus, "upload_qpysequence") as upload,
            patch.object(Bus, "run"),
            patch.object(Bus, "acquire_qprogram_results"),
            patch.object(QbloxModule, "sync_sequencer"),
            patch.object(QbloxModule, "desync_sequencer"),
        ):
            _ = execute(platform, qprogram)
            assert test_waveforms_q0.to_dict() == upload.call_args_list[0].kwargs["qpysequence"]._waveforms.to_dict()

    def test_execute_qprograms_parallel_with_qblox_distortions_and_bus_mapping(self, platform: Platform):
        """Test that each parallel qprogram gets the distortions of the physical bus its logical bus is mapped to."""
        qprogram = QProgram()
        qprogram.play(bus="drive", waveform=Square(amplitude=1.0, duration=4))

        distorted_waveforms = Waveforms()
        distorted_waveforms.add(array=[0.5, 1.0, 0.5, 0.0], index=0)
        distorted_waveforms.add(array=[0.0, 0.0, 0.0, 0.0], index=1)

        undistorted_waveforms = Waveforms()
        undistorted_waveforms.add(array=[1.0, 1.0, 1.0, 1.0], index=0)

        with (
            patch("qililab.platform.platform.open", create=True),
            patch.object(Bus, "upload_qpysequence") as upload,
            patch.object(Bus, "run"),
            patch.object(Bus, "acquire_qprogram_results"),
            patch.object(QbloxModule, "sync_sequencer"),
            patch.object(QbloxModule, "desync_sequencer"),
        ):
            _ = platform.execute_qprograms_parallel(
                qprograms=[qprogram, qprogram],
                bus_mappings=[{"drive": "drive_line_q0_bus"}, {"drive": "flux_line_q0_bus"}],
            )
            assert distorted_waveforms.to_dict() == upload.call_args_list[0].kwargs["qpysequence"]._waveforms.to_dict()
            assert (
                undistorted_waveforms.to_dict() == upload.call_args_list[1].kwargs["qpysequence"]._waveforms.to_dict()
            )

    @pytest.mark.parametrize("parameter", [Parameter.AMPLITUDE, Parameter.DURATION, Parameter.PHASE])
    @pytest.mark.parametrize("gate", ["I(0)", "X(0)", "Y(0)"])
    @pytest.mark.parametrize("value", [1.0, 100, 0.0])
    def test_set_parameter_of_gates(self, parameter, gate, value, platform: Platform):
        """Test the ``get_parameter`` method with """
        platform.set_parameter(parameter=parameter, alias=gate, value=value)
        gate_settings = platform.digital_compilation_settings.gates[gate][0]
        assert gate_settings.get_parameter(parameter) == value

        platform.digital_compilation_settings = None
        with pytest.raises(ValueError):
            platform.set_parameter(parameter=parameter, alias=gate, value=value)

    @pytest.mark.parametrize("parameter", [Parameter.AMPLITUDE, Parameter.DURATION, Parameter.PHASE])
    @pytest.mark.parametrize("gate", ["I(0)", "X(0)", "Y(0)"])
    def test_get_parameter_of_gates(self, parameter, gate, platform: Platform):
        """Test the ``get_parameter`` method with """
        gate_settings = platform.digital_compilation_settings.gates[gate][0]
        assert platform.get_parameter(parameter=parameter, alias=gate) == gate_settings.get_parameter(parameter)

        platform.digital_compilation_settings = None
        with pytest.raises(ValueError):
            platform.get_parameter(parameter=parameter, alias=gate)

    @pytest.mark.parametrize("parameter", [Parameter.DRAG_COEFFICIENT, Parameter.NUM_SIGMAS])
    @pytest.mark.parametrize("gate", ["X(0)", "Y(0)"])
    def test_get_parameter_of_pulse_shapes(self, parameter, gate, platform: Platform):
        """Test the ``get_parameter`` method with """
        gate_settings = platform.digital_compilation_settings.gates[gate][0]
        assert platform.get_parameter(parameter=parameter, alias=gate) == gate_settings.get_parameter(parameter)

    def test_get_parameter_of_gates_raises_error(self, platform: Platform):
        """Test that the ``get_parameter`` method with gates raises an error when a gate is not found."""
        with pytest.raises(KeyError, match="Gate Rmw for qubits 3 not found in settings"):
            platform.get_parameter(parameter=Parameter.AMPLITUDE, alias="Rmw(3)")

    @pytest.mark.parametrize("parameter", [Parameter.FLUX])
    def test_get_flux_parameter(self, parameter, platform: Platform):
        """Test the ``get_parameter`` method with platform flux parameters. The default as 0 is created"""
        value = platform.get_parameter(parameter=parameter, alias="flux_line_phix_q0")
        assert value == 0

    def test_get_parameter_with_delay(self, platform: Platform):
        """Test the ``get_parameter`` method with the delay of a bus."""
        value = platform.get_parameter(parameter=Parameter.DELAY, alias="drive_line_q0_bus")
        assert value == 0

    def test_set_parameter_with_delay(self, platform: Platform):
        """Test that the ``set_parameter`` method sets the delay of the bus given by the alias."""
        platform.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.DELAY, value=20)

        assert platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.DELAY) == 20
        assert platform.get_parameter(alias="drive_line_q1_bus", parameter=Parameter.DELAY) == 0

    @pytest.mark.parametrize(
        "parameter",
        [Parameter.IF, Parameter.GAIN, Parameter.LO_FREQUENCY, Parameter.OFFSET_OUT0, Parameter.OFFSET_OUT2],
    )
    def test_get_parameter_of_bus(self, parameter, platform: Platform):
        """Test the ``get_parameter`` method with the parameters of a bus."""
        CHANNEL_ID = 0
        bus = platform._get_bus_by_alias(alias="drive_line_q0_bus")
        assert bus is not None
        assert bus.get_parameter(parameter=parameter, channel_id=CHANNEL_ID) == platform.get_parameter(
            parameter=parameter, alias="drive_line_q0_bus", channel_id=CHANNEL_ID
        )

    def test_get_element_flux(self, platform: Platform):
        """Get the bus from a flux using get_element"""
        for flux in ["phiz_q0", "phix_c0_1"]:
            bus = platform.get_element(flux)
            assert bus.alias == next(
                flux_bus.bus
                for flux_bus in platform.analog_compilation_settings.flux_control_topology
                if flux_bus.flux == flux
            )

    def test_get_element_gate(self, platform: Platform):
        gate_events = platform.get_element("Rmw(0)_amplitude")
        assert all(isinstance(gate_event, GateEvent) for gate_event in gate_events)

    def test_parallelisation_same_bus_raises_error_qblox(self, platform: Platform):
        """Test that if parallelisation is attempted on qprograms using at least one bus in common, an error will be raised"""
        error_string = "QPrograms cannot be executed in parallel."
        qp1 = QProgram()
        qp2 = QProgram()
        qp3 = QProgram()
        qp1.play(bus="drive_line_q0_bus", waveform=Square(amplitude=1, duration=5))
        qp2.play(bus="drive_line_q1_bus", waveform=Square(amplitude=1, duration=25))
        qp2.play(bus="drive_line_q0_bus", waveform=Square(amplitude=0.5, duration=35))
        qp3.play(bus="feedline_input_output_bus_1", waveform=Square(amplitude=0.5, duration=15))

        with (
            patch("qililab.platform.platform.open", create=True) as patched_open,
            patch.object(Bus, "upload_qpysequence") as upload,
            patch.object(Bus, "run") as run,
            patch.object(Bus, "acquire_qprogram_results") as acquire_qprogram_results,
            patch.object(QbloxModule, "sync_sequencer") as sync_sequencer,
            patch.object(QbloxModule, "desync_sequencer") as desync_sequencer,
        ):
            qp_list = [qp1, qp2, qp3]
            with pytest.raises(ValueError, match=error_string):
                platform.execute_qprograms_parallel(qp_list, debug=True)

    def test_parallelisation_scopes_of_one_qrm_in_two_programs_raises_error(self):
        """A QRM has one scope: two programs run together can't each scope a bus of the same QRM."""
        runcard = copy.deepcopy(Galadriel.runcard)
        runcard["buses"].append({"alias": "feedline_b", "instruments": ["QRM_0"], "channels": [1]})
        platform = build_platform(runcard=runcard)
        weights = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qprograms = []
        for bus in ("feedline_input_output_bus", "feedline_b"):
            qprogram = QProgram()
            qprogram.qblox.scope(bus=bus)
            qprogram.qblox.acquire(bus=bus, weights=weights)
            qprograms.append(qprogram)

        with (
            patch.object(QbloxQRM, "setup_scope") as setup_scope,
            pytest.raises(
                ValueError,
                match=re.escape(
                    "qp.qblox.scope() scopes buses 'feedline_input_output_bus' and 'feedline_b', both on QRM 'QRM_0': "
                    "a QRM has one scope, so scope one bus per QRM."
                ),
            ),
        ):
            platform.execute_qprograms_parallel(qprograms)
        setup_scope.assert_not_called()

    def test_normalize_bus_mappings(self, platform: Platform):
        """Test the normalization of bus mappings"""
        n = 3
        bus_mappings = None

        none_mapping = platform._normalize_bus_mappings(bus_mappings=bus_mappings, n=n)
        assert isinstance(none_mapping, list)
        assert len(none_mapping) == n
        assert none_mapping == [None] * n

        bus_mappings = {"readout": "readout_q0_bus"}
        one_mapping = platform._normalize_bus_mappings(bus_mappings=bus_mappings, n=n)
        assert isinstance(one_mapping, list)
        assert len(one_mapping) == n
        for mapping in one_mapping:
            assert mapping == bus_mappings

        bus_mappings = [{"readout": "readout_q0_bus"}, None, {"readout": "readout_q2_bus"}]
        mappings = platform._normalize_bus_mappings(bus_mappings=bus_mappings, n=n)
        assert isinstance(mappings, list)
        assert len(mappings) == n
        assert mappings == bus_mappings

        bus_mappings = [{"readout": "readout_q0_bus"}, {"readout": "readout_q2_bus"}]
        with pytest.raises(ValueError, match=re.escape(f"len(bus_mappings)={len(bus_mappings)} != len(qprograms)={n}")):
            platform._normalize_bus_mappings(bus_mappings=bus_mappings, n=n)

    def test_normalize_calibrations(
        self, platform: Platform, calibration: Calibration, calibration_with_preparation_block: Calibration
    ):
        """Test the normalization of calibrations"""
        n = 3
        calibrations = None

        none_calibration = platform._normalize_calibrations(calibrations=calibrations, n=n)
        assert isinstance(none_calibration, list)
        assert len(none_calibration) == n
        assert none_calibration == [None] * n

        one_calibration = platform._normalize_calibrations(calibrations=calibration, n=n)
        assert isinstance(one_calibration, list)
        assert len(one_calibration) == n
        for calibration_instance in one_calibration:
            assert calibration_instance == calibration

        calibrations = [calibration, None, calibration_with_preparation_block]
        calibrations_normalized = platform._normalize_calibrations(calibrations=calibrations, n=n)
        assert isinstance(calibrations_normalized, list)
        assert len(calibrations_normalized) == n
        assert calibrations_normalized == calibrations

        calibrations = [calibration, calibration_with_preparation_block]
        with pytest.raises(ValueError, match=re.escape(f"len(calibrations)={len(calibrations)} != len(qprograms)={n}")):
            platform._normalize_calibrations(calibrations=calibrations, n=n)

    def test_set_calibration_with_instance(self, platform: Platform, calibration: Calibration):
        """Test that set_calibration stores a Calibration instance on the platform."""
        assert platform.calibration is None

        platform.set_calibration(calibration)

        assert platform.calibration is calibration

    def test_set_calibration_from_file_path(self, platform: Platform, calibration: Calibration):
        """Test that set_calibration deserializes a Calibration from a file path string."""
        with patch("qililab.platform.platform.deserialize_from", return_value=calibration) as mock_deserialize:
            platform.set_calibration("path/to/calibration.yml")

        mock_deserialize.assert_called_once_with(file="path/to/calibration.yml", cls=Calibration)
        assert platform.calibration is calibration

    def test_execute_qprogram_falls_back_to_platform_calibration(
        self, platform: Platform, calibration: Calibration
    ):
        """Test that execute_qprogram uses the platform-level calibration when none is passed."""
        qprogram = QProgram()
        platform.set_calibration(calibration)

        with (
            patch.object(Platform, "compile_qprogram") as mock_compile,
            patch.object(Platform, "execute_compilation_output"),
        ):
            platform.execute_qprogram(qprogram=qprogram)

        assert mock_compile.call_args.kwargs["calibration"] is calibration

    def test_execute_qprogram_explicit_calibration_overrides_platform(
        self,
        platform: Platform,
        calibration: Calibration,
        calibration_with_preparation_block: Calibration,
    ):
        """Test that an explicitly passed calibration takes precedence over the platform-level one."""
        qprogram = QProgram()
        platform.set_calibration(calibration)

        with (
            patch.object(Platform, "compile_qprogram") as mock_compile,
            patch.object(Platform, "execute_compilation_output"),
        ):
            platform.execute_qprogram(qprogram=qprogram, calibration=calibration_with_preparation_block)

        assert mock_compile.call_args.kwargs["calibration"] is calibration_with_preparation_block

    def test_execute_qprogram_without_calibration_stays_none(self, platform: Platform):
        """Test that execute_qprogram passes None when no calibration is set on the platform."""
        qprogram = QProgram()
        assert platform.calibration is None

        with (
            patch.object(Platform, "compile_qprogram") as mock_compile,
            patch.object(Platform, "execute_compilation_output"),
        ):
            platform.execute_qprogram(qprogram=qprogram)

        assert mock_compile.call_args.kwargs["calibration"] is None

    def test_execute_qprogram_errors_buses_with_same_rf_switch(self, platform_rf_switch: Platform):
        qprogram_1 = QProgram()
        qprogram_1.wait(bus="bus_base", duration=100)
        qprogram_1.wait(bus="bus_uses_same_channel", duration=100)
        qprogram_2 = QProgram()
        qprogram_2.wait(bus="bus_base", duration=100)
        qprogram_2.wait(bus="bus_uses_different_channel", duration=100)

        with (
            patch.object(Platform, "compile_qprogram"),
            patch.object(Platform, "execute_compilation_output"),
        ):
            # If it uses the same channel it should not fail since the current can reach the fridge
            platform_rf_switch.execute_qprogram(qprogram_1)

            # If it uses different channels it should error since two channels can't be active at the same time
            with pytest.raises(ValueError):
                platform_rf_switch.execute_qprogram(qprogram_2)
                

    @staticmethod
    def _two_disjoint_qprograms() -> list[QProgram]:
        """Build two QPrograms that act on non-overlapping buses (valid for parallel execution)."""
        wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        qp1 = QProgram()
        qp1.play(bus="drive_line_q0_bus", waveform=wf)
        qp2 = QProgram()
        qp2.play(bus="flux_line_q0_bus", waveform=wf)
        return [qp1, qp2]

    def test_execute_qprograms_parallel_falls_back_to_platform_calibration(
        self, platform: Platform, calibration: Calibration
    ):
        """Test that execute_qprograms_parallel uses the platform-level calibration when none is passed."""
        qprograms = self._two_disjoint_qprograms()
        platform.set_calibration(calibration)

        with (
            patch.object(Platform, "compile_qprogram") as mock_compile,
            patch.object(Platform, "execute_compilation_outputs_parallel"),
        ):
            platform.execute_qprograms_parallel(qprograms=qprograms)

        assert len(mock_compile.call_args_list) == len(qprograms)
        for call in mock_compile.call_args_list:
            assert call.kwargs["calibration"] is calibration

    def test_execute_qprograms_parallel_explicit_calibration_overrides_platform(
        self,
        platform: Platform,
        calibration: Calibration,
        calibration_with_preparation_block: Calibration,
    ):
        """Test that a single explicit calibration overrides the platform-level one for all qprograms."""
        qprograms = self._two_disjoint_qprograms()
        platform.set_calibration(calibration)

        with (
            patch.object(Platform, "compile_qprogram") as mock_compile,
            patch.object(Platform, "execute_compilation_outputs_parallel"),
        ):
            platform.execute_qprograms_parallel(
                qprograms=qprograms, calibrations=calibration_with_preparation_block
            )

        for call in mock_compile.call_args_list:
            assert call.kwargs["calibration"] is calibration_with_preparation_block

    def test_execute_qprograms_parallel_list_calibrations_override_platform(
        self,
        platform: Platform,
        calibration: Calibration,
        calibration_with_preparation_block: Calibration,
    ):
        """Test that a per-qprogram calibration list overrides the platform-level one, element by element."""
        qprograms = self._two_disjoint_qprograms()
        platform.set_calibration(calibration)
        calibrations = [calibration_with_preparation_block, None]

        with (
            patch.object(Platform, "compile_qprogram") as mock_compile,
            patch.object(Platform, "execute_compilation_outputs_parallel"),
        ):
            platform.execute_qprograms_parallel(qprograms=qprograms, calibrations=calibrations)

        passed = [call.kwargs["calibration"] for call in mock_compile.call_args_list]
        assert passed == [calibration_with_preparation_block, None]

    def test_execute_qprograms_parallel_without_calibration_stays_none(self, platform: Platform):
        """Test that execute_qprograms_parallel passes None when no calibration is set on the platform."""
        qprograms = self._two_disjoint_qprograms()
        assert platform.calibration is None

        with (
            patch.object(Platform, "compile_qprogram") as mock_compile,
            patch.object(Platform, "execute_compilation_outputs_parallel"),
        ):
            platform.execute_qprograms_parallel(qprograms=qprograms)

        for call in mock_compile.call_args_list:
            assert call.kwargs["calibration"] is None

    def test_execute_qprograms_parallel_errors_buses_with_same_rf_switch(self, platform_rf_switch: Platform):
            qprogram_1 = QProgram()
            qprogram_1.wait(bus="bus_base", duration=100)
            qprogram_2 = QProgram()
            qprogram_2.wait(bus="bus_uses_same_channel", duration=100)
            qprogram_3 = QProgram()
            qprogram_3.wait(bus="bus_uses_different_channel", duration=100)
    
            with (
                patch.object(Platform, "compile_qprogram"),
                patch.object(Platform, "execute_compilation_outputs_parallel"),
            ):
                # If it uses the same channel it should not fail since the current can reach the fridge
                platform_rf_switch.execute_qprograms_parallel(qprograms=[qprogram_1, qprogram_2])
    
                # If it uses different channels it should error since two channels can't be active at the same time
                with pytest.raises(ValueError):
                    platform_rf_switch.execute_qprograms_parallel(qprograms=[qprogram_1, qprogram_3])

    def test_mapped_buses(self, platform: Platform):
        """Test the mappings of buses"""
        qp_buses = set({"readout", "drive"})
        mapping = None

        mapped_buses = platform._mapped_buses(qp_buses=qp_buses, mapping=mapping)
        assert mapped_buses == qp_buses

        mapping = {"readout": "readout_q0_bus", "drive": "drive_q0_bus"}
        mapped_buses = platform._mapped_buses(qp_buses=qp_buses, mapping=mapping)
        assert len(mapped_buses) == len(mapping)
        assert "readout_q0_bus" in mapped_buses
        assert "drive_q0_bus" in mapped_buses

    def test_parallelisation_execute_qblox(self, platform: Platform):
        """Test that the execute parallelisation returns the same result per qprogram as the regular excute method"""

        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        readout_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        weights_wf = IQPair(I=Square(amplitude=1.0, duration=2000), Q=Square(amplitude=0.0, duration=2000))
        drive_wf2 = IQPair(I=Square(amplitude=1.0, duration=80), Q=Square(amplitude=0.0, duration=80))
        readout_wf2 = IQPair(I=Square(amplitude=1.0, duration=150), Q=Square(amplitude=0.0, duration=150))
        weights_wf2 = IQPair(I=Square(amplitude=1.0, duration=2200), Q=Square(amplitude=0.0, duration=2200))

        qprogram1 = QProgram()
        qprogram1.play(bus="drive_line_q0_bus", waveform=drive_wf)
        qprogram1.play(bus="drive_line_q1_bus", waveform=drive_wf)
        qprogram1.sync()
        qprogram1.play(bus="feedline_input_output_bus", waveform=readout_wf)
        qprogram1.play(bus="feedline_input_output_bus_1", waveform=readout_wf)
        qprogram1.qblox.acquire(bus="feedline_input_output_bus", weights=weights_wf)

        qprogram2 = QProgram()
        qprogram2.play(bus="flux_line_q0_bus", waveform=drive_wf2)
        qprogram2.sync()
        qprogram2.play(bus="feedline_input_output_bus_2", waveform=readout_wf2)
        qprogram2.qblox.acquire(bus="feedline_input_output_bus_2", weights=weights_wf2)

        with (
            patch("qililab.platform.platform.open", create=True) as patched_open,
            patch.object(Bus, "upload_qpysequence") as upload,
            patch.object(Bus, "run") as run,
            patch.object(Bus, "acquire_qprogram_results") as acquire_qprogram_results,
            patch.object(QbloxModule, "sync_sequencer") as sync_sequencer,
            patch.object(QbloxModule, "desync_sequencer") as desync_sequencer,
        ):
            acquire_qprogram_results.return_value = [_raw_acquisition(path0=[1.0], path1=[2.0])]
            qp_list = [qprogram1, qprogram2]
            result_parallel = platform.execute_qprograms_parallel(qp_list, debug=True)
            non_parallel_results1 = platform.execute_qprogram(qprogram=qprogram1, debug=True)
            non_parallel_results2 = platform.execute_qprogram(qprogram=qprogram2, debug=True)
            no_qprograms = platform.execute_qprograms_parallel(qprograms=None)

            # check that each element of the result list of the parallel execution is the same as the regular execution for each respective qprograms
            assert [(record.bus, record.name) for record in result_parallel[0].measurements] == [
                ("feedline_input_output_bus", "m0")
            ]
            assert [(record.bus, record.name) for record in result_parallel[1].measurements] == [
                ("feedline_input_output_bus_2", "m0")
            ]
            for parallel, single in ((result_parallel[0], non_parallel_results1), (result_parallel[1], non_parallel_results2)):
                assert [(r.bus, r.name) for r in parallel.measurements] == [(r.bus, r.name) for r in single.measurements]
                xr.testing.assert_identical(parallel.get("m0"), single.get("m0"))
            assert result_parallel[0].get("m0").values.tolist() == [1.0, 2.0]
            assert no_qprograms == []

    def test_parallelisation_execute_qblox_programs_threshold_with_weight_duration(self, platform: Platform):
        """In parallel execution, each qprogram's bus must get its hardware threshold programmed using
        its own weight duration."""
        weights_wf1 = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        weights_wf2 = IQPair(I=Square(amplitude=1.0, duration=200), Q=Square(amplitude=0.0, duration=200))

        qprogram1 = QProgram()
        qprogram1.qblox.acquire(bus="feedline_input_output_bus", weights=weights_wf1)

        qprogram2 = QProgram()
        qprogram2.qblox.acquire(bus="feedline_input_output_bus_2", weights=weights_wf2)

        with (
            patch("qililab.platform.platform.open", create=True),
            patch.object(Bus, "upload_qpysequence"),
            patch.object(Bus, "run"),
            patch.object(Bus, "acquire_qprogram_results", return_value=[_raw_acquisition(path0=[1.0], path1=[2.0])]),
            patch.object(QbloxModule, "sync_sequencer"),
            patch.object(QbloxModule, "desync_sequencer"),
            patch.object(QbloxQRM, "is_device_active", return_value=True),
            patch.object(QbloxQRM, "_set_device_threshold") as mock_set_threshold,
        ):
            platform.execute_qprograms_parallel([qprogram1, qprogram2])

        assert mock_set_threshold.call_count == 2
        mock_set_threshold.assert_any_call(value=ANY, sequencer_id=ANY, integration_length=120)
        mock_set_threshold.assert_any_call(value=ANY, sequencer_id=ANY, integration_length=200)

    def test_parallelisation_execute_qblox_warns_when_bus_has_multiple_different_weight_durations(
        self, platform: Platform, caplog
    ):
        """A warning must be logged when, in parallel execution, an ADC bus has acquisitions with
        different weight durations."""
        w1 = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        w2 = IQPair(I=Square(amplitude=1.0, duration=200), Q=Square(amplitude=0.0, duration=200))

        qprogram1 = QProgram()
        qprogram1.qblox.acquire(bus="feedline_input_output_bus", weights=w1)
        qprogram1.qblox.acquire(bus="feedline_input_output_bus", weights=w2)

        qprogram2 = QProgram()
        qprogram2.qblox.acquire(bus="feedline_input_output_bus_2", weights=w1)

        with (
            patch("qililab.platform.platform.open", create=True),
            patch.object(Bus, "upload_qpysequence"),
            patch.object(Bus, "run"),
            patch.object(Bus, "acquire_qprogram_results", return_value=[]),
            patch.object(QbloxModule, "sync_sequencer"),
            patch.object(QbloxModule, "desync_sequencer"),
            patch.object(QbloxQRM, "is_device_active", return_value=True),
            patch.object(QbloxQRM, "_set_device_threshold"),
        ):
            with caplog.at_level(logging.WARNING):
                platform.execute_qprograms_parallel([qprogram1, qprogram2])

        assert any(
            msg == "Bus 'feedline_input_output_bus' has multiple different weight durations: [120, 200]. Using the first value (120 ns) as integration length for threshold."
            for msg in caplog.messages
        )

    def test_calibrate_mixers(self, platform: Platform):
        """Test calibrating the Qblox mixers."""
        channel_id = 0
        cal_type = "lo"
        alias_drive_bus = "drive_line_q1_bus"
        alias_readout_bus = "feedline_input_output_bus_1"
        drive_bus = platform.get_element(alias=alias_drive_bus)
        readout_bus = platform.get_element(alias=alias_readout_bus)
        qcm_rf = drive_bus.instruments[0]
        qrm_rf = readout_bus.instruments[0]

        qcm_rf.calibrate_mixers = MagicMock()
        qrm_rf.calibrate_mixers = MagicMock()

        platform.calibrate_mixers(alias=alias_drive_bus, cal_type=cal_type, channel_id=channel_id)
        qcm_rf.calibrate_mixers.assert_called_with(cal_type, channel_id)

        platform.calibrate_mixers(alias=alias_readout_bus, cal_type=cal_type, channel_id=channel_id)
        qrm_rf.calibrate_mixers.assert_called_with(cal_type, channel_id)

        cal_type = "lo_and_sidebands"

        platform.calibrate_mixers(alias=alias_drive_bus, cal_type=cal_type, channel_id=channel_id)
        qcm_rf.calibrate_mixers.assert_called_with(cal_type, channel_id)

        platform.calibrate_mixers(alias=alias_readout_bus, cal_type=cal_type, channel_id=channel_id)
        qrm_rf.calibrate_mixers.assert_called_with(cal_type, channel_id)

        cal_type = "lo"
        non_rf_drive_bus = "drive_line_q0_bus"
        non_rf_readout_bus = "feedline_input_output_bus"

        with pytest.raises(AttributeError, match="Mixers calibration not implemented for this instrument."):
            platform.calibrate_mixers(alias=non_rf_drive_bus, cal_type=cal_type, channel_id=channel_id)

        with pytest.raises(AttributeError, match="Mixers calibration not implemented for this instrument."):
            platform.calibrate_mixers(alias=non_rf_readout_bus, cal_type=cal_type, channel_id=channel_id)

        cal_type = "lo_and_sidebands"

        with pytest.raises(AttributeError, match="Mixers calibration not implemented for this instrument."):
            platform.calibrate_mixers(alias=non_rf_drive_bus, cal_type=cal_type, channel_id=channel_id)

        with pytest.raises(AttributeError, match="Mixers calibration not implemented for this instrument."):
            platform.calibrate_mixers(alias=non_rf_readout_bus, cal_type=cal_type, channel_id=channel_id)

    @patch("qililab.platform.platform.get_db_manager")
    @patch("qililab.result.database.database_manager._load_config")
    def test_load_db_manager(self, mock_load_config, mock_get_db_manager, platform: Platform):
        """Test load_db_manager createing a database from a given path"""
        path = "~/database_test.ini"

        mock_load_config.return_value = {
            "host": "localhost",
            "user": "user",
            "passwd": "pass",
            "port": "5432",
            "database": "testdb",
            "base_path_local": "base_path_local",
            "base_path_shared": "base_path_shared",
            "data_write_folder": "data_write_folder",
        }
        mock_get_db_manager.return_value = get_db_manager(path)

        _ = platform.load_db_manager(path)

        mock_get_db_manager.assert_called_once_with(path=path)

    @patch("qililab.platform.platform.get_db_manager")
    def test_load_db_manager_forwards_all_arguments(self, mock_get_db_manager, platform: Platform):
        """Test load_db_manager passes path, database_name and database_schema to get_db_manager"""
        db_manager = platform.load_db_manager("~/database_test.ini", database_name="qaas_db", database_schema="qaas")

        mock_get_db_manager.assert_called_once_with(
            path="~/database_test.ini", database_name="qaas_db", database_schema="qaas"
        )
        assert db_manager is platform.db_manager is mock_get_db_manager.return_value

    @patch("qililab.platform.platform.get_db_manager")
    @patch("qililab.result.database.database_manager._load_config")
    def test_load_db_manager_no_path(self, mock_load_config, mock_get_db_manager, platform: Platform):
        """Test load_db_manager createing a database without a given path"""
        mock_load_config.return_value = {
            "host": "localhost",
            "user": "user",
            "passwd": "pass",
            "port": "5432",
            "database": "testdb",
            "base_path_local": "base_path_local",
            "base_path_shared": "base_path_shared",
            "data_write_folder": "data_write_folder",
        }
        mock_get_db_manager.return_value = get_db_manager()

        _ = platform.load_db_manager()

        mock_get_db_manager.assert_called_once_with()

    def test_db_real_time_saving(self, platform: Platform):
        """Test db_real_time_saving function to save database from platform"""

        shape = (2, 2)
        loops = {"test_amp_loop": np.arange(0, 2)}
        experiment_name = "test_db_real_time_saving"
        mock_database = MagicMock()
        mock_database.database_schema = "measurements"
        platform.db_manager = mock_database
        description = "description"

        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        qprogram = QProgram()
        qprogram.play(bus="drive_line_q0_bus", waveform=drive_wf)

        db_real_time_saving = platform.db_real_time_saving(shape, loops, experiment_name, qprogram, description)

        assert db_real_time_saving.loops == loops
        assert db_real_time_saving.optional_identifier == description
        assert db_real_time_saving.platform == platform
        assert db_real_time_saving.qprogram == qprogram
        assert db_real_time_saving.db_manager == mock_database
        assert db_real_time_saving.experiment_name == experiment_name

    @pytest.mark.parametrize(
        "method_name, call_args",
        [
            ("db_real_time_saving", ((2, 2), {"test_amp_loop": np.arange(0, 2)}, "test_db_real_time_saving")),
            (
                "db_save_results",
                ("experiment_name", np.array([[1.0, 1.0], [1.0, 1.0]]), {"test_amp_loop": np.arange(0, 1)}),
            ),
        ],
    )
    def test_db_methods_without_db_manager_raise_error(
        self, platform: Platform, method_name: str, call_args: tuple
    ):
        """Test that db_real_time_saving and db_save_results both raise ReferenceError when no db_manager is loaded."""
        platform.db_manager = None
        method = getattr(platform, method_name)

        with pytest.raises(ReferenceError, match="Missing db_manager, try using platform.load_db_manager()."):
            method(*call_args)

    @patch("h5py.File")
    def test_db_save_results(self, mock_h5file, platform: Platform):
        """Test db_save_results functionto save from database from Platform"""

        experiment_name = "experiment_name"
        loops = {"test_amp_loop": np.arange(0, 1)}
        results = np.array([[1.0, 1.0], [1.0, 1.0]])

        mock_database = MagicMock()
        mock_database.database_schema = "measurements"
        platform.db_manager = mock_database
        description = "description"

        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        qprogram = QProgram()
        qprogram.play(bus="drive_line_q0_bus", waveform=drive_wf)

        platform.db_save_results(experiment_name, results, loops, qprogram, description)

        assert mock_h5file.called

    @patch("h5py.File")
    def test_db_save_results_loop_dict(self, mock_h5file, platform: Platform):
        """Test db_save_results functionto save from database from Platform"""

        experiment_name = "experiment_name"
        loops = {
            "test_amp_loop": {"bus": "readout", "units": "V", "parameter": Parameter.VOLTAGE, "array": np.arange(0, 1)}
        }
        results = np.array([[1.0, 1.0], [1.0, 1.0]])

        mock_database = MagicMock()
        mock_database.database_schema = "measurements"
        platform.db_manager = mock_database
        description = "description"

        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        qprogram = QProgram()
        qprogram.play(bus="drive_line_q0_bus", waveform=drive_wf)

        platform.db_save_results(experiment_name, results, loops, qprogram, description)

        assert mock_h5file.called

    @patch("h5py.File")
    def test_db_save_results_raise_error_incorrect_loops(self, mock_h5file, platform: Platform):
        """Test db_save_results functionto save from database from Platform"""

        experiment_name = "experiment_name"
        loops = {"test_amp_loop": np.arange(0, 1), "test_freq_loop": np.arange(0, 1e6, 1e6)}
        results = np.array([[1.0, 1.0], [1.0, 1.0]])

        mock_database = MagicMock()
        mock_database.database_schema = "measurements"
        platform.db_manager = mock_database
        description = "description"

        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        qprogram = QProgram()
        qprogram.play(bus="drive_line_q0_bus", waveform=drive_wf)

        error_string = "Number of loops must be the same as the number of dimensions of the results except for IQ"
        with pytest.raises(ValueError, match=error_string):
            platform.db_save_results(experiment_name, results, loops, qprogram, description)

    @patch("h5py.File")
    def test_db_save_results_raise_error_incorrect_loops_size(self, mock_h5file, platform: Platform):
        """Test db_save_results functionto save from database from Platform"""

        experiment_name = "experiment_name"
        loops = {"test_amp_loop": np.arange(0, 4)}
        results = np.array([[1.0, 1.0], [1.0, 1.0]])

        mock_database = MagicMock()
        mock_database.database_schema = "measurements"
        platform.db_manager = mock_database
        description = "description"

        drive_wf = IQPair(I=Square(amplitude=1.0, duration=40), Q=Square(amplitude=0.0, duration=40))
        qprogram = QProgram()
        qprogram.play(bus="drive_line_q0_bus", waveform=drive_wf)

        error_string = "Loops dimensions must be the same than the array introduced, test_amp_loop as 4 != 2"
        with pytest.raises(ValueError, match=error_string):
            platform.db_save_results(experiment_name, results, loops, qprogram, description)

    def test_trigger_network_setup_and_reset(self, platform):
        # Build a fake compilation output with one bus “b” → trigger 5
        output = QProgramCompilationOutput()
        output.qblox = QbloxCompilationOutput(
            qprogram=QProgram(), sequences={"b": None}, acquisitions={"b": []}, trigger_network_addresses={"b": 5}
        )

        # Stub the bus and controller
        fake_bus = MagicMock()
        fake_bus._setup_trigger_network = MagicMock()
        platform.buses.get = MagicMock(return_value=fake_bus)

        controller = MagicMock(spec=QbloxClusterController)
        controller.device = MagicMock()
        platform.instrument_controllers.elements = [controller]

        # Call the method under testus
        platform._execute_qblox_compilation_output(output)

        # Verify the two lines ran
        fake_bus._setup_trigger_network.assert_called_once_with(trigger_address=5)
        controller.device.reset_trigger_monitor_count.assert_called_once_with(address=5)

    @staticmethod
    def _execute_with_raw_acquisitions(platform: Platform, qprogram: QProgram, raw_acquisitions: list[dict]):
        """Execute ``qprogram`` on mocked buses whose QRM returns ``raw_acquisitions``.

        Returns:
            tuple: The result, and the mocks of ``Bus.acquire_qprogram_results`` and ``QbloxQRM.setup_scope``.
        """
        with (
            patch("qililab.platform.platform.open", create=True),
            patch.object(Bus, "upload_qpysequence"),
            patch.object(Bus, "run"),
            patch.object(Bus, "acquire_qprogram_results", return_value=raw_acquisitions) as acquire,
            patch.object(QbloxModule, "sync_sequencer"),
            patch.object(QbloxModule, "desync_sequencer"),
            patch.object(QbloxQRM, "setup_scope") as setup_scope,
        ):
            result = platform.execute_qprogram(qprogram=qprogram)
        return result, acquire, setup_scope

    def test_qblox_intertwined_results(self, raw_measurement_data_intertwined: dict, platform: Platform):
        """Two measurements writing into the same acquisition take its bins in turn: each gets its own
        record, with the sweep around it as a dimension."""
        weights = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qprogram = QProgram()
        amplitude = qprogram.variable("amplitude", label="Amplitude", units="V")
        with qprogram.average(10):
            with qprogram.sweep(amplitude).from_linspace(0.0, 1.0, 2):
                qprogram.set_gain(bus="feedline_input_output_bus", gain=amplitude)
                m0 = qprogram.qblox.acquire(
                    bus="feedline_input_output_bus", weights=weights, fields=[MeasurementField.IQ, MeasurementField.STATE]
                )
                m1 = qprogram.qblox.acquire(
                    bus="feedline_input_output_bus", weights=weights, fields=[MeasurementField.IQ, MeasurementField.STATE]
                )

        result, acquire, setup_scope = self._execute_with_raw_acquisitions(
            platform, qprogram, [raw_measurement_data_intertwined]
        )

        acquisitions = acquire.call_args.kwargs["acquisitions"]
        assert [(acquisition.intertwined, acquisition.shape) for acquisition in acquisitions.values()] == [(2, (2,))]
        assert [(record.bus, record.name) for record in result.measurements] == [
            ("feedline_input_output_bus", "m0"),
            ("feedline_input_output_bus", "m1"),
        ]
        expected = {m0: ([[1, 5], [3, 7]], [0.1, 0.3]), m1: ([[2, 6], [4, 8]], [0.2, 0.4])}
        for handle, (iq, state) in expected.items():
            assert result.get(handle).dims == ("amplitude", "IQ")
            assert result.get(handle).values.tolist() == iq
            assert result.get(handle).coords["amplitude"].values.tolist() == [0.0, 1.0]
            assert result.get(handle).coords["amplitude"].attrs == {"long_name": "Amplitude", "units": "V"}
            assert result.get(handle).coords["IQ"].values.tolist() == ["I", "Q"]
            assert result.get(handle, field="state").dims == ("amplitude",)
            assert result.get(handle, field="state").values.tolist() == state
        setup_scope.assert_not_called()

    def test_qblox_results_of_nested_sweeps(self, platform: Platform):
        """A measurement inside two sweeps gets both as dimensions, the outer one first, for the IQ and the state."""
        weights = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qprogram = QProgram()
        outer = qprogram.variable("outer")
        inner = qprogram.variable("inner")
        with qprogram.average(10):
            with qprogram.sweep(outer).from_linspace(0.0, 1.0, 2):
                with qprogram.sweep(inner).from_linspace(0.0, 1.0, 3):
                    qprogram.set_gain(bus="feedline_input_output_bus", gain=inner)
                    m0 = qprogram.qblox.acquire(
                        bus="feedline_input_output_bus",
                        weights=weights,
                        fields=[MeasurementField.IQ, MeasurementField.STATE],
                    )
        raw = _raw_acquisition(
            path0=[1, 2, 3, 4, 5, 6], path1=[7, 8, 9, 10, 11, 12], threshold=[0.1, 0.2, 0.3, 0.4, 0.5, 0.6]
        )

        result, _, _ = self._execute_with_raw_acquisitions(platform, qprogram, [raw])

        iq = result.get(m0)
        assert iq.dims == ("outer", "inner", "IQ")
        assert iq.values.tolist() == [[[1, 7], [2, 8], [3, 9]], [[4, 10], [5, 11], [6, 12]]]
        assert iq.coords["outer"].values.tolist() == [0.0, 1.0]
        assert iq.coords["inner"].values.tolist() == [0.0, 0.5, 1.0]
        state = result.get(m0, field="state")
        assert state.dims == ("outer", "inner")
        assert state.values.tolist() == [[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]]

    @pytest.mark.parametrize("parallel", [False, True])
    def test_qblox_results_of_a_wait_sweep_are_labelled_with_the_whole_ns_it_runs(
        self, platform: Platform, parallel: bool
    ):
        """A wait runs whole ns, so a loop over a wait, alone or in a parallel, is labelled with the points its Q1ASM
        runs: from 4 to 14 in 4 points, the register steps by 3, the whole part of the step."""
        bus = "feedline_input_output_bus"
        weights = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qprogram = QProgram()
        t = qprogram.variable("t", units="ns")
        gain = qprogram.variable("gain")
        loop = qprogram.sweep(t).from_linspace(4, 14, 4)
        with qprogram.average(10):
            with loop | qprogram.sweep(gain).from_linspace(0.0, 0.3, 4) if parallel else loop:
                qprogram.wait(bus=bus, duration=t)
                qprogram.set_gain(bus=bus, gain=gain if parallel else 0.5)
                m0 = qprogram.qblox.acquire(bus=bus, weights=weights)
        raw = _raw_acquisition(path0=[1, 2, 3, 4], path1=[5, 6, 7, 8])

        result, _, _ = self._execute_with_raw_acquisitions(platform, qprogram, [raw])

        iq = result.get(m0)
        assert iq.dims == (("t|gain", "IQ") if parallel else ("t", "IQ"))
        assert iq.coords["t"].values.tolist() == [4, 7, 10, 13]
        if parallel:
            assert iq.coords["gain"].values.tolist() == pytest.approx([0.0, 0.1, 0.2, 0.3])

    def test_qblox_results_without_state_field_have_no_state(self, platform: Platform):
        """A measurement only returns the fields it asked for: the IQ ones by default."""
        weights = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qprogram = QProgram()
        m0 = qprogram.qblox.acquire(bus="feedline_input_output_bus", weights=weights)
        m1 = qprogram.qblox.acquire(bus="feedline_input_output_bus", weights=weights, fields=[MeasurementField.STATE])

        result, _, _ = self._execute_with_raw_acquisitions(
            platform, qprogram, [_raw_acquisition(path0=[1.0, 2.0], path1=[3.0, 4.0], threshold=[0.0, 1.0])]
        )

        assert list(result.measurements[0].fields) == ["iq"]
        assert result.get(m0).values.tolist() == [1.0, 3.0]
        with pytest.raises(KeyError, match="has no field 'state'"):
            result.get(m0, field="state")
        assert list(result.measurements[1].fields) == ["state"]
        assert result.get(m1, field="state").values.tolist() == 1.0
        assert result.measurements[1].data.dims == ()

    def test_qblox_parallel_sweep_results(self, platform: Platform):
        """A parallel sweep gives one dimension, named after its variables, carrying the coordinates of each."""
        weights = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qprogram = QProgram()
        gain = qprogram.variable("gain")
        frequency = qprogram.variable("frequency")
        with qprogram.sweep(gain).from_linspace(0.0, 0.5, 3) | qprogram.sweep(frequency).from_linspace(10e6, 30e6, 3):
            qprogram.set_gain(bus="feedline_input_output_bus", gain=gain)
            qprogram.set_frequency(bus="feedline_input_output_bus", frequency=frequency)
            measurement = qprogram.qblox.acquire(bus="feedline_input_output_bus", weights=weights)

        result, _, _ = self._execute_with_raw_acquisitions(
            platform, qprogram, [_raw_acquisition(path0=[1.0, 2.0, 3.0], path1=[4.0, 5.0, 6.0])]
        )

        data = result.get(measurement)
        assert data.dims == ("gain|frequency", "IQ")
        assert data.values.tolist() == [[1.0, 4.0], [2.0, 5.0], [3.0, 6.0]]
        assert data.coords["gain"].values.tolist() == [0.0, 0.25, 0.5]
        assert data.coords["frequency"].values.tolist() == [10e6, 20e6, 30e6]

    @staticmethod
    def _flux_sweep_qprogram() -> tuple[QProgram, MeasurementHandle]:
        """A flux sweep around a measurement, on a flux bus of the crosstalk matrix the tests below set."""
        weights = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qprogram = QProgram()
        flux = qprogram.variable("flux", units="V")
        with qprogram.average(10):
            with qprogram.sweep(flux).from_linspace(0.0, 0.2, 3):
                qprogram.set_offset(bus="flux_line_q0_bus", offset_path0=flux)
                qprogram.wait(bus="flux_line_q0_bus", duration=100)
                qprogram.sync()
                measurement = qprogram.qblox.acquire(bus="feedline_input_output_bus", weights=weights)
        return qprogram, measurement

    def test_qblox_results_of_a_flux_sweep_with_linear_crosstalk_keep_the_users_sweep(self, platform: Platform):
        """The compensation runs the flux sweep as sweeps of the compensated biases: the results keep the user's
        sweep, its name and its points, as without the compensation."""
        qprogram, measurement = self._flux_sweep_qprogram()
        platform.set_crosstalk(
            CrosstalkMatrix.from_array(["flux_line_q0_bus", "flux_line_q1_bus"], np.linalg.inv([[1, 0.5], [0.5, 1]]))
        )
        raw = _raw_acquisition(path0=[1.0, 2.0, 3.0], path1=[4.0, 5.0, 6.0])

        result, acquire, _ = self._execute_with_raw_acquisitions(platform, qprogram, [raw])

        (acquisition,) = acquire.call_args.kwargs["acquisitions"].values()
        assert [loop.variable.id for loop in acquisition.loops] == ["flux"]
        data = result.get(measurement)
        assert data.dims == ("flux", "IQ")
        assert data.coords["flux"].values.tolist() == [0.0, 0.1, 0.2]
        assert data.coords["flux"].attrs == {"units": "V"}
        assert data.values.tolist() == [[1.0, 4.0], [2.0, 5.0], [3.0, 6.0]]

    def test_qblox_results_of_a_flux_sweep_with_non_linear_crosstalk_come_back_once_per_point(self, platform: Platform):
        """The compensation unrolls the flux sweep, so the measurement runs once per point: as before, it comes back
        as one record per point, in the order they run."""
        qprogram, _ = self._flux_sweep_qprogram()
        platform.set_crosstalk(
            NonLinearCrosstalkMatrix.from_linear(
                CrosstalkMatrix.from_array(
                    ["flux_line_q0_bus", "flux_line_q1_bus"], np.linalg.inv([[1, 0.5], [0.5, 1]])
                )
            )
        )
        raw = _raw_acquisition(path0=[1.0, 2.0, 3.0], path1=[4.0, 5.0, 6.0])

        result, _, _ = self._execute_with_raw_acquisitions(platform, qprogram, [raw])

        assert [record.name for record in result.measurements] == ["m0", "m0", "m0"]
        assert [result.get(index).values.tolist() for index in range(3)] == [[1.0, 4.0], [2.0, 5.0], [3.0, 6.0]]

    def test_qblox_intertwined_results_scope(self, raw_measurement_data_intertwined_scope: dict, platform: Platform):
        """A scoped bus has its scope set up before the run and stored into its first acquisition: the trace is a
        record of its own, named after the scope, not split between the intertwined measurements."""
        weights = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qprogram = QProgram()
        scope = qprogram.qblox.scope(bus="feedline_input_output_bus", averaging=False, trigger_level=0.25)
        m0 = qprogram.qblox.acquire(bus="feedline_input_output_bus", weights=weights)
        m1 = qprogram.qblox.acquire(bus="feedline_input_output_bus", weights=weights)
        raw = copy.deepcopy(raw_measurement_data_intertwined_scope)
        raw["bins"] = _raw_acquisition(path0=[1.0, 2.0], path1=[3.0, 4.0])["bins"]

        result, acquire, setup_scope = self._execute_with_raw_acquisitions(platform, qprogram, [raw])

        setup_scope.assert_called_once_with(sequencer_id=0, averaging=False, trigger_level=0.25)
        acquire.assert_called_once_with(acquisitions=ANY, channel_id=0, scope=True)
        assert [record.name for record in result.measurements] == ["scope0", "m0", "m1"]
        assert result.get(m0).values.tolist() == [1.0, 3.0]
        assert result.get(m1).values.tolist() == [2.0, 4.0]
        trace = result.get(scope, field="raw")
        assert trace.dims == ("time", "IQ")
        assert trace.values.tolist() == [[1, 5], [2, 6], [3, 7], [4, 8]]
        assert trace.coords["time"].values.tolist() == [0, 1, 2, 3]
        assert result.get("scope0", field="raw").equals(trace)

    def test_qblox_scope_set_up_only_on_scoped_bus(self, platform: Platform):
        """Only the bus a ``qp.qblox.scope`` names is scoped."""
        weights = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qprogram = QProgram()
        qprogram.qblox.scope(bus="feedline_input_output_bus_1")
        qprogram.qblox.acquire(bus="feedline_input_output_bus", weights=weights)
        qprogram.qblox.acquire(bus="feedline_input_output_bus_1", weights=weights)

        _, acquire, setup_scope = self._execute_with_raw_acquisitions(
            platform, qprogram, [_raw_acquisition(path0=[1.0], path1=[2.0], scope=([0.5], [0.6]))]
        )

        setup_scope.assert_called_once_with(sequencer_id=ANY, averaging=True, trigger_level=None)
        assert sorted(call.kwargs["scope"] for call in acquire.call_args_list) == [False, True]

    def test_unintertwined_qblox_results_more_than_32_interleaved_measures(self, platform: Platform):
        """Regression: N>32 interleaved measures must be split into N separate results (one per measure), not
        packed into the first one."""
        n_measures = 33
        weights = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qprogram = QProgram()
        handles = [
            qprogram.qblox.acquire(
                bus="feedline_input_output_bus", weights=weights, fields=[MeasurementField.IQ, MeasurementField.STATE]
            )
            for _ in range(n_measures)
        ]
        raw = _raw_acquisition(
            path0=[float(i) for i in range(n_measures)],
            path1=[float(i) for i in range(n_measures)],
            threshold=[float(i) for i in range(n_measures)],
        )

        result, acquire, _ = self._execute_with_raw_acquisitions(platform, qprogram, [raw])

        acquisitions = acquire.call_args.kwargs["acquisitions"]
        assert [acquisition.intertwined for acquisition in acquisitions.values()] == [n_measures]
        assert len(result.measurements) == n_measures
        for i, handle in enumerate(handles):
            assert result.get(handle).values.tolist() == [float(i), float(i)]
            assert result.get(handle, field="state").values.tolist() == float(i)

    def test_execute_qprogram_n_acquisitions_same_bus_returns_n_results(self, platform: Platform):
        """Regression: with N acquisitions on the same bus, the platform must append exactly N results
        — not N² (which the old double-loop bug caused by pairing every bus_result with every
        acquisition_data instead of using zip)."""
        weights_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        n_measures = 2

        # Two acquires at different nesting depths produce two separate hardware acquisition slots
        # (each intertwined=1). A flat sequence of acquires shares one slot, so would not expose
        # the N² vs N pairing bug.
        qprogram = QProgram()
        with qprogram.average(1):
            m0 = qprogram.qblox.acquire(bus="feedline_input_output_bus", weights=weights_wf)
        m1 = qprogram.qblox.acquire(bus="feedline_input_output_bus", weights=weights_wf)

        result, _, _ = self._execute_with_raw_acquisitions(
            platform,
            qprogram,
            [_raw_acquisition(path0=[0.0], path1=[10.0]), _raw_acquisition(path0=[1.0], path1=[11.0])],
        )

        assert len(result.measurements) == n_measures
        assert result.get(m0).values.tolist() == [0.0, 10.0]
        assert result.get(m1).values.tolist() == [1.0, 11.0]

    def test_execute_qprogram_programs_threshold_with_weight_duration(self, platform: Platform):
        """The hardware threshold must be programmed using the weight duration derived from the QProgram,
        not a static integration_length from the runcard."""
        weights_wf = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        qprogram = QProgram()
        qprogram.qblox.acquire(bus="feedline_input_output_bus", weights=weights_wf)

        with (
            patch("qililab.platform.platform.open", create=True),
            patch.object(Bus, "upload_qpysequence"),
            patch.object(Bus, "run"),
            patch.object(Bus, "acquire_qprogram_results", return_value=[]),
            patch.object(QbloxModule, "sync_sequencer"),
            patch.object(QbloxModule, "desync_sequencer"),
            patch.object(QbloxQRM, "is_device_active", return_value=True),
            patch.object(QbloxQRM, "_set_device_threshold") as mock_set_threshold,
        ):
            platform.execute_qprogram(qprogram=qprogram)

        mock_set_threshold.assert_called_once_with(
            value=ANY,
            sequencer_id=ANY,
            integration_length=120,
        )

    def test_execute_qprogram_warns_when_bus_has_multiple_different_weight_durations(
        self, platform: Platform, caplog
    ):
        """A warning must be logged when the same ADC bus has acquisitions with different weight durations."""
        w1 = IQPair(I=Square(amplitude=1.0, duration=120), Q=Square(amplitude=0.0, duration=120))
        w2 = IQPair(I=Square(amplitude=1.0, duration=200), Q=Square(amplitude=0.0, duration=200))
        qprogram = QProgram()
        qprogram.qblox.acquire(bus="feedline_input_output_bus", weights=w1)
        qprogram.qblox.acquire(bus="feedline_input_output_bus", weights=w2)

        with (
            patch("qililab.platform.platform.open", create=True),
            patch.object(Bus, "upload_qpysequence"),
            patch.object(Bus, "run"),
            patch.object(Bus, "acquire_qprogram_results", return_value=[]),
            patch.object(QbloxModule, "sync_sequencer"),
            patch.object(QbloxModule, "desync_sequencer"),
            patch.object(QbloxQRM, "is_device_active", return_value=True),
            patch.object(QbloxQRM, "_set_device_threshold"),
        ):
            with caplog.at_level(logging.WARNING):
                platform.execute_qprogram(qprogram=qprogram)

        assert any(
            msg == "Bus 'feedline_input_output_bus' has multiple different weight durations: [120, 200]. Using the first value (120 ns) as integration length for threshold."
            for msg in caplog.messages
        )

    def test_setting_getting_filter_bus_error_raised(self, platform: Platform):
        #  Check that setting/getting a filter through a bus incorrectly raises the adequate error
        output_id = 1
        bus_alias = "drive_line_q0_bus"
        with pytest.raises(Exception, match=f"OutputID {output_id} is not linked to bus with alias {bus_alias}"):
            platform.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.EXPONENTIAL_STATE_0, value="bypassed", output_id=output_id)

        with pytest.raises(Exception, match="Filter parameters are controlled using output_id and not channel_id"):
            platform.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.EXPONENTIAL_STATE_0, value="bypassed", channel_id=output_id)

        with pytest.raises(Exception, match=f"OutputID {output_id} is not linked to bus with alias {bus_alias}"):
            platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.EXPONENTIAL_STATE_0, output_id=output_id)

        with pytest.raises(Exception, match="Filter parameters are controlled using output_id and not channel_id"):
            platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.EXPONENTIAL_STATE_0, channel_id=output_id)

    def test_setting_getting_filter_parameter_no_output_id_given(self, platform: Platform):
        old_value = 200
        new_value = 100

        time_constant = platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.EXPONENTIAL_TIME_CONSTANT_0,output_id=0)
        assert time_constant == old_value

        platform.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.EXPONENTIAL_TIME_CONSTANT_0, value = new_value)
        time_constant = platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.EXPONENTIAL_TIME_CONSTANT_0)
        assert time_constant == new_value

    def test_setting_getting_non_filter_parameter_error_raised(self, platform: Platform):
        sequencer = 3
        bus_alias = "drive_line_q0_bus"
        with pytest.raises(Exception, match="Only QBlox Filter parameters are controlled using output_id and not channel_id"):
            platform.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.IF, value=100e6, output_id=sequencer)

        with pytest.raises(Exception, match="Only QBlox Filter parameters are controlled using output_id and not channel_id"):
            platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.IF, output_id=sequencer)

        with pytest.raises(Exception, match=f"ChannelID {sequencer} is not linked to bus with alias {bus_alias}"):
            platform.set_parameter(alias="drive_line_q0_bus", parameter=Parameter.IF, value=100e6, channel_id=sequencer)

        with pytest.raises(Exception, match=f"ChannelID {sequencer} is not linked to bus with alias {bus_alias}"):
            platform.get_parameter(alias="drive_line_q0_bus", parameter=Parameter.IF, channel_id=sequencer)
    