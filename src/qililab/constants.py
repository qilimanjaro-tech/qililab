# Copyright 2023 Qilimanjaro Quantum Tech
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Constants"""

# Environment variables
# variable containing the path where data is saved
DATA = "DATA"
# variable containing the runcard's path
RUNCARDS = "RUNCARDS"

RESULTS_FILENAME = "results.yml"
EXPERIMENT_FILENAME = "experiment.yml"

DEFAULT_PLATFORM_NAME = "galadriel"

# 3 days
DEFAULT_TIMEOUT = 259200

GATE_ALIAS_REGEX = r"(?P<gate>[a-zA-Z]+)\((?P<qubits>\d+(?:,\s*\d+)*)\)"

# regex to identify flux control to bus mapping. Example flux control "phix_c0_1" corresponding to phix control of the coupler between qubits 0 and 1
FLUX_CONTROL_REGEX = r"^(?P<flux>phi[xzy])_(?:q(?P<qubit>\d+)|c(?P<coupler>\d+_\d+))$"

# TODO: Distribute constants over different classes


class RUNCARD:
    """YAML constants."""

    NAME = "name"
    ALIAS = "alias"
    INSTRUMENT = "instrument"
    INSTRUMENTS = "instruments"
    ELEMENTS = "elements"
    READOUT = "readout"
    GATES_SETTINGS = "gates_settings"
    PLATFORM = "platform"
    BUSES = "buses"
    AWG = "awg"
    SIGNAL_GENERATOR = "signal_generator"
    ATTENUATOR = "attenuator"
    SYSTEM_CONTROL = "system_control"
    INSTRUMENT_CONTROLLER = "instrument_controller"
    INSTRUMENT_CONTROLLERS = "instrument_controllers"
    FIRMWARE = "firmware"
    GATES = "gates"
    VOLTAGE_SOURCE = "voltage_source"
    CURRENT_SOURCE = "current_source"
    DISTORTIONS = "distortions"
    DELAY = "delay"
    FLUX_CONTROL_TOPOLOGY = "flux_control_topology"
    CHANNELS = "channels"
    DIGITAL = "digital"
    ANALOG = "analog"


class PLATFORM:
    """Platform attribute names."""

    TIMINGS_CALCULATION_METHOD = "timings_calculation_method"
    RESET_METHOD = "reset_method"
    PASSIVE_RESET_DURATION = "passive_reset_duration"


class CURRENTSOURCE:
    """CurrentSource attribute names."""

    CURRENT = "current"
    SPAN = "span"
    RAMPING_ENABLED = "ramping_enabled"
    RAMP_RATE = "ramp_rate"


class VOLTAGESOURCE:
    """VoltageSource attribute names."""

    VOLTAGE = "voltage"
    SPAN = "span"
    RAMPING_ENABLED = "ramping_enabled"
    RAMP_RATE = "ramp_rate"


class SIGNALGENERATOR:
    """SignalGenerator attribute names."""

    FREQUENCY = "frequency"
    PULSES = "pulses"


class EXPERIMENT:
    """Experiment constants."""

    HARDWARE_AVERAGE = "hardware_average"
    SOFTWARE_AVERAGE = "software_average"
    REPETITION_DURATION = "repetition_duration"
    SHAPE = "shape"
    RESULTS = "results"
    NUM_SCHEDULES = "num_schedules"
    LOOPS = "loops"
    OPTIONS = "options"
    CIRCUITS = "circuits"
    PULSE_SCHEDULES = "pulse_schedules"
    DESCRIPTION = "description"


class BUS:
    """Bus constants."""

    PORT = "port"
    SYSTEM_CONTROL = "system_control"
    ATTENUATOR = "attenuator"
    SCHEDULES = "schedules"
    NUM_SCHEDULES = "num_schedules"
    # shape of the results
    SHAPE = "shape"
    RESULTS = "results"


class PULSESCHEDULES:
    """Pulse Schedules attribute names."""

    ELEMENTS = "elements"


class PULSEBUSSCHEDULE:
    """PULSE BUS SCHEDULE attribute names."""

    TIMELINE = "timeline"
    PORT = "port"


class PULSE:
    """Pulse attribute names."""

    NAME = "name"
    AMPLITUDE = "amplitude"
    FREQUENCY = "frequency"
    PHASE = "phase"
    DURATION = "duration"
    PORT = "port"
    PULSE_SHAPE = "pulse_shape"


class PULSESHAPE:
    """PulseShape attribute names."""

    NAME = "name"


class PULSEDISTORTION:
    """PulsePredecessor attribute names."""

    NAME = "name"


class PULSEEVENT:
    """PulseEvent attribute names."""

    PULSE = "pulse"
    PULSE_DISTORTIONS = "pulse_distortions"
    START_TIME = "start_time"


class INSTRUMENTCONTROLLER:
    """Instrument controller attribute names."""

    CONNECTION = "connection"
    MODULES = "modules"
    RESET = "reset"
    REFERENCE_CLOCK = "reference_clock"


class CONNECTION:
    """Connection attribute names."""

    ADDRESS = "address"


class QBLOXRESULT:
    """Qblox Results attribute names."""

    INTEGRATION_LENGTHS = "integration_lengths"
    QBLOX_RAW_RESULTS = "qblox_raw_results"


class QBLOXMEASUREMENTRESULT:
    """Qblox Results attribute names."""

    RAW_MEASUREMENT_DATA = "raw_measurement_data"


class QMRESULT:
    """Quantum Machines Results attribute names."""

    I = "i"
    Q = "q"
    ADC1 = "adc1"
    ADC2 = "adc2"


class RESULTSDATAFRAME:
    """Results DataFrame Attributes"""

    SOFTWARE_AVG_INDEX = "software_avg_index"
    SEQUENCE_INDEX = "sequence_index"
    LOOP_INDEX = "loop_index_"
    QUBIT_INDEX = "qubit_index"
    RESULTS_INDEX = "results_index"
    BINS_INDEX = "bins_index"
    SCOPE_INDEX = "scope_index"
    ACQUISITION_INDEX = "acquisition_index"
    P0 = "p0"
    P1 = "p1"
    I = "i"
    Q = "q"
    AMPLITUDE = "amplitude"
    PHASE = "phase"


UNITS = {"frequency": "Hz"}

UNIT_PREFIX = {
    # yocto
    1e-24: "y",
    # zepto
    1e-21: "z",
    # atto
    1e-18: "a",
    # femto
    1e-15: "f",
    # pico
    1e-12: "p",
    # nano
    1e-9: "n",
    # micro
    1e-6: "u",
    # mili
    1e-3: "m",
    # centi
    1e-2: "c",
    # deci
    1e-1: "d",
    # kilo
    1e3: "k",
    # mega
    1e6: "M",
    # giga
    1e9: "G",
    # tera
    1e12: "T",
    # peta
    1e15: "P",
    # exa
    1e18: "E",
    # zetta
    1e21: "Z",
    # yotta
    1e24: "Y",
}


class QBLOXCONSTANTS:
    """Qblox Constants"""

    SCOPE_LENGTH = 16380
    FILTER_FIR_COEFF_LENGTH = 32
    EXT_TRIGGER_ADDRESS = 15
    # Default and minimum for qp.if_trigger()'s trigger_padding_ns.
    WAIT_TRIGGER_NETWORK_EXT_TRIGGER = 252
    # Default and minimum for qp.qblox.measure_reset()'s padding_after_measure: the time the trigger network takes to
    # carry a result between two modules. 400 ns is conservative, the official guideline is 388 ns.
    WAIT_TRIGGER_NETWORK_INTERMODULES = 400
    # Default and minimum for qp.qblox.measure_herald()'s padding_after_measure: the time each attempt's result takes to
    # come back to the same sequencer over LINQ feedback. Qblox recommends 1.25 times the Q1-to-Q1 latency, 160 ns for a
    # self-cast thresholded result. The shortest wait that worked on the QHC lab QRM (firmware 2.2.0) was 196 ns
    WAIT_LINQ_SELF_CAST = 200


class QDACCONSTANTS:
    """Qdac Constants"""

    DEFAULT_DWELL_US = 2


class AWGTypes:
    """Typings from AWG Types"""

    AWG_SEQUENCERS = "awg_sequencers"
    OUT_OFFSETS = "out_offsets"
    FILTERS = "filters"


class AWGSequencerTypes:
    """Types from AWG Sequencer Types"""

    IDENTIFIER = "identifier"
    INTERMEDIATE_FREQUENCY = "intermediate_frequency"
    OFFSET_I = "offset_i"
    OFFSET_Q = "offset_q"


class AWGIQChannelTypes:
    """Types from AWG IQ Channel Types"""

    IDENTIFIER = "identifier"
    I_CHANNEL = "i_channel"
    Q_CHANNEL = "q_channel"


class AWGChannelMappingTypes:
    """Types from AWG Channel Mapping Types"""

    AWG_SEQUENCER_IDENTIFIER = "awg_sequencer_identifier"
    AWG_SEQUENCER_PATH_IDENTIFIER = "awg_sequencer_path_identifier"


class AWGOutputChannelTypes:
    """Types from AWG Ouput Channel Types"""

    IDENTIFIER = "identifier"
