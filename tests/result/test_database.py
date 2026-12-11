"""Test StreamArray"""

# pylint: disable=protected-access
import copy
import datetime
import inspect
import os
import re
import warnings
from pathlib import Path
from typing import get_args
from unittest.mock import MagicMock, patch

import matplotlib as mpl
import numpy as np
import pytest
from tests.data import Galadriel

from qililab.data_management import build_platform
from qililab.qprogram import Calibration, QProgram
from qililab.result import AutocalMeasurement
from qililab.result.database import CalibrationRun, QaaS_Experiment
from qililab.result.database.database_manager import (
    DatabaseManager,
    DatabaseSchema,
    _load_config,
    get_db_manager,
    get_engine,
    load_by_id,
)
from qililab.result.database.database_measurements import Measurement, SequenceRun
from qililab.result.stream_results import StreamArray
from qililab.waveforms import Square

# Use non-interactive backend for testing
mpl.use("Agg")


# Dummy path for testing
EXPERIMENT_RESULTS_PATH = "dummy.hdf5"


@pytest.fixture(name="db_manager")
def fixture_db_manager():
    with patch("qililab.result.database.database_manager.get_engine") as mock_engine:
        mock_engine.return_value = MagicMock()

        with patch("qililab.result.database.database_manager.sessionmaker") as mock_sessionmaker:
            with patch("qililab.result.database.database_manager._load_config") as mock_load_config:
                mock_load_config.return_value = {
                    "user": "user",
                    "passwd": "pass",
                    "host": "host",
                    "port": "5432",
                    "database": "db",
                    "base_path_local": "/local_test/",
                    "base_path_shared": "/shared_test/",
                    "data_write_folder": "measurement_folder",
                }

                mock_session = MagicMock()
                mock_context_manager = MagicMock()
                mock_context_manager.__enter__.return_value = mock_session
                mock_sessionmaker.return_value = lambda: mock_context_manager

                dbm = DatabaseManager("test_file.ini", "database")
                dbm._mock_session = mock_session
                return dbm


@pytest.fixture(name="db_manager_autocal")
def fixture_db_manage_autocal(db_manager):
    db_manager.database_schema = "autocal"
    return db_manager


def _entry(model, id: int) -> MagicMock:
    """Mock database entry of ``model`` with its primary key set to ``id``."""
    entry = MagicMock(spec=model)
    setattr(entry, model.__mapper__.get_property_by_column(model.__mapper__.primary_key[0]).key, id)
    entry.result_path = "/local_test/results/file.h5"
    return entry


@pytest.fixture(name="measurement")
def fixture_measurement():
    return Measurement(
        experiment_name="test_experiment",
        sample_name="sampleA",
        result_path="/test/result.h5",
        experiment_completed=False,
        start_time=datetime.datetime(2023, 1, 1, 12, 0, 0),
        cooldown="CDX",
    )


@pytest.fixture(name="sequence_run")
def fixture_sequence_run():
    return SequenceRun(
        sequence_tree={"test_run": "test_experiment"},
        sequence_name="sequence",
        sample_name="sampleA",
        cooldown="CDX",
        sequence_completed=False,
        start_time=datetime.datetime(2023, 1, 1, 12, 0, 0),
    )


@pytest.fixture(name="autocalibration_measurement")
def fixture_autocalibration_measurement():
    return AutocalMeasurement(
        experiment_name="test_experiment",
        calibration_id=1,
        result_path="/test/result.h5",
        experiment_completed=False,
        start_time=datetime.datetime(2023, 1, 1, 12, 0, 0),
        qbit_idx=0,
    )


@pytest.fixture(name="calibration_tree")
def fixture_calibration_tree():
    return CalibrationRun(
        date=datetime.datetime(2023, 1, 1, 12, 0, 0),
        calibration_tree={"test_tree": "test"},
        calibration_completed=False,
        sample_name="sampleA",
        cooldown="CDX",
    )


@pytest.fixture(name="qaas_measurement")
def fixture_qaas_measurement():
    return QaaS_Experiment(
        job_id=1,
        experiment_name="test_experiment",
        sample_name="sampleA",
        result_path="/test/result.h5",
        experiment_completed=False,
        start_time=datetime.datetime(2023, 1, 1, 12, 0, 0),
        cooldown="CDX",
    )


class TestMeasurement:
    """Test Measurement class"""

    @patch("qililab.result.database.database_measurements.dt")
    def test_end_experiment(self, mock_datetime, measurement):
        fixed_now = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_now

        mock_session_context = MagicMock()
        mock_session = MagicMock()
        mock_session_context.__enter__.return_value = mock_session
        mock_session.merge.return_value = measurement

        result = measurement.end_experiment(lambda: mock_session_context)

        assert result.end_time == fixed_now
        assert result.experiment_completed is True
        assert result.run_length == fixed_now - measurement.start_time
        mock_session.commit.assert_called_once()

    @patch("qililab.result.database.database_manager.dt")
    def test_end_experiment_raises_exception(self, mock_datetime, measurement):
        fixed_now = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_now

        mock_session_context = MagicMock()
        mock_session = MagicMock()
        mock_session_context.__enter__.return_value = mock_session
        mock_session.merge.return_value = measurement
        mock_session.commit.side_effect = Exception("Measurement error")

        with pytest.raises(Exception, match="Measurement error"):
            result = measurement.end_experiment(lambda: mock_session_context)

        mock_session.rollback.assert_called_once()

    @staticmethod
    def _fitting_db_manager(persisted):
        mock_session_context = MagicMock()
        mock_session = MagicMock()
        mock_session_context.__enter__.return_value = mock_session
        mock_session.query.return_value.where.return_value.one_or_none.return_value = persisted

        mock_db_manager = MagicMock()
        mock_db_manager.session = lambda: mock_session_context
        return mock_db_manager, mock_session

    @staticmethod
    def _persisted_row(entry):
        return type(entry)(
            measurement_id=entry.measurement_id,
            experiment_completed=True,
            end_time=datetime.datetime(2023, 1, 1, 13, 0, 0),
            fitting_path="/test/stored_fit.h5",
            fitting_parameters={"stored": 0.0},
        )

    @pytest.mark.parametrize("entry_fixture", ["measurement", "autocalibration_measurement"])
    def test_add_fitting_updates_only_fitting_columns_of_persisted_row(self, entry_fixture, request):
        stale_entry = request.getfixturevalue(entry_fixture)
        stale_entry.measurement_id = 1
        persisted = self._persisted_row(stale_entry)
        mock_db_manager, mock_session = self._fitting_db_manager(persisted)

        result = stale_entry.add_fitting(mock_db_manager, path="/test/fit.h5", parameters={"a": 1.0})

        assert result is persisted
        assert result.fitting_path == "/test/fit.h5"
        assert result.fitting_parameters == {"a": 1.0}
        assert result.experiment_completed is True
        assert result.end_time == datetime.datetime(2023, 1, 1, 13, 0, 0)
        assert result is not stale_entry
        assert stale_entry.fitting_path is None
        assert stale_entry.fitting_parameters is None
        assert stale_entry.experiment_completed is False
        assert stale_entry.end_time is None
        mock_session.query.assert_called_once_with(type(stale_entry))
        mock_session.merge.assert_not_called()
        mock_session.commit.assert_called_once()

    @pytest.mark.parametrize("entry_fixture", ["measurement", "autocalibration_measurement"])
    @pytest.mark.parametrize(
        ("kwargs", "expected_path", "expected_parameters"),
        [
            ({"parameters": {"a": 1.0}}, "/test/stored_fit.h5", {"a": 1.0}),
            ({"path": "", "parameters": {"a": 1.0}}, "/test/stored_fit.h5", {"a": 1.0}),
            ({"path": "/test/fit.h5"}, "/test/fit.h5", {"stored": 0.0}),
            ({"path": "/test/fit.h5", "parameters": {}}, "/test/fit.h5", {"stored": 0.0}),
        ],
        ids=["no_path", "empty_path", "no_parameters", "empty_parameters"],
    )
    def test_add_fitting_keeps_stored_value_when_empty_or_none(
        self, entry_fixture, kwargs, expected_path, expected_parameters, request
    ):
        entry = request.getfixturevalue(entry_fixture)
        entry.measurement_id = 1
        persisted = self._persisted_row(entry)
        mock_db_manager, mock_session = self._fitting_db_manager(persisted)

        result = entry.add_fitting(mock_db_manager, **kwargs)

        assert result.fitting_path == expected_path
        assert result.fitting_parameters == expected_parameters
        mock_session.commit.assert_called_once()

    @pytest.mark.parametrize("entry_fixture", ["measurement", "autocalibration_measurement"])
    def test_add_fitting_raises_index_error_measurement_not_found(self, entry_fixture, request):
        entry = request.getfixturevalue(entry_fixture)
        entry.measurement_id = 1
        mock_db_manager, mock_session = self._fitting_db_manager(None)

        with pytest.raises(IndexError, match=f"{type(entry).__name__} entry '1' does not exist."):
            entry.add_fitting(mock_db_manager, path="/test/fit.h5")

        mock_session.commit.assert_not_called()

    @pytest.mark.parametrize("entry_fixture", ["measurement", "autocalibration_measurement"])
    def test_add_fitting_raises_exception(self, entry_fixture, request):
        entry = request.getfixturevalue(entry_fixture)
        entry.measurement_id = 1
        mock_db_manager, mock_session = self._fitting_db_manager(self._persisted_row(entry))
        mock_session.commit.side_effect = Exception("Measurement error")

        with pytest.raises(Exception, match="Measurement error"):
            entry.add_fitting(mock_db_manager, path="/test/fit.h5")

        mock_session.rollback.assert_called_once()

    @patch("qililab.result.database.database_autocal.dt")
    def test_autocalibration_update_platform(self, mock_datetime, autocalibration_measurement):
        fixed_now = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_now

        mock_session_context = MagicMock()
        mock_session = MagicMock()
        mock_session_context.__enter__.return_value = mock_session
        mock_session.merge.return_value = autocalibration_measurement

        mock_platform = build_platform(runcard=copy.deepcopy(Galadriel.runcard))

        result = autocalibration_measurement.update_platform(lambda: mock_session_context, mock_platform)

        assert result.platform_after == mock_platform.to_dict()
        mock_session.commit.assert_called_once()

    @patch("qililab.result.database.database_autocal.dt")
    def test_autocalibration_update_platform_raises_exception(self, mock_datetime, autocalibration_measurement):
        fixed_now = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_now

        mock_session_context = MagicMock()
        mock_session = MagicMock()
        mock_session_context.__enter__.return_value = mock_session
        mock_session.merge.return_value = autocalibration_measurement
        mock_session.commit.side_effect = Exception("Measurement error")

        mock_platform = build_platform(runcard=copy.deepcopy(Galadriel.runcard))

        with pytest.raises(Exception, match="Measurement error"):
            result = autocalibration_measurement.update_platform(lambda: mock_session_context, mock_platform)

        mock_session.rollback.assert_called_once()

    @patch("qililab.result.database.database_autocal.dt")
    def test_autocalibration_end_experiment(self, mock_datetime, autocalibration_measurement):
        fixed_now = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_now

        mock_session_context = MagicMock()
        mock_session = MagicMock()
        mock_session_context.__enter__.return_value = mock_session
        mock_session.merge.return_value = autocalibration_measurement

        result = autocalibration_measurement.end_experiment(lambda: mock_session_context)

        assert result.end_time == fixed_now
        assert result.experiment_completed is True
        assert result.run_length == fixed_now - autocalibration_measurement.start_time
        mock_session.commit.assert_called_once()

    @patch("qililab.result.database.database_autocal.dt")
    def test_autocalibration_end_experiment_raises_exception(self, mock_datetime, autocalibration_measurement):
        fixed_now = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_now

        mock_session_context = MagicMock()
        mock_session = MagicMock()
        mock_session_context.__enter__.return_value = mock_session
        mock_session.merge.return_value = autocalibration_measurement
        mock_session.commit.side_effect = Exception("Measurement error")

        with pytest.raises(Exception, match="Measurement error"):
            result = autocalibration_measurement.end_experiment(lambda: mock_session_context)

        mock_session.rollback.assert_called_once()

    @patch("qililab.result.database.database_autocal.dt")
    def test_autocalibration_end_calibration(self, mock_datetime, calibration_tree):
        fixed_now = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_now

        mock_session_context = MagicMock()
        mock_session = MagicMock()
        mock_session_context.__enter__.return_value = mock_session
        mock_session.merge.return_value = calibration_tree

        result = calibration_tree.end_calibration(lambda: mock_session_context)

        assert result.date == fixed_now
        assert result.calibration_completed is True
        mock_session.commit.assert_called_once()

    @patch("qililab.result.database.database_autocal.dt")
    def test_autocalibration_end_calibration_raises_exception(self, mock_datetime, calibration_tree):
        fixed_now = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_now

        mock_session_context = MagicMock()
        mock_session = MagicMock()
        mock_session_context.__enter__.return_value = mock_session
        mock_session.merge.return_value = calibration_tree
        mock_session.commit.side_effect = Exception("Measurement error")

        with pytest.raises(Exception, match="Measurement error"):
            result = calibration_tree.end_calibration(lambda: mock_session_context)

        mock_session.rollback.assert_called_once()

    @patch("qililab.result.database.database_qaas.dt")
    def test_qaas_end_experiment(self, mock_datetime, qaas_measurement):
        fixed_now = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_now

        mock_session_context = MagicMock()
        mock_session = MagicMock()
        mock_session_context.__enter__.return_value = mock_session
        mock_session.merge.return_value = qaas_measurement

        result = qaas_measurement.end_experiment(lambda: mock_session_context)

        assert result.end_time == fixed_now
        assert result.experiment_completed is True
        assert result.run_length == fixed_now - qaas_measurement.start_time
        mock_session.commit.assert_called_once()

    @patch("qililab.result.database.database_qaas.dt")
    def test_qaas_end_experiment_raises_exception(self, mock_datetime, qaas_measurement):
        fixed_now = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_now

        mock_session_context = MagicMock()
        mock_session = MagicMock()
        mock_session_context.__enter__.return_value = mock_session
        mock_session.merge.return_value = qaas_measurement
        mock_session.commit.side_effect = Exception("Measurement error")

        with pytest.raises(Exception, match="Measurement error"):
            result = qaas_measurement.end_experiment(lambda: mock_session_context)

        mock_session.rollback.assert_called_once()

    @patch("qililab.result.database.database_measurements.ExperimentResults")
    def test_read_experiment(self, mock_experiment_results, measurement):
        mock_instance = MagicMock()
        mock_instance.get.return_value = ("data", "dims")
        mock_experiment_results.return_value.__enter__.return_value = mock_instance

        data, dims = measurement.read_experiment()

        assert data == "data"
        assert dims == "dims"
        mock_experiment_results.assert_called_once_with(measurement.result_path)

    @patch("qililab.result.database.database_measurements.ExperimentResults")
    @patch("qililab.result.database.database_measurements.DataArray")
    def test_read_experiment_xarray(self, mock_data_array, mock_experiment_results, measurement):
        mock_results = MagicMock()
        dims_mock = [
            MagicMock(labels=["x"], values=[[0, 1]]),
            MagicMock(labels=["I/Q"], values=[[0, 1]]),
        ]
        data_mock = MagicMock()
        data_mock.take.side_effect = [np.array([[1.0]]), np.array([[2.0]])]

        mock_results.get.return_value = (data_mock, dims_mock)
        mock_experiment_results.return_value.__enter__.return_value = mock_results

        measurement.read_experiment_xarray()

        data_mock.take.assert_any_call(indices=0, axis=1)
        data_mock.take.assert_any_call(indices=1, axis=1)
        mock_data_array.assert_called_once()

    @patch("qililab.result.database.database_measurements.load_results")
    def test_load_h5(self, mock_load_results, measurement):
        with warnings.catch_warnings():
            warnings.simplefilter("error", FutureWarning)
            measurement.load_h5()
        mock_load_results.assert_called_once_with(measurement.result_path)

    @patch("qililab.result.database.database_measurements.read_hdf")
    def test_load_df(self, mock_read_hdf, measurement):
        measurement.load_df()
        mock_read_hdf.assert_called_once_with(measurement.result_path)

    @patch("qililab.result.database.database_measurements.read_hdf")
    def test_load_xarray(self, mock_read_hdf, measurement):
        mock_df = MagicMock()
        mock_read_hdf.return_value = mock_df
        measurement.load_xarray()
        mock_df.to_xarray.assert_called_once()

    @patch("qililab.result.database.database_measurements.read_hdf")
    def test_read_numpy(self, mock_read_hdf, measurement):
        mock_da = MagicMock()
        mock_da.dims = ["batch", "x", "y"]
        mock_da.coords = {"x": MagicMock(values=np.array([1, 2])), "y": MagicMock(values=np.array([3, 4]))}
        mock_da.to_numpy.return_value = np.array([[[1, 2], [3, 4]]])

        mock_xr = MagicMock()
        mock_xr.to_dataarray.return_value = mock_da
        mock_df = MagicMock()
        mock_df.to_xarray.return_value = mock_xr

        mock_read_hdf.return_value = mock_df

        arr, labels = measurement.read_numpy()

        assert isinstance(arr, np.ndarray)
        assert "x" in labels and "y" in labels
        mock_read_hdf.assert_called_once()

    @patch("qililab.result.database.database_autocal.load_results")
    def test_autocalibration_load_h5(self, mock_load_results, autocalibration_measurement):
        autocalibration_measurement.load_h5()
        mock_load_results.assert_called_once_with(autocalibration_measurement.result_path)

    def test_autocalibration_target_wraps_qbit_idx(self):
        assert AutocalMeasurement(qbit_idx="3").target == ["3"]
        assert AutocalMeasurement().target is None

    def test_autocalibration_platform_maps_to_platform_before_column(self):
        assert AutocalMeasurement.__table__.c.platform_before is AutocalMeasurement.__mapper__.c.platform
        assert "platform" not in AutocalMeasurement.__table__.c
        assert AutocalMeasurement(platform={"name": "p"}).platform == {"name": "p"}

    @patch("qililab.result.database.database_qaas.ExperimentResults")
    def test_experiment_load_experiment(self, mock_ExperimentResults, qaas_measurement):

        mock_get = MagicMock()
        mock_get.get.return_value = ([1, 2, 3], [3])

        mock_ExperimentResults.return_value.__enter__.return_value = mock_get

        qaas_measurement.load_experiment()

        mock_ExperimentResults.assert_called_once_with(qaas_measurement.result_path)
        mock_get.get.assert_called_once_with()


class Testdatabase:
    """Test database class"""

    def test_database_manager_raises_error_wrong_config(self):
        config = {
            "user": "user",
            "passwd": "passwd",
            "host": "host",
            "port": "5432",
            "database": "database",
        }

        del config["user"]
        del config["port"]
        del config["database"]
        with patch("qililab.result.database.database_manager._load_config") as mock_load_config:
            mock_load_config.return_value = config

            with pytest.raises(ValueError) as exc_info:
                DatabaseManager("test_file.ini", "database")

            message = str(exc_info.value)
            assert "user" in message
            assert "port" in message
            assert "database" in message
            # keys that were present should not be flagged
            assert "host" not in message.split("Missing the database keys:")[1]

    @staticmethod
    def _build_db_manager(config_schema: str | None = None, **kwargs) -> DatabaseManager:
        config = {"user": "user", "passwd": "pass", "host": "host", "port": "5432", "database": "db"}
        if config_schema is not None:
            config["database_schema"] = config_schema
        with (
            patch("qililab.result.database.database_manager._load_config", return_value=config),
            patch("qililab.result.database.database_manager.get_engine"),
            patch("qililab.result.database.database_manager.sessionmaker"),
        ):
            return DatabaseManager("test_file.ini", "database", **kwargs)

    def test_database_schema_defaults_to_measurements(self):
        assert self._build_db_manager().database_schema == "measurements"

    def test_database_schema_from_argument(self):
        assert self._build_db_manager(database_schema="autocal").database_schema == "autocal"

    def test_database_schema_from_config_does_not_warn(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            db_manager = self._build_db_manager(config_schema="qaas")
        assert db_manager.database_schema == "qaas"

    def test_database_schema_argument_overrides_config_with_warning(self):
        with pytest.warns(UserWarning, match="Using 'autocal'"):
            db_manager = self._build_db_manager(config_schema="measurements", database_schema="autocal")
        assert db_manager.database_schema == "autocal"

    def test_database_schema_matching_argument_and_config_does_not_warn(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            db_manager = self._build_db_manager(config_schema="autocal", database_schema="autocal")
        assert db_manager.database_schema == "autocal"

    @pytest.mark.parametrize(
        ("config_schema", "database_schema"), [(None, "wrong"), ("wrong", None)], ids=["argument", "config"]
    )
    def test_database_schema_invalid_raises_error(self, config_schema, database_schema):
        with pytest.raises(ValueError, match="'wrong' is not a valid 'database_schema'"):
            self._build_db_manager(config_schema=config_schema, database_schema=database_schema)

    @pytest.mark.parametrize(
        ("method", "schema"),
        [
            *[
                (name, "measurements")
                for name in (
                    "set_sample_and_cooldown",
                    "add_cooldown",
                    "add_sample",
                    "add_sequence_run",
                    "load_by_id",
                    "load_sequence_by_id",
                    "tail",
                    "head",
                    "get_qprogram",
                    "get_calibration",
                    "get_platform",
                    "get_debug",
                    "get_dc_offsets",
                    "add_measurement",
                    "add_results",
                )
            ],
            *[
                (name, "autocal")
                for name in (
                    "add_calibration_run",
                    "add_autocal_measurement",
                    "update_platform",
                    "load_calibration_by_id",
                )
            ],
            *[(name, "qaas") for name in ("add_experiment", "load_experiment_by_id")],
        ],
    )
    def test_schema_specific_methods_raise_error_on_other_schema(self, db_manager: DatabaseManager, method, schema):
        bound = getattr(db_manager, method)
        required = [
            MagicMock()
            for parameter in inspect.signature(bound).parameters.values()
            if parameter.default is inspect.Parameter.empty
        ]
        for other in sorted(set(get_args(DatabaseSchema)) - {schema}):
            db_manager.database_schema = other
            with pytest.raises(ValueError, match=f"`{method}` needs a DatabaseManager with database_schema='{schema}'"):
                bound(*required)
        db_manager._mock_session.assert_not_called()
        assert db_manager._mock_session.method_calls == []

    def test_set_sample(self, db_manager: DatabaseManager):
        mock_session = db_manager.session()
        mock_session.query.return_value.scalar.return_value = True
        db_manager.set_sample_and_cooldown("sample1")
        assert db_manager.current_sample == "sample1"

    def test_set_sample_and_cooldown(self, db_manager: DatabaseManager):
        mock_session = db_manager.session()
        mock_session.query.return_value.scalar.return_value = True
        db_manager.set_sample_and_cooldown("sample1", "CD1")
        assert db_manager.current_sample == "sample1"
        assert db_manager.current_cd == "CD1"

    def test_set_sample_and_cooldown_warn_inactive_cd(self, db_manager: DatabaseManager):
        mock_session = db_manager.session()
        mock_session.__enter__.return_value = mock_session

        # Mock sample and cooldown
        mock_sample = MagicMock()
        mock_sample.scalar.return_value = True
        # Mocking CD active as false
        mock_cd_object = MagicMock(active=False)
        mock_cd = MagicMock()
        mock_cd.filter.return_value.one_or_none.return_value = mock_cd_object

        mock_session.query.side_effect = [mock_sample, mock_cd]

        # Patch warnings.warn and assert correct call
        with patch("warnings.warn") as mock_warn:
            db_manager.set_sample_and_cooldown(sample="sample1", cooldown="cooldown1")
            mock_warn.assert_any_call("Cooldown 'cooldown1' is not active. Make sure you have set the right cooldown.")

    def test_set_sample_and_cooldown_invalid_sample(self, db_manager: DatabaseManager):
        # Sample does not exist
        db_manager._mock_session.query.return_value.scalar.return_value = False
        with pytest.raises(Exception, match="Sample entry 'sample1' does not exist. Add it with add_sample()"):
            db_manager.set_sample_and_cooldown("sample1")

    def test_set_sample_and_cooldown_invalid_cooldown(self, db_manager: DatabaseManager):
        # Sample exists
        db_manager._mock_session.query.return_value.scalar.return_value = True
        # Cooldown does not exist
        db_manager._mock_session.query.return_value.filter.return_value.one_or_none.return_value = None

        with pytest.raises(Exception, match="CD entry 'CD1' does not exist. Add it with add_cooldown()"):
            db_manager.set_sample_and_cooldown("sample1", "CD1")

    def test_add_cooldown(self, db_manager: DatabaseManager):
        cooldown_data = {
            "cooldown": "c1",
            "date": datetime.date.today(),
            "fridge": "f1",
        }

        db_manager.add_cooldown(**cooldown_data)

        db_manager._mock_session.add.assert_called()
        db_manager._mock_session.commit.assert_called()

    def test_add_cooldown_raises_exception(self, db_manager: DatabaseManager):
        cooldown_data = {
            "cooldown": "c1",
            "date": datetime.date.today(),
            "fridge": "f1",
        }

        mock_session = MagicMock()
        mock_session.__enter__.return_value = mock_session
        mock_session.commit.side_effect = Exception("DB error")

        db_manager.session = MagicMock(return_value=mock_session)

        with pytest.raises(Exception, match="DB error"):
            db_manager.add_cooldown(**cooldown_data)

        mock_session.rollback.assert_called_once()

    def test_add_sample(self, db_manager: DatabaseManager):
        sample_data = {
            "sample_name": "s1",
            "manufacturer": "mfg",
            "wafer": "w1",
            "sample": "sam1",
            "fab_run": "run42",
            "device_design": "designX",
            "n_qubits_per_device": [5, 5],
            "additional_info": "test info",
        }

        db_manager.add_sample(**sample_data)

        db_manager._mock_session.add.assert_called()
        db_manager._mock_session.commit.assert_called()

    def test_add_sample_raises_exception(self, db_manager: DatabaseManager):
        sample_data = {
            "sample_name": "s1",
            "manufacturer": "mfg",
            "wafer": "w1",
            "sample": "sam1",
            "fab_run": "run42",
            "device_design": "designX",
            "n_qubits_per_device": [5, 5],
            "additional_info": "test info",
        }

        mock_session = MagicMock()
        mock_session.__enter__.return_value = mock_session
        mock_session.commit.side_effect = Exception("DB error")

        db_manager.session = MagicMock(return_value=mock_session)

        with pytest.raises(Exception, match="DB error"):
            db_manager.add_sample(**sample_data)

        mock_session.rollback.assert_called_once()

    def test_add_sequence_run(self, db_manager: DatabaseManager):
        sequence_tree = {
            "nodes": [
                {
                    "name": "TwoTone",
                    "experiment": "two_tone",
                    "parameters": {
                        "qubit_idx": [11, 13],
                        "hw_avg": 2000,
                        "repetition_duration": 200000,
                        "sweep_values": [-5e6, 5e6, 0.2e6],
                    },
                },
                {
                    "name": "Rabi",
                    "experiment": "rabi",
                    "parameters": {
                        "qubit_idx": [11, 13],
                        "hw_avg": 4000,
                        "repetition_duration": 200000,
                        "sweep_values": [0, 1, 61],
                    },
                },
            ],
            "dependencies": [["TwoTone", "Rabi"]],
        }

        db_manager.add_sequence_run(
            sequence_tree=sequence_tree, sequence_name="Sequence", sample_name="sampleA", cooldown="CDX"
        )

        db_manager._mock_session.add.assert_called()
        db_manager._mock_session.commit.assert_called()

    def test_add_sequence_run_raises_exception(self, db_manager: DatabaseManager):
        sequence_tree = {
            "nodes": [
                {
                    "name": "TwoTone",
                    "experiment": "two_tone",
                    "parameters": {
                        "qubit_idx": [11, 13],
                        "hw_avg": 2000,
                        "repetition_duration": 200000,
                        "sweep_values": [-5e6, 5e6, 0.2e6],
                    },
                },
                {
                    "name": "Rabi",
                    "experiment": "rabi",
                    "parameters": {
                        "qubit_idx": [11, 13],
                        "hw_avg": 4000,
                        "repetition_duration": 200000,
                        "sweep_values": [0, 1, 61],
                    },
                },
            ],
            "dependencies": [["TwoTone", "Rabi"]],
        }

        mock_session = MagicMock()
        mock_session.__enter__.return_value = mock_session
        mock_session.commit.side_effect = Exception("DB error")

        db_manager.session = MagicMock(return_value=mock_session)

        with pytest.raises(Exception, match="DB error"):
            db_manager.add_sequence_run(
                sequence_tree=sequence_tree, sequence_name="Sequence", sample_name="sampleA", cooldown="CDX"
            )

        mock_session.rollback.assert_called_once()

    @patch("qililab.result.database.database_measurements.dt")
    def test_end_sequence(self, mock_datetime, sequence_run):
        fixed_now = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_now

        mock_session_context = MagicMock()
        mock_session = MagicMock()
        mock_session_context.__enter__.end_sequence = mock_session
        mock_session.merge.return_value = sequence_run

        result = sequence_run.end_sequence(lambda: mock_session_context)

        assert result.end_time == fixed_now
        assert result.sequence_completed is True

    @patch("qililab.result.database.database_measurements.dt")
    def test_end_sequence_raises_exception(self, mock_datetime, sequence_run):
        fixed_now = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_now

        mock_session_context = MagicMock()
        mock_session = MagicMock()
        mock_session_context.__enter__.return_value = mock_session
        mock_session.merge.return_value = sequence_run
        mock_session.commit.side_effect = Exception("Measurement error")

        with pytest.raises(Exception, match="Measurement error"):
            result = sequence_run.end_sequence(lambda: mock_session_context)

        mock_session.rollback.assert_called_once()

    def test_add_calibration_run(self, db_manager_autocal: DatabaseManager):
        calibration_tree = {
            "nodes": [
                {
                    "name": "TwoTone",
                    "experiment": "two_tone",
                    "parameters": {
                        "qubit_idx": [11, 13],
                        "hw_avg": 2000,
                        "repetition_duration": 200000,
                        "sweep_values": [-5e6, 5e6, 0.2e6],
                    },
                },
                {
                    "name": "Rabi",
                    "experiment": "rabi",
                    "parameters": {
                        "qubit_idx": [11, 13],
                        "hw_avg": 4000,
                        "repetition_duration": 200000,
                        "sweep_values": [0, 1, 61],
                    },
                },
            ],
            "dependencies": [["TwoTone", "Rabi"]],
        }

        db_manager_autocal.add_calibration_run(calibration_tree=calibration_tree, sample_name="sampleA", cooldown="CDX")

        db_manager_autocal._mock_session.add.assert_called()
        db_manager_autocal._mock_session.commit.assert_called()

        # It raises with the wrong Schema.
        db_manager_autocal.database_schema = "measurements"
        with pytest.raises(ValueError, match="needs a DatabaseManager with database_schema"):
            db_manager_autocal.add_calibration_run(
                calibration_tree=calibration_tree, sample_name="sampleA", cooldown="CDX"
            )

    def test_add_calibration_run_raises_exception(self, db_manager_autocal: DatabaseManager):
        calibration_tree = {
            "nodes": [
                {
                    "name": "TwoTone",
                    "experiment": "two_tone",
                    "parameters": {
                        "qubit_idx": [11, 13],
                        "hw_avg": 2000,
                        "repetition_duration": 200000,
                        "sweep_values": [-5e6, 5e6, 0.2e6],
                    },
                },
                {
                    "name": "Rabi",
                    "experiment": "rabi",
                    "parameters": {
                        "qubit_idx": [11, 13],
                        "hw_avg": 4000,
                        "repetition_duration": 200000,
                        "sweep_values": [0, 1, 61],
                    },
                },
            ],
            "dependencies": [["TwoTone", "Rabi"]],
        }

        mock_session = MagicMock()
        mock_session.__enter__.return_value = mock_session
        mock_session.commit.side_effect = Exception("DB error")

        db_manager_autocal.session = MagicMock(return_value=mock_session)

        with pytest.raises(Exception, match="DB error"):
            db_manager_autocal.add_calibration_run(
                calibration_tree=calibration_tree, sample_name="sampleA", cooldown="CDX"
            )

        mock_session.rollback.assert_called_once()

    def test_load_by_id(self, db_manager: DatabaseManager):
        mock_measurement = MagicMock(spec=Measurement)
        mock_measurement.result_path = "/local_test/results/file.h5"
        mock_measurement.measurement_id = 123

        db_manager._mock_session.query.return_value.filter.return_value.all.return_value = [mock_measurement]

        with patch("os.path.isfile", return_value=False):
            result = db_manager.load_by_id(123)

        db_manager._mock_session.query.assert_called()
        assert result.result_path == "/shared_test/results/file.h5"

    def test_load_by_id_list(self, db_manager: DatabaseManager):
        mock_measurement = MagicMock(spec=Measurement)
        mock_measurement.result_path = "/local_test/results/file.h5"
        mock_measurement.measurement_id = 123

        mock_measurement_2 = MagicMock(spec=Measurement)
        mock_measurement_2.result_path = "/local_test/results_2/file.h5"
        mock_measurement_2.measurement_id = 456

        db_manager._mock_session.query.return_value.filter.return_value.all.return_value = [
            mock_measurement,
            mock_measurement_2,
        ]

        with patch("os.path.isfile", return_value=False):
            result = db_manager.load_by_id([123, 456])

        db_manager._mock_session.query.assert_called()
        assert result[0].result_path == "/shared_test/results/file.h5"
        assert result[1].result_path == "/shared_test/results_2/file.h5"

    @pytest.mark.parametrize(
        ("database_schema", "model"), [("measurements", Measurement), ("autocal", AutocalMeasurement)]
    )
    @pytest.mark.parametrize(
        ("kwargs", "expected_path"),
        [({"path": "/test/fit.h5"}, "/test/fit.h5"), ({}, None)],
        ids=["with_path", "without_path"],
    )
    def test_add_fitting(self, db_manager: DatabaseManager, database_schema, model, kwargs, expected_path):
        db_manager.database_schema = database_schema
        mock_measurement = MagicMock(spec=model)
        mock_measurement.add_fitting.return_value = mock_measurement

        with patch.object(db_manager, "_load_by_id", return_value=mock_measurement) as mock_load:
            result = db_manager.add_fitting(123, **kwargs, parameters={"a": 1.0})

        mock_load.assert_called_once_with(model, 123)
        mock_measurement.add_fitting.assert_called_once_with(db_manager, expected_path, {"a": 1.0})
        assert result == mock_measurement

    def test_add_fitting_raises_exception_measurement_not_found(self, db_manager: DatabaseManager):
        db_manager._mock_session.query.return_value.filter.return_value.all.return_value = []
        with pytest.raises(IndexError, match=r"Measurement entry \[123\] does not exist."):
            db_manager.add_fitting(123, path="/test/fit.h5")

    @pytest.mark.parametrize(
        ("database_schema", "model"),
        [("measurements", Measurement), ("autocal", AutocalMeasurement), ("qaas", QaaS_Experiment)],
    )
    @pytest.mark.parametrize("id", [123, [123, 456]], ids=["int", "list"])
    def test_load_entry_by_id_uses_model_of_database_schema(
        self, db_manager: DatabaseManager, database_schema, model, id
    ):
        db_manager.database_schema = database_schema
        with patch.object(db_manager, "_load_by_id", return_value="entry") as mock_loader:
            assert db_manager.load_entry_by_id(id) == "entry"
        mock_loader.assert_called_once_with(model, id)

    @pytest.mark.parametrize(
        ("database_schema", "model"),
        [("measurements", Measurement), ("autocal", AutocalMeasurement), ("qaas", QaaS_Experiment)],
    )
    def test_load_entry_by_id_filters_by_primary_key(self, db_manager: DatabaseManager, database_schema, model):
        db_manager.database_schema = database_schema
        entries = [_entry(model, 123), _entry(model, 456)]
        db_manager._mock_session.query.return_value.filter.return_value.all.return_value = entries

        assert db_manager.load_entry_by_id([123, 456]) == entries

        db_manager._mock_session.query.assert_called_once_with(model)
        (condition,) = db_manager._mock_session.query.return_value.filter.call_args.args
        assert condition.compare(model.__mapper__.primary_key[0].in_([123, 456]))

    @pytest.mark.parametrize(
        ("database_schema", "model"),
        [("measurements", Measurement), ("autocal", AutocalMeasurement), ("qaas", QaaS_Experiment)],
    )
    def test_load_entry_by_id_missing_id_raises_index_error(self, db_manager: DatabaseManager, database_schema, model):
        db_manager.database_schema = database_schema
        db_manager._mock_session.query.return_value.filter.return_value.all.return_value = []

        with pytest.raises(IndexError, match=rf"{model.__name__} entry \[123\] does not exist."):
            db_manager.load_entry_by_id(123)

    def test_load_by_id_list_with_missing_ids_raises_index_error(self, db_manager: DatabaseManager):
        db_manager._mock_session.query.return_value.filter.return_value.all.return_value = [_entry(Measurement, 123)]

        with pytest.raises(IndexError, match=r"Measurement entry \[456, 789\] does not exist."):
            db_manager.load_by_id([123, 456, 789])

    @pytest.mark.parametrize(
        ("database_schema", "model"),
        [("measurements", Measurement), ("autocal", AutocalMeasurement), ("qaas", QaaS_Experiment)],
    )
    def test_load_entry_by_id_list_of_one_returns_list(self, db_manager: DatabaseManager, database_schema, model):
        db_manager.database_schema = database_schema
        entry = _entry(model, 123)
        db_manager._mock_session.query.return_value.filter.return_value.all.return_value = [entry]

        with patch("os.path.isfile", return_value=False):
            result = db_manager.load_entry_by_id([123])

        assert result == [entry]
        assert entry.result_path == "/shared_test/results/file.h5"

    @pytest.mark.parametrize(
        ("database_schema", "model"), [("measurements", Measurement), ("autocal", AutocalMeasurement)]
    )
    def test_add_fitting_does_not_store_rewritten_result_path(
        self, db_manager: DatabaseManager, database_schema, model
    ):
        db_manager.database_schema = database_schema
        loaded = model(measurement_id=123, result_path="/local_test/results/file.h5")
        persisted = model(measurement_id=123, result_path="/local_test/results/file.h5")
        db_manager._mock_session.query.return_value.filter.return_value.all.return_value = [loaded]
        db_manager._mock_session.query.return_value.where.return_value.one_or_none.return_value = persisted

        with patch("os.path.isfile", return_value=False):
            result = db_manager.add_fitting(123, path="/test/fit.h5")

        assert loaded.result_path == "/shared_test/results/file.h5"
        assert result is persisted
        assert result.result_path == "/local_test/results/file.h5"
        assert result.fitting_path == "/test/fit.h5"

    def test_add_fitting_qaas_raises_error(self, db_manager: DatabaseManager):
        db_manager.database_schema = "qaas"
        with pytest.raises(ValueError, match="cannot be stored in the 'qaas' database schema"):
            db_manager.add_fitting(123, path="/test/fit.h5")

    def test_load_sequence_by_id(self, db_manager: DatabaseManager):
        db_manager.base_path_local = "/local_test/results"
        db_manager.base_path_share = "/shared_test/results"

        mock_measurement = MagicMock(spec=Measurement)
        mock_measurement.result_path = "/local_test/results/file.h5"
        mock_measurement.sequence_id = [123, 124]

        db_manager._mock_session.query.return_value.where.return_value.order_by.return_value.all.return_value = [
            mock_measurement
        ]

        with patch("os.path.isfile", return_value=False):
            result = db_manager.load_sequence_by_id([123, 124])

        db_manager._mock_session.query.assert_called()
        db_manager._mock_session.query.return_value.where.return_value.order_by.assert_called_once_with(
            Measurement.measurement_id
        )
        assert result[0].result_path == "/shared_test/results/file.h5"

    def test_load_by_id_path_not_found(self, db_manager: DatabaseManager):
        # Setup a mock measurement
        mock_measurement = MagicMock(spec=Measurement)
        mock_measurement.result_path = "/local_test/results/file.h5"
        mock_measurement.measurement_id = 123
        db_manager._mock_session.query.return_value.filter.return_value.all.return_value = [mock_measurement]

        # Patch os.path.isfile to return False to simulate missing file
        with patch("os.path.isfile", return_value=False):
            db_manager.load_by_id(123)

    def test_load_calibration_by_id(self, db_manager: DatabaseManager):
        db_manager.database_schema = "autocal"
        mock_measurement = MagicMock(spec=AutocalMeasurement)
        mock_measurement.result_path = "/local_test/results/file.h5"
        mock_measurement.measurement_id = 123

        db_manager._mock_session.query.return_value.filter.return_value.all.return_value = [mock_measurement]

        with patch("os.path.isfile", return_value=False):
            result = db_manager.load_calibration_by_id(123)

        db_manager._mock_session.query.assert_called_once_with(AutocalMeasurement)
        assert result.result_path == "/shared_test/results/file.h5"

    def test_load_calibration_by_id_path_not_found(self, db_manager: DatabaseManager):
        db_manager.database_schema = "autocal"
        # Setup a mock measurement
        mock_measurement = MagicMock(spec=AutocalMeasurement)
        mock_measurement.result_path = "/local_test/results/file.h5"
        mock_measurement.measurement_id = 123
        db_manager._mock_session.query.return_value.filter.return_value.all.return_value = [mock_measurement]

        # Patch os.path.isfile to return False to simulate missing file
        with patch("os.path.isfile", return_value=False):
            db_manager.load_calibration_by_id(123)

    def test_load_experiment_by_id(self, db_manager: DatabaseManager):
        db_manager.database_schema = "qaas"
        mock_measurement = MagicMock(spec=QaaS_Experiment)
        mock_measurement.result_path = "/local_test/results/file.h5"
        mock_measurement.experiment_id = 123

        db_manager._mock_session.query.return_value.filter.return_value.all.return_value = [mock_measurement]

        with patch("os.path.isfile", return_value=False):
            result = db_manager.load_experiment_by_id(123)

        db_manager._mock_session.query.assert_called_once_with(QaaS_Experiment)
        assert result.result_path == "/shared_test/results/file.h5"

    def test_load_experiment_by_id_path_not_found(self, db_manager: DatabaseManager):
        db_manager.database_schema = "qaas"
        # Setup a mock measurement
        mock_measurement = MagicMock(spec=QaaS_Experiment)
        mock_measurement.result_path = "/local_test/results/file.h5"
        mock_measurement.experiment_id = 123
        db_manager._mock_session.query.return_value.filter.return_value.all.return_value = [mock_measurement]

        # Patch os.path.isfile to return False to simulate missing file
        with patch("os.path.isfile", return_value=False):
            db_manager.load_experiment_by_id(123)

    @patch("qililab.result.database.database_manager.read_sql")
    def test_tail(self, mock_read_sql, db_manager: DatabaseManager):
        db_manager.current_sample = "sampleA"

        # Capture the mocked session, which `tail` enters as a context manager
        mock_session = db_manager.session()
        mock_session.__enter__.return_value = mock_session
        query_mock = MagicMock()
        query_mock.filter.return_value = query_mock
        query_mock.order_by.return_value = query_mock
        query_mock.limit.return_value = query_mock
        query_mock.all.return_value = ["result1", "result2"]
        mock_session.query.return_value = query_mock

        # Call the method
        result = db_manager.tail(exp_name="test", since_id=1)

        # Assertions
        mock_session.query.assert_called_with(Measurement)
        query_mock.filter.assert_called()
        query_mock.order_by.assert_called()
        query_mock.all.assert_called()
        assert result == ["result1", "result2"]
        # The session is always closed, so the read transaction cannot be left idle in transaction.
        mock_session.__exit__.assert_called()

        query_mock.with_entities.return_value.all.return_value = [(1, "light result")]
        assert db_manager.tail(light_read=True) == [(1, "light result")]

        df_mock = MagicMock()
        mock_read_sql.return_value = df_mock

        # Pandas output path
        result_pandas = db_manager.tail(order_limit=None, pandas_output=True, light_read=True)

        # Assertions
        # same mock
        query_mock.order_by.assert_called()
        query_mock.with_entities.assert_called()
        mock_read_sql.assert_called_once_with(
            query_mock.with_entities.return_value.statement, con=mock_session.connection.return_value
        )
        assert result_pandas == df_mock
        assert db_manager.tail(pandas_output=True, light_read=False) is df_mock

    @patch("qililab.result.database.database_manager.read_sql")
    def test_head(self, mock_read_sql, db_manager: DatabaseManager):
        db_manager.current_sample = "sampleA"

        # Capture the mocked session, which `head` enters as a context manager
        mock_session = db_manager.session()
        mock_session.__enter__.return_value = mock_session
        query_mock = MagicMock()
        query_mock.filter.return_value = query_mock
        query_mock.order_by.return_value = query_mock
        query_mock.limit.return_value = query_mock
        query_mock.all.return_value = ["result1", "result2"]
        mock_session.query.return_value = query_mock

        # Call the method
        result = db_manager.head(exp_name="test", before_id=10)

        # Assertions
        mock_session.query.assert_called_with(Measurement)
        query_mock.filter.assert_called()
        query_mock.order_by.assert_called()
        query_mock.all.assert_called()
        assert result == ["result1", "result2"]
        # The session is always closed, so the read transaction cannot be left idle in transaction.
        mock_session.__exit__.assert_called()

        query_mock.with_entities.return_value.all.return_value = [(1, "light result")]
        assert db_manager.head(light_read=True) == [(1, "light result")]

        df_mock = MagicMock()
        mock_read_sql.return_value = df_mock

        # Pandas output path
        result_pandas = db_manager.head(order_limit=None, pandas_output=True, light_read=True)

        # Assertions
        # same mock
        assert query_mock.order_by.called
        mock_read_sql.assert_called_once_with(
            query_mock.with_entities.return_value.statement, con=mock_session.connection.return_value
        )
        assert result_pandas == df_mock
        assert db_manager.head(pandas_output=True, light_read=False) is df_mock

    def test_get_qprogram(self, db_manager: DatabaseManager):
        """Test get qprogram function from the database manager"""
        mock_session = db_manager.session()
        mock_session.__enter__.return_value = mock_session

        with patch("os.path.isfile", return_value=False):
            qprogram = db_manager.get_qprogram(123)

        assert qprogram == mock_session.query(Measurement.qprogram).filter(Measurement.measurement_id == 123).scalar()

    def test_get_platform(self, db_manager: DatabaseManager):
        """Test get platform function from the database manager"""
        mock_session = db_manager.session()
        mock_session.__enter__.return_value = mock_session

        with patch("os.path.isfile", return_value=False):
            platform = db_manager.get_platform(123)

        assert platform == mock_session.query(Measurement.platform).filter(Measurement.measurement_id == 123).scalar()

    def test_get_calibration(self, db_manager: DatabaseManager):
        """Test get qprogram function from the database manager"""
        mock_session = db_manager.session()
        mock_session.__enter__.return_value = mock_session

        with patch("os.path.isfile", return_value=False):
            qprogram = db_manager.get_calibration(123)

        assert (
            qprogram == mock_session.query(Measurement.calibration).filter(Measurement.measurement_id == 123).scalar()
        )

    def test_get_debug(self, db_manager: DatabaseManager):
        """Test get qprogram function from the database manager"""
        mock_session = db_manager.session()
        mock_session.__enter__.return_value = mock_session

        with patch("os.path.isfile", return_value=False):
            qprogram = db_manager.get_debug(123)

        assert qprogram == mock_session.query(Measurement.debug_file).filter(Measurement.measurement_id == 123).scalar()

    def test_dc_offsets(self, db_manager: DatabaseManager):
        """Test get qprogram function from the database manager"""
        mock_session = db_manager.session()
        mock_session.__enter__.return_value = mock_session

        with patch("os.path.isfile", return_value=False):
            qprogram = db_manager.get_dc_offsets(123)

        assert qprogram == mock_session.query(Measurement.dc_offsets).filter(Measurement.measurement_id == 123).scalar()

    @pytest.mark.parametrize(
        ("qubit_idx", "expected_qbit_idx", "expected_target"),
        [(0, "0", ["0"]), ("1", "1", ["1"]), (None, None, None)],
    )
    @patch("qililab.result.database.database_manager.os.makedirs")
    @patch("qililab.result.database.database_manager.dt")
    def test_add_autocal_measurement(
        self,
        mock_datetime,
        mock_makedirs,
        db_manager_autocal: DatabaseManager,
        qubit_idx,
        expected_qbit_idx,
        expected_target,
    ):
        # Setup
        mock_calibration_id = MagicMock()
        mock_query = MagicMock()
        mock_order_by = MagicMock()
        mock_calibration_id.calibration_id = 1
        mock_calibration_id.sample_name = "sampleA"
        mock_calibration_id.cooldown = "cdX"
        mock_order_by.first.return_value = mock_calibration_id
        mock_query.order_by.return_value = mock_order_by
        db_manager_autocal._mock_session.query.return_value = mock_query

        fixed_time = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_time
        # fallback
        mock_datetime.datetime.strftime = datetime.datetime.strftime

        calibration = Calibration()
        # Act
        measurement = db_manager_autocal.add_autocal_measurement(
            experiment_name="exp1", qubit_idx=qubit_idx, calibration=calibration
        )

        # Assert
        expected_folder = os.path.join(
            "/shared_test/", "measurement_folder", "sampleA", "cdX", "2023-01-01", "12_00_00_000000"
        )
        assert measurement.result_path == os.path.join(expected_folder, "exp1.h5")
        assert measurement.fitting_path is None
        # int indexes are stored as str, so target matches Measurement.target
        assert measurement.qbit_idx == expected_qbit_idx
        assert measurement.target == expected_target
        db_manager_autocal._mock_session.add.assert_called_once()
        db_manager_autocal._mock_session.commit.assert_called_once()
        mock_makedirs.assert_called_once_with(expected_folder, exist_ok=True)

        db_manager_autocal.database_schema = "measurements"
        with pytest.raises(ValueError, match="needs a DatabaseManager with database_schema"):
            db_manager_autocal.add_autocal_measurement(experiment_name="exp1", qubit_idx=0, calibration=calibration)

    @patch("qililab.result.database.database_manager.os.makedirs")
    @patch("qililab.result.database.database_manager.dt")
    def test_add_autocal_measurement_raises_exception(
        self, mock_datetime, mock_makedirs, db_manager_autocal: DatabaseManager
    ):

        fixed_time = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_time
        # fallback
        mock_datetime.datetime.strftime = datetime.datetime.strftime

        mock_session = MagicMock()
        mock_session.__enter__.return_value = mock_session
        mock_session.commit.side_effect = Exception("DB error")

        calibration = Calibration()
        calibration.parameters = {"sample_name": "sampleA", "cooldown": "cdX"}

        db_manager_autocal.session = MagicMock(return_value=mock_session)

        with pytest.raises(Exception, match="DB error"):
            _ = db_manager_autocal.add_autocal_measurement(experiment_name="exp1", qubit_idx=0, calibration=calibration)

        mock_session.rollback.assert_called_once()

    @patch("qililab.result.database.database_manager.os.makedirs")
    def test_update_platform(self, mock_makedirs, db_manager_autocal: DatabaseManager):

        # Setup
        mock_query = MagicMock()
        mock_order_by = MagicMock()
        mock_order_by.first.calibration_id.return_value = 1
        mock_query.order_by.return_value = mock_order_by
        db_manager_autocal._mock_session.query.return_value = mock_query

        calibration = Calibration()
        calibration.parameters = {"sample_name": "sampleA", "cooldown": "cdX"}
        # Act
        db_manager_autocal.add_autocal_measurement(experiment_name="exp1", qubit_idx=0, calibration=calibration)

        mock_platform = build_platform(runcard=copy.deepcopy(Galadriel.runcard))

        db_manager_autocal.update_platform(mock_platform)

        assert db_manager_autocal.calibration_measurement.platform_after == mock_platform.to_dict()
        db_manager_autocal._mock_session.add.assert_called_once()
        db_manager_autocal._mock_session.commit.assert_called()

    @patch("qililab.result.database.database_manager.dt")
    def test_add_experiment(self, mock_datetime, db_manager: DatabaseManager):
        fixed_time = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_time
        # fallback
        mock_datetime.datetime.strftime = datetime.datetime.strftime

        expected_path = "/shared_test/measurement_folder/sampleA/cdX/2023-01-01/12_00_00/exp1.h5"

        with pytest.raises(ValueError, match="needs a DatabaseManager with database_schema"):
            measurement = db_manager.add_experiment(
                job_id=1,
                experiment_name="exp1",
                result_path=expected_path,
                sample_name="sample_test",
                cooldown="cd_test",
            )

        db_manager.database_schema = "qaas"
        measurement = db_manager.add_experiment(
            job_id=1, experiment_name="exp1", result_path=expected_path, sample_name="sample_test", cooldown="cd_test"
        )

        assert measurement.result_path == expected_path
        db_manager._mock_session.add.assert_called_once()
        db_manager._mock_session.commit.assert_called_once()

    @patch("qililab.result.database.database_manager.dt")
    def test_add_experiment_raises_exception(self, mock_datetime, db_manager: DatabaseManager):
        db_manager.database_schema = "qaas"
        fixed_time = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_time
        # fallback
        mock_datetime.datetime.strftime = datetime.datetime.strftime

        mock_session = MagicMock()
        mock_session.__enter__.return_value = mock_session
        mock_session.commit.side_effect = Exception("DB error")

        db_manager.session = MagicMock(return_value=mock_session)

        expected_path = "/shared_test/measurement_folder/sampleA/cdX/2023-01-01/12_00_00/exp1.h5"

        with pytest.raises(Exception, match="DB error"):
            _ = db_manager.add_experiment(
                job_id=1,
                experiment_name="exp1",
                result_path=expected_path,
                sample_name="sample_test",
                cooldown="cd_test",
            )

        mock_session.rollback.assert_called_once()

    @patch("qililab.result.database.database_manager.os.makedirs")
    @patch("qililab.result.database.database_manager.dt")
    def test_add_measurement(self, mock_datetime, mock_makedirs, db_manager: DatabaseManager):
        # Setup
        db_manager.current_sample = "sampleA"
        db_manager.current_cd = "cdX"

        fixed_time = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_time
        # fallback
        mock_datetime.datetime.strftime = datetime.datetime.strftime

        # Act
        measurement = db_manager.add_measurement("exp1", experiment_completed=True)

        # Assert
        expected_folder = os.path.join(
            "/shared_test/", "measurement_folder", "sampleA", "cdX", "2023-01-01", "12_00_00_000000"
        )
        assert measurement.result_path == os.path.join(expected_folder, "exp1.h5")
        db_manager._mock_session.add.assert_called_once()
        db_manager._mock_session.commit.assert_called_once()
        mock_makedirs.assert_called_once_with(expected_folder, exist_ok=True)

    @patch("qililab.result.database.database_manager.os.makedirs")
    @patch("qililab.result.database.database_manager.dt")
    def test_add_measurement_bus_mapping(self, mock_datetime, mock_makedirs, db_manager: DatabaseManager):
        # Setup
        db_manager.current_sample = "sampleA"
        db_manager.current_cd = "cdX"

        fixed_time = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_time
        # fallback
        mock_datetime.datetime.strftime = datetime.datetime.strftime

        bus_map = {"readout": "resonator"}
        # Act
        measurement = db_manager.add_measurement("exp1", experiment_completed=True, bus_mapping=bus_map)

        # Assert
        expected_folder = os.path.join(
            "/shared_test/", "measurement_folder", "sampleA", "cdX", "2023-01-01", "12_00_00_000000"
        )
        assert measurement.result_path == os.path.join(expected_folder, "exp1.h5")
        assert measurement.bus_mapping == bus_map
        db_manager._mock_session.add.assert_called_once()
        db_manager._mock_session.commit.assert_called_once()
        mock_makedirs.assert_called_once_with(expected_folder, exist_ok=True)

    @patch("qililab.result.database.database_manager.os.makedirs")
    @patch("qililab.result.database.database_manager.dt")
    def test_add_measurement_flux_offsets(self, mock_datetime, mock_makedirs, db_manager: DatabaseManager):
        # Setup
        db_manager.current_sample = "sampleA"
        db_manager.current_cd = "cdX"

        fixed_time = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_time
        # fallback
        mock_datetime.datetime.strftime = datetime.datetime.strftime

        flux_offsets = {"flux_q0": 0.15, "flux_q1": 0.25}
        # Act
        measurement = db_manager.add_measurement("exp1", experiment_completed=True, flux_offsets=flux_offsets)

        # Assert
        assert measurement.flux_offsets == flux_offsets
        db_manager._mock_session.add.assert_called_once()
        db_manager._mock_session.commit.assert_called_once()

    def test_add_measurement_raises_exception_no_sample(self, db_manager: DatabaseManager):
        # Set current_sample to None to simulate no sample set
        db_manager.current_sample = None

        with pytest.raises(Exception, match="Please set at least a sample using set_sample_and_cooldown(...)"):
            db_manager.add_measurement(experiment_name="exp1", experiment_completed=True)

    @patch("qililab.result.database.database_manager.os.makedirs")
    @patch("qililab.result.database.database_manager.dt")
    def test_add_measurement_raises_exception(self, mock_datetime, mock_makedirs, db_manager: DatabaseManager):
        db_manager.current_sample = "sampleA"
        db_manager.current_cd = "cdX"

        fixed_time = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_time
        # fallback
        mock_datetime.datetime.strftime = datetime.datetime.strftime

        mock_session = MagicMock()
        mock_session.__enter__.return_value = mock_session
        mock_session.commit.side_effect = Exception("DB error")

        db_manager.session = MagicMock(return_value=mock_session)

        with pytest.raises(Exception, match="DB error"):
            _ = db_manager.add_measurement("exp1", experiment_completed=True)

        mock_session.rollback.assert_called_once()

    @patch("qililab.result.database.database_manager.h5py.File")
    @patch("qililab.result.database.database_manager.os.makedirs")
    @patch("qililab.result.database.database_manager.os.path.isdir")
    @patch("qililab.result.database.database_manager.dt")
    def test_add_results(self, mock_datetime, mock_isdir, mock_makedirs, mock_h5py_file, db_manager: DatabaseManager):
        db_manager.current_sample = "sampleA"
        db_manager.current_cd = "cdX"

        # Simulate the directory does not exist
        mock_isdir.return_value = False

        # Simulate fixed time
        fixed_time = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_time
        mock_datetime.datetime.strftime = datetime.datetime.strftime

        # Setup HDF5 mock
        file_mock = MagicMock()
        group_mock = MagicMock()
        file_mock.create_group.return_value = group_mock
        mock_h5py_file.return_value = file_mock

        # Simulated data
        results = np.array([[1, 2], [3, 4]])
        loops = {"x": np.array([0, 1])}

        # Run the method
        db_manager.add_results("exp1", results, loops)

        # Assertions
        group_mock.create_dataset.assert_called_once_with(name="x", data=loops["x"])
        file_mock.create_dataset.assert_called_once_with("results", data=results)
        db_manager._mock_session.add.assert_called_once()
        db_manager._mock_session.commit.assert_called_once()
        # make sure directory was attempted to be created
        mock_makedirs.assert_called_once()

    def test_add_results_raises_exception_no_sample(self, db_manager: DatabaseManager):
        # Set current_sample to None to simulate no sample set
        db_manager.current_sample = None

        results = np.array([[1, 2], [3, 4]])
        loops = {"x": np.array([0, 1])}

        with pytest.raises(Exception, match="Please set at least a sample using set_sample_and_cooldown(...)"):
            db_manager.add_results(experiment_name="exp1", results=results, loops=loops)

    @patch("qililab.result.database.database_manager.h5py.File")
    @patch("qililab.result.database.database_manager.os.makedirs")
    @patch("qililab.result.database.database_manager.os.path.isdir")
    @patch("qililab.result.database.database_manager.dt")
    def test_add_results_raises_exception(
        self, mock_datetime, mock_isdir, mock_makedirs, mock_h5py_file, db_manager: DatabaseManager
    ):
        db_manager.current_sample = "sampleA"
        db_manager.current_cd = "cdX"

        # Simulate the directory does not exist
        mock_isdir.return_value = False

        # Simulate fixed time
        fixed_time = datetime.datetime(2023, 1, 1, 12, 0, 0)
        mock_datetime.datetime.now.return_value = fixed_time
        mock_datetime.datetime.strftime = datetime.datetime.strftime

        # Setup HDF5 mock
        file_mock = MagicMock()
        group_mock = MagicMock()
        file_mock.create_group.return_value = group_mock
        mock_h5py_file.return_value = file_mock

        # Simulated data
        results = np.array([[1, 2], [3, 4]])
        loops = {"x": np.array([0, 1])}

        mock_session = MagicMock()
        mock_session.__enter__.return_value = mock_session
        mock_session.commit.side_effect = Exception("DB error")

        db_manager.session = MagicMock(return_value=mock_session)

        with pytest.raises(Exception, match="DB error"):
            db_manager.add_results("exp1", results, loops)

        mock_session.rollback.assert_called_once()


@patch("qililab.result.database.database_manager.ConfigParser")
def test_load_config_success(mock_config_parser):
    mock_parser = MagicMock()
    mock_parser.has_section.return_value = True
    mock_parser.items.return_value = [("host", "localhost"), ("database", "testdb")]
    mock_config_parser.return_value = mock_parser

    result = _load_config(filename="fakefile.ini", section="postgresql")

    assert result == {"host": "localhost", "database": "testdb"}
    mock_parser.read.assert_called_once_with("fakefile.ini")
    mock_parser.has_section.assert_called_once_with("postgresql")


@patch("qililab.result.database.database_manager.ConfigParser")
def test_load_config_missing_section(mock_config_parser):
    mock_parser = MagicMock()
    mock_parser.has_section.return_value = False
    mock_config_parser.return_value = mock_parser

    with pytest.raises(Exception, match="Section section not found in the failfile.ini file"):
        _load_config(filename="failfile.ini", section="section")


@patch("qililab.result.database.database_manager.DatabaseManager")
def test_get_db_manager(mock_db_manager):
    filename = os.path.expanduser("~/database.ini")
    get_db_manager()
    mock_db_manager.assert_called_once_with(filename, "postgresql", database_schema=None)


@patch("qililab.result.database.database_manager.DatabaseManager")
def test_get_db_manager_passes_database_schema(mock_db_manager):
    filename = os.path.expanduser("~/database.ini")
    get_db_manager(database_schema="autocal")
    mock_db_manager.assert_called_once_with(filename, "postgresql", database_schema="autocal")


@pytest.mark.parametrize("password, decoded_password", [("password", "password"), ("p%40ss%2Fword", "p@ss/word")])
def test_get_engine_uses_shipped_postgresql_driver(password, decoded_password):
    engine = get_engine("user", password, "localhost", "5432", "mydb")
    try:
        assert engine.url.drivername == "postgresql+psycopg2"
        assert engine.dialect.dbapi.__name__ == "psycopg2"
        assert engine.url.username == "user"
        assert engine.url.password == decoded_password
        assert engine.url.host == "localhost"
        assert engine.url.port == 5432
        assert engine.url.database == "mydb"
    finally:
        engine.dispose()


@patch("qililab.result.database.database_manager.create_engine")
def test_get_engine(mock_create_engine):
    user = "user"
    passwd = "password"
    host = "localhost"
    port = "5432"
    database = "mydb"
    expected_url = f"postgresql+psycopg2://{user}:{passwd}@{host}:{port}/{database}"

    get_engine(user, passwd, host, port, database)
    mock_create_engine.assert_called_once_with(
        expected_url,
        pool_pre_ping=True,
        pool_recycle=1800,
        connect_args={"connect_timeout": 10, "application_name": "qililab"},
    )


@patch("qililab.result.database.database_manager.create_engine")
def test_get_engine_overrides_defaults(mock_create_engine):
    get_engine("user", "password", "localhost", "5432", "mydb", pool_pre_ping=False, pool_size=1)

    _, kwargs = mock_create_engine.call_args
    assert kwargs["pool_pre_ping"] is False
    assert kwargs["pool_size"] == 1
    assert kwargs["pool_recycle"] == 1800


@patch("qililab.result.database.database_manager.get_db_manager")
def test_independent_load_by_id(mock_get_db_manager):
    mock_db = MagicMock()
    mock_get_db_manager.return_value = mock_db

    test_id = 1
    load_by_id(test_id)

    mock_get_db_manager.assert_called_once()
    mock_db.load_by_id.assert_called_once_with(test_id)
    # The manager owns an engine nothing else can dispose of, so it must be closed before returning.
    mock_db.close.assert_called_once_with()


@patch("qililab.result.database.database_manager.get_db_manager")
def test_independent_load_by_id_closes_manager_on_error(mock_get_db_manager):
    mock_db = MagicMock()
    mock_db.load_by_id.side_effect = IndexError("Measurement entry [1] does not exist.")
    mock_get_db_manager.return_value = mock_db

    with pytest.raises(IndexError):
        load_by_id(1)

    mock_db.close.assert_called_once_with()


def test_database_manager_close_disposes_engine(db_manager: DatabaseManager):
    db_manager.close()

    db_manager.engine.dispose.assert_called_once_with()


def test_database_manager_context_manager_closes(db_manager: DatabaseManager):
    with db_manager as entered:
        assert entered is db_manager
        db_manager.engine.dispose.assert_not_called()

    db_manager.engine.dispose.assert_called_once_with()


class TestDeprecated:
    """Deprecated methods, remove together with them."""

    @patch("qililab.result.database.database_measurements.load_results")
    def test_load_old_h5(self, mock_load_results, measurement):
        with pytest.warns(FutureWarning, match="`load_old_h5` is deprecated"):
            measurement.load_old_h5()
        mock_load_results.assert_called_once_with(measurement.result_path)

    @pytest.mark.parametrize(
        ("method", "kwargs", "schema", "private"),
        [
            ("add_calibration_fitting", {"parameters": {"a": 1.0}}, "autocal", "_add_autocal_fitting"),
        ],
    )
    def test_deprecated_loaders_warn(self, db_manager: DatabaseManager, method, kwargs, schema, private):
        db_manager.database_schema = schema
        method_to_call = getattr(db_manager, method)
        with patch.object(db_manager, private, return_value="entry") as mock_private:
            with pytest.warns(FutureWarning, match=f"`{method}` is deprecated"):
                result = method_to_call(123, **kwargs)
        assert result == "entry"
        mock_private.assert_called_once()

    @pytest.mark.parametrize(
        ("method", "kwargs", "private"),
        [
            ("add_calibration_fitting", {"parameters": {"a": 1.0}}, "_add_autocal_fitting"),
        ],
    )
    def test_deprecated_loaders_raise_error_on_other_schema(self, db_manager: DatabaseManager, method, kwargs, private):
        # fixture manager uses the measurements schema
        method_to_call = getattr(db_manager, method)
        with patch.object(db_manager, private) as mock_private:
            with pytest.raises(ValueError, match=f"`{method}` needs a DatabaseManager"):
                method_to_call(123, **kwargs)
        mock_private.assert_not_called()

    def test_add_calibration_fitting(self, db_manager: DatabaseManager):
        db_manager.database_schema = "autocal"
        mock_measurement = MagicMock(spec=AutocalMeasurement)
        mock_measurement.add_fitting.return_value = mock_measurement

        with patch.object(db_manager, "_load_by_id", return_value=mock_measurement) as mock_load:
            with pytest.warns(FutureWarning):
                result = db_manager.add_calibration_fitting(123, path="/test/fit.h5", parameters={"a": 1.0})

        mock_load.assert_called_once_with(AutocalMeasurement, 123)
        mock_measurement.add_fitting.assert_called_once_with(db_manager, "/test/fit.h5", {"a": 1.0})
        assert result == mock_measurement

    def test_add_calibration_fitting_without_path(self, db_manager: DatabaseManager):
        db_manager.database_schema = "autocal"
        mock_measurement = MagicMock(spec=AutocalMeasurement)
        mock_measurement.add_fitting.return_value = mock_measurement

        with patch.object(db_manager, "_load_by_id", return_value=mock_measurement) as mock_load:
            with pytest.warns(FutureWarning):
                result = db_manager.add_calibration_fitting(123, parameters={"a": 1.0})

        mock_load.assert_called_once_with(AutocalMeasurement, 123)
        mock_measurement.add_fitting.assert_called_once_with(db_manager, None, {"a": 1.0})
        assert result == mock_measurement

    def test_add_calibration_fitting_raises_exception_measurement_not_found(self, db_manager: DatabaseManager):
        db_manager.database_schema = "autocal"
        db_manager._mock_session.query.return_value.filter.return_value.all.return_value = []
        with (
            pytest.raises(IndexError, match=r"AutocalMeasurement entry \[123\] does not exist."),
            pytest.warns(FutureWarning),
        ):
            db_manager.add_calibration_fitting(123, path="/test/fit.h5")


# ---------- result_folder and result path layout (QHC-1716) ----------

EXPERIMENT = "two_tone__frequency_vs_flux_pulsed_dc"
DATA_FOLDER = "measurement_folder"
WARNING = "Data folder did not exist"
TIMESTAMP = r"\d{2}_\d{2}_\d{2}_\d{6}"
REQUIRED_CONFIG = {"user": "user", "passwd": "pass", "host": "host", "port": "5432", "database": "db"}
METHODS = ["add_measurement", "add_results", "add_autocal_measurement"]
SCHEMA = {"add_measurement": "measurements", "add_results": "measurements", "add_autocal_measurement": "autocal"}


def _mock_latest_calibration_run(session: MagicMock, row: CalibrationRun) -> None:
    session.query.return_value.order_by.return_value.first.return_value = row


def _build_manager(
    path_config: dict, database_schema: str, calibration_cooldown: str | None = "cdX"
) -> DatabaseManager:
    session = MagicMock()
    context = MagicMock()
    context.__enter__.return_value = session
    with (
        patch("qililab.result.database.database_manager._load_config", return_value=path_config),
        patch("qililab.result.database.database_manager.get_engine", return_value=MagicMock()),
        patch("qililab.result.database.database_manager.sessionmaker", return_value=lambda: context),
    ):
        manager = DatabaseManager("test_file.ini", "database", database_schema=database_schema)
    manager._mock_session = session
    if database_schema == "measurements":
        manager.current_sample = "sampleA"
        manager.current_cd = "cdX"
    else:
        row = CalibrationRun(
            date=datetime.datetime(2023, 1, 1, 12, 0, 0),
            calibration_tree={"tree": "test"},
            calibration_completed=False,
            sample_name="sampleA",
            cooldown=calibration_cooldown,
        )
        row.calibration_id = 7
        _mock_latest_calibration_run(session, row)
    return manager


def _add(manager: DatabaseManager, method: str, **kwargs):
    if method == "add_measurement":
        return manager.add_measurement(EXPERIMENT, False, **kwargs)
    if method == "add_results":
        return manager.add_results(EXPERIMENT, np.array([[1.0, 2.0], [3.0, 4.0]]), {"x": np.array([0, 1])}, **kwargs)
    kwargs.setdefault("qubit_idx", None)
    kwargs.setdefault("calibration", Calibration())
    return manager.add_autocal_measurement(EXPERIMENT, **kwargs)


def _start(measurement) -> datetime.datetime:
    assert isinstance(measurement.start_time, datetime.datetime)
    return measurement.start_time


def _timestamp(measurement) -> str:
    return _start(measurement).strftime("%H_%M_%S_%f")


def _base_layout_path(base: Path, sample: str, cooldown: str | None, measurement) -> Path:
    folder = base / DATA_FOLDER / sample
    if cooldown is not None:
        folder = folder / cooldown
    start = _start(measurement)
    return folder / start.strftime("%Y-%m-%d") / start.strftime("%H_%M_%S_%f") / f"{EXPERIMENT}.h5"


@pytest.fixture(name="path_config")
def fixture_path_config(tmp_path: Path) -> dict:
    return {
        **REQUIRED_CONFIG,
        "base_path_local": str(tmp_path / "local"),
        "base_path_shared": str(tmp_path / "shared"),
        "data_write_folder": DATA_FOLDER,
    }


@pytest.fixture(name="result_folder")
def fixture_result_folder(tmp_path: Path) -> str:
    return str(tmp_path / "results")


@pytest.fixture(name="path_db_manager")
def fixture_path_db_manager(path_config: dict) -> DatabaseManager:
    return _build_manager(path_config, "measurements")


@pytest.fixture(name="path_db_manager_autocal")
def fixture_path_db_manager_autocal(path_config: dict) -> DatabaseManager:
    return _build_manager(path_config, "autocal")


def _stream_array(path_db_manager: DatabaseManager, **kwargs) -> StreamArray:
    qprogram = QProgram()
    qprogram.play("feedline_input_output_bus", Square(1.0, 100))
    qprogram.wait("feedline_input_output_bus", 100)
    return StreamArray(
        shape=(2, 1),
        loops={"amp": np.arange(2)},
        experiment_name=EXPERIMENT,
        db_manager=path_db_manager,
        platform=build_platform(runcard=copy.deepcopy(Galadriel.runcard)),
        qprogram=qprogram,
        **kwargs,
    )


class TestResultFolderValidation:
    @pytest.mark.parametrize("relative", ["results", os.path.join("a", "b"), os.path.join(".", "results")])
    @pytest.mark.parametrize("method", METHODS)
    def test_relative_result_folder_raises_value_error(
        self, path_config: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, method: str, relative: str
    ):
        monkeypatch.chdir(tmp_path)
        manager = _build_manager(path_config, SCHEMA[method])
        with pytest.raises(ValueError, match="must be an absolute path"):
            _add(manager, method, result_folder=relative)

    @pytest.mark.parametrize("schema", ["measurements", "autocal"])
    def test_stream_array_relative_result_folder_raises_wrapped_value_error(
        self, path_config: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, schema: str
    ):
        monkeypatch.chdir(tmp_path)
        manager = _build_manager(path_config, schema)
        stream_array = _stream_array(manager, result_folder="results", calibration=Calibration())
        with pytest.raises(RuntimeError) as excinfo:
            with stream_array:
                pass
        assert isinstance(excinfo.value.__cause__, ValueError)
        assert "must be an absolute path" in str(excinfo.value.__cause__)


class TestWithResultFolder:
    @pytest.mark.parametrize(
        ("target", "secondary_source", "suffix"),
        [
            (None, None, ""),
            (["q0"], None, "-q0"),
            (["q0", "q1"], None, "-q0-q1"),
            (None, ["flux_q0_z"], "-flux_q0_z"),
            (["q0"], ["flux_q0_z"], "-q0-flux_q0_z"),
            (["q0", "q1"], ["c0", "c1"], "-q0-q1-c0-c1"),
        ],
    )
    def test_add_measurement_filename(
        self, path_db_manager: DatabaseManager, result_folder: str, target, secondary_source, suffix: str
    ):
        measurement = path_db_manager.add_measurement(
            EXPERIMENT, False, target=target, secondary_source=secondary_source, result_folder=result_folder
        )
        expected = Path(result_folder) / f"{EXPERIMENT}{suffix}-{_timestamp(measurement)}.h5"
        assert Path(measurement.result_path) == expected
        assert os.path.isdir(result_folder)

    @pytest.mark.parametrize(
        ("qubit_idx", "secondary_idx", "suffix"),
        [
            (None, None, ""),
            (0, None, "-0"),
            ("q0", None, "-q0"),
            ("q0", "flux_q0_z", "-q0-flux_q0_z"),
            ("q0", ["c0", "c1"], "-q0-c0-c1"),
            (None, ["flux_q0_z"], "-flux_q0_z"),
        ],
    )
    def test_add_autocal_measurement_filename(
        self, path_db_manager_autocal: DatabaseManager, result_folder: str, qubit_idx, secondary_idx, suffix: str
    ):
        measurement = path_db_manager_autocal.add_autocal_measurement(
            EXPERIMENT,
            qubit_idx=qubit_idx,
            calibration=Calibration(),
            secondary_idx=secondary_idx,
            result_folder=result_folder,
        )
        expected = Path(result_folder) / f"{EXPERIMENT}{suffix}-{_timestamp(measurement)}.h5"
        assert Path(measurement.result_path) == expected
        assert measurement.fitting_path is None
        assert os.path.isdir(result_folder)

    def test_add_results_filename_and_file_written(self, path_db_manager: DatabaseManager, result_folder: str):
        measurement = _add(path_db_manager, "add_results", result_folder=result_folder)
        expected = Path(result_folder) / f"{EXPERIMENT}-{_timestamp(measurement)}.h5"
        assert Path(measurement.result_path) == expected
        assert expected.is_file()

    @pytest.mark.parametrize("method", METHODS)
    def test_result_folder_used_as_given_ignoring_base_paths(self, path_config: dict, result_folder: str, method: str):
        manager = _build_manager(path_config, SCHEMA[method])
        measurement = _add(manager, method, result_folder=result_folder)
        assert Path(measurement.result_path).parent == Path(result_folder)
        assert not os.path.exists(os.path.join(path_config["base_path_local"], DATA_FOLDER))
        assert not os.path.exists(os.path.join(path_config["base_path_shared"], DATA_FOLDER))

    @pytest.mark.parametrize("method", METHODS)
    def test_result_folder_does_not_need_base_path_keys(self, result_folder: str, method: str):
        manager = _build_manager(dict(REQUIRED_CONFIG), SCHEMA[method])
        measurement = _add(manager, method, result_folder=result_folder)
        assert Path(measurement.result_path).parent == Path(result_folder)

    def test_autocal_ignores_calibration_data_folder(
        self, path_db_manager_autocal: DatabaseManager, result_folder: str, tmp_path: Path
    ):
        calibration = Calibration()
        calibration.parameters = {"data_folder": str(tmp_path / "elsewhere")}
        measurement = _add(
            path_db_manager_autocal, "add_autocal_measurement", calibration=calibration, result_folder=result_folder
        )
        assert Path(measurement.result_path).parent == Path(result_folder)
        assert not (tmp_path / "elsewhere").exists()


class TestWithoutResultFolder:
    @pytest.mark.parametrize(
        ("kwargs", "current_cd", "sample", "cooldown"),
        [
            ({}, "cdX", "sampleA", "cdX"),
            ({"sample_name": "sampleB", "cooldown": "cdY"}, "cdX", "sampleB", "cdY"),
            ({"sample_name": "sampleB"}, "cdX", "sampleB", "cdX"),
            ({"cooldown": "cdY"}, "cdX", "sampleA", "cdY"),
            ({}, None, "sampleA", None),
            ({"sample_name": "sampleB"}, None, "sampleB", None),
        ],
    )
    @pytest.mark.parametrize("local_exists", [True, False], ids=["local", "shared"])
    @pytest.mark.parametrize("method", ["add_measurement", "add_results"])
    def test_measurements_layout(
        self,
        path_db_manager: DatabaseManager,
        path_config: dict,
        method: str,
        local_exists: bool,
        kwargs: dict,
        current_cd,
        sample: str,
        cooldown,
    ):
        if local_exists:
            os.makedirs(os.path.join(path_config["base_path_local"], DATA_FOLDER))
        path_db_manager.current_cd = current_cd
        measurement = _add(path_db_manager, method, **kwargs)
        base = Path(path_config["base_path_local"] if local_exists else path_config["base_path_shared"])
        assert Path(measurement.result_path) == _base_layout_path(base, sample, cooldown, measurement)
        assert "None" not in Path(measurement.result_path).parts
        assert Path(measurement.result_path).parent.is_dir()

    def test_add_measurement_target_not_in_filename(self, path_db_manager: DatabaseManager, path_config: dict):
        measurement = path_db_manager.add_measurement(EXPERIMENT, False, target=["q0"], secondary_source=["flux_q0_z"])
        base = Path(path_config["base_path_shared"])
        assert Path(measurement.result_path) == _base_layout_path(base, "sampleA", "cdX", measurement)

    def test_add_results_writes_file(self, path_db_manager: DatabaseManager):
        measurement = _add(path_db_manager, "add_results")
        assert Path(measurement.result_path).is_file()

    @pytest.mark.parametrize("with_data_folder", [False, True], ids=["no_data_folder", "data_folder"])
    @pytest.mark.parametrize("cooldown", ["cdX", None])
    @pytest.mark.parametrize("local_exists", [True, False], ids=["local", "shared"])
    def test_autocal_layout(
        self, path_config: dict, tmp_path: Path, local_exists: bool, cooldown, with_data_folder: bool
    ):
        if local_exists:
            os.makedirs(os.path.join(path_config["base_path_local"], DATA_FOLDER))
        manager = _build_manager(path_config, "autocal", calibration_cooldown=cooldown)
        calibration = Calibration()
        if with_data_folder:
            calibration.parameters = {"data_folder": str(tmp_path / "elsewhere")}
        measurement = _add(
            manager, "add_autocal_measurement", qubit_idx="q0", secondary_idx="flux_q0_z", calibration=calibration
        )
        base = Path(path_config["base_path_local"] if local_exists else path_config["base_path_shared"])
        assert Path(measurement.result_path) == _base_layout_path(base, "sampleA", cooldown, measurement)
        assert "None" not in Path(measurement.result_path).parts
        assert measurement.fitting_path is None
        assert not (tmp_path / "elsewhere").exists()

    @pytest.mark.parametrize(
        "base_paths",
        [{}, {"base_path_local": "", "base_path_shared": "", "data_write_folder": "/data/"}],
        ids=["missing", "empty"],
    )
    @pytest.mark.parametrize("method", METHODS)
    def test_missing_base_path_keys_raises_on_add(self, method: str, base_paths: dict):
        manager = _build_manager({**REQUIRED_CONFIG, **base_paths}, SCHEMA[method])
        with pytest.raises(ValueError, match="has no `base_path_local`"):
            _add(manager, method)

    @pytest.mark.parametrize(
        ("empty_key", "used_key"),
        [("base_path_local", "base_path_shared"), ("base_path_shared", "base_path_local")],
    )
    @pytest.mark.parametrize("method", METHODS)
    def test_empty_base_path_uses_the_other_one(self, path_config: dict, method: str, empty_key: str, used_key: str):
        manager = _build_manager({**path_config, empty_key: ""}, SCHEMA[method])
        measurement = _add(manager, method)
        base = Path(path_config[used_key])
        assert Path(measurement.result_path) == _base_layout_path(base, "sampleA", "cdX", measurement)


class TestDataFolderWarning:
    @pytest.mark.parametrize("method", METHODS)
    def test_warns_when_result_folder_is_created(self, path_config: dict, result_folder: str, method: str):
        manager = _build_manager(path_config, SCHEMA[method])
        with pytest.warns(UserWarning, match=WARNING):
            _add(manager, method, result_folder=result_folder)
        assert os.path.isdir(result_folder)

    @pytest.mark.parametrize("method", METHODS)
    def test_no_warning_when_result_folder_exists(self, path_config: dict, result_folder: str, method: str):
        os.makedirs(result_folder)
        (Path(result_folder) / "previous.h5").write_bytes(b"")
        manager = _build_manager(path_config, SCHEMA[method])
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter("always")
            _add(manager, method, result_folder=result_folder)
        assert not [w for w in record if WARNING in str(w.message)]
        assert (Path(result_folder) / "previous.h5").exists()

    @pytest.mark.parametrize("method", METHODS)
    def test_warns_when_base_layout_folder_is_created(self, path_config: dict, method: str):
        manager = _build_manager(path_config, SCHEMA[method])
        with pytest.warns(UserWarning, match=WARNING):
            measurement = _add(manager, method)
        assert Path(measurement.result_path).parent.is_dir()


class TestStreamArrayResultFolder:
    @pytest.mark.parametrize(
        ("schema", "kwargs", "suffix"),
        [
            ("measurements", {}, ""),
            ("measurements", {"qubit_idx": 0, "secondary_idx": ["flux_q0_z"]}, "-0-flux_q0_z"),
            ("measurements", {"qubit_idx": "q0", "secondary_idx": ["c0", "c1"]}, "-q0-c0-c1"),
            ("autocal", {}, ""),
            ("autocal", {"qubit_idx": 0, "secondary_idx": "flux_q0_z"}, "-0-flux_q0_z"),
            ("autocal", {"qubit_idx": "q0", "secondary_idx": ["c0", "c1"]}, "-q0-c0-c1"),
        ],
    )
    def test_file_written_in_result_folder(
        self, path_config: dict, result_folder: str, schema: str, kwargs: dict, suffix: str
    ):
        manager = _build_manager(path_config, schema)
        stream_array = _stream_array(manager, result_folder=result_folder, calibration=Calibration(), **kwargs)
        with stream_array:
            stream_array[0] = [1.0]
            stream_array[1] = [2.0]
        files = os.listdir(result_folder)
        assert len(files) == 1
        assert re.fullmatch(rf"{EXPERIMENT}{re.escape(suffix)}-{TIMESTAMP}\.h5", files[0])

    @pytest.mark.parametrize("schema", ["measurements", "autocal"])
    def test_without_result_folder_uses_base_layout(self, path_config: dict, schema: str):
        manager = _build_manager(path_config, schema)
        stream_array = _stream_array(manager, calibration=Calibration(), qubit_idx="q0")
        with stream_array:
            stream_array[0] = [1.0]
        written = list(Path(path_config["base_path_shared"], DATA_FOLDER).rglob("*.h5"))
        assert [p.name for p in written] == [f"{EXPERIMENT}.h5"]
        assert written[0].relative_to(Path(path_config["base_path_shared"], DATA_FOLDER)).parts[:2] == (
            "sampleA",
            "cdX",
        )
