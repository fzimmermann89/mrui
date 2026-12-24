import json
import os
import runpy
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import numpy as np
import pytest
import torch
from fastapi import HTTPException, UploadFile
from mr2.data import (
    IData,
    IHeader,
    KData,
    KHeader,
    KNoise,
    KTrajectory,
    SpatialDimension,
)
from mr2.data.AcqInfo import AcqIdx, AcqInfo
from mr2.data.IHeader import ImageIdx

from mrui.algorithms.images import IMAGES_BY_ID
from mrui.algorithms.low_rank import LowRankAlgorithm, LowRankParams
from mrui.algorithms.quantitative import (
    QuantitativeAlgorithm,
    QuantitativeParams,
    acquisition_times,
    match_signals,
)
from mrui.algorithms.signals import SIGNAL_MODELS, Grid, MOLLIParams, T2Params
from mrui.api import jobs, kspace, results
from mrui.api.algorithms import list_algorithms
from mrui.deps import get_huey
from mrui.job_status import JobStatus
from mrui.models import DownloadFormat
from mrui.reconstruction.base import AlgorithmParamsBase, ReconstructionContext
from mrui.reconstruction.clahe import clahe
from mrui.reconstruction.preprocessing import preprocess
from mrui.settings import Settings
from mrui.storage import delete_job, load_job


def test_algorithm_fields(tmp_path, monkeypatch):
    monkeypatch.setenv("MRUI_SCORE_QMRI_WEIGHTS", str(tmp_path / "missing.pt"))
    algorithms = {info.id: info for info in list_algorithms().algorithms}
    pnp = {field.key: field for field in algorithms["pnp_admm"].fields}
    assert pnp["denoiser"].enum == ["snraware"]
    assert pnp["post_denoiser"].enum == ["none", "snraware"]
    assert (
        "post_equalization"
        not in algorithms["quantitative"].default_params.model_dump()
    )
    fields = {field.key: field for field in algorithms["sense"].fields}
    assert fields["iterations"].minimum == 1
    assert fields["regularization"].type == "number"
    assert fields["trajectory_calculator"].enum == [
        "auto",
        "ismrmrd",
        "cartesian",
        "pypulseq",
    ]
    assert "iterations" not in {
        f.key for f in algorithms["direct_reconstruction"].fields
    }


def test_clahe_preserves_coil_ratios_and_limits_background_gain():
    data = torch.zeros(2, 1, 17, 23, dtype=torch.complex64)
    data[:, 0, 0, 0] = 1
    data[0, 0, 1, 1] = 0.001j
    data[1, 0, 1, 1] = -0.002
    torch.testing.assert_close(clahe(data, 8, 1), data)
    result = clahe(data, 8, 2)
    gain = (result[0, 0, 1, 1] / data[0, 0, 1, 1]).real
    assert 1 < gain <= 2.001
    torch.testing.assert_close(result[:, 0, 1, 1], data[:, 0, 1, 1] * gain)


def test_signal_form_defaults():
    mapping = next(
        info for info in list_algorithms().algorithms if info.id == "quantitative"
    )
    assert {field.key for field in mapping.grid_fields} == Grid.model_fields.keys()
    for info, cls in zip(mapping.signal_models, SIGNAL_MODELS, strict=True):
        defaults = {p.key: p.grid if p.fit else p.fixed for p in info.parameters}
        assert cls.model_validate({"model": info.model, **defaults}) == cls()
    molli = next(info for info in mapping.signal_models if info.model == "molli")
    t1, c = molli.parameters
    assert t1.fit and t1.fixed is not None
    assert not c.fit and c.grid is not None
    assert MOLLIParams(t1=t1.fixed, c=c.grid).grids == {"c": c.grid}


@pytest.fixture
def settings(tmp_path):
    return Settings(
        inputs_dir=str(tmp_path / "inputs"), results_dir=str(tmp_path / "results")
    )


@pytest.fixture
def measurement():
    matrix = SpatialDimension(z=1, y=16, x=16)
    fov = SpatialDimension(z=0.01, y=0.2, x=0.2)
    grid = torch.arange(-8, 8, dtype=torch.float32)
    return KData(
        header=KHeader(
            acq_info=AcqInfo(idx=AcqIdx(k1=torch.arange(16).view(1, 1, 1, 16, 1))),
            recon_matrix=matrix,
            encoding_matrix=matrix,
            recon_fov=fov,
            encoding_fov=fov,
        ),
        data=torch.randn(1, 2, 1, 16, 16, dtype=torch.complex64),
        traj=KTrajectory(
            kz=torch.zeros(1, 1, 1, 1, 1),
            ky=grid.view(1, 1, 1, 16, 1),
            kx=grid.view(1, 1, 1, 1, 16),
        ),
    )


def test_packed_cartesian_partitions(monkeypatch):
    # Three lines packed as three k2 entries belong to just two planes.
    raw = SimpleNamespace(
        data=torch.ones(1, 1, 3, 1, 4, dtype=torch.complex64),
        header=SimpleNamespace(encoding_matrix=SpatialDimension(z=2, y=4, x=4)),
        traj=KTrajectory(
            kz=torch.tensor([0.0, -1.0, 0.0]).view(1, 1, 3, 1, 1),
            ky=torch.tensor([1.0, 0.0, -1.0]).view(1, 1, 3, 1, 1),
            kx=torch.arange(-2.0, 2.0).view(1, 1, 1, 1, 4),
        ),
    )
    monkeypatch.setattr(kspace, "require_job", lambda *_: None)
    monkeypatch.setattr(kspace, "_load_kdata", lambda *_: raw)
    response = kspace.get_job_kspace("packed")
    info = json.loads(response.headers["X-Kspace"])
    assert info["shape"] == [1, 1, 2, 4, 4]
    assert info["indices"] == [0, 0, 1]
    mask = np.frombuffer(response.body, np.uint8).reshape(3, 4, 4)[2]
    assert mask[:, 0].tolist() == [0, 255, 0, 255]


@pytest.mark.parametrize(
    "algorithm, extension, params",
    [
        ("direct_reconstruction", "mr2", '{"csm_algorithm":"none"}'),
        ("direct_reconstruction", "h5", '{"csm_algorithm":"none"}'),
        ("direct_reconstruction", "mr2", '{"post_equalization":"clahe"}'),
        ("sense", "mr2", None),
        (
            "sense",
            "mr2",
            '{"post_denoiser":"score-qmri","post_input_mode":"magnitude"}',
        ),
        ("pnp_admm", "mr2", '{"denoiser":"score-qmri","iterations":1}'),
        ("wavelet", "mr2", None),
        ("tv", "mr2", '{"cg_tolerance":1e-5}'),
        ("tgv", "mr2", None),
        ("grappa", "mr2", '{"csm_algorithm":"espirit"}'),
    ],
)
def test_job_roundtrip(
    tmp_path, settings, monkeypatch, measurement, algorithm, extension, params
):
    if params and "score-qmri" in params and not os.getenv("MRUI_SCORE_QMRI_WEIGHTS"):
        pytest.skip("Set MRUI_SCORE_QMRI_WEIGHTS to test with a local checkpoint")
    source = tmp_path / f"input.{extension}"
    if extension == "h5":
        measurement.to_file(source)
    else:
        measurement.save_as_mr2(source)
    monkeypatch.setattr(get_huey(), "enqueue", lambda task: task.execute())
    response = jobs.create_job(
        file=UploadFile(source.open("rb"), filename=source.name),
        algorithm=algorithm,
        params=params,
        settings=settings,
    )
    job = load_job(Path(settings.results_dir) / f"{response.job.id}.json")
    assert job.status == JobStatus.FINISHED, job.error
    result = results.download_job_result(job.id, DownloadFormat.H5, settings)
    image = IData.from_file(result.path)
    assert job.result_shape == list(image.shape)
    assert image.data.isfinite().all() and image.data.abs().max() > 0

    script = tmp_path / "reconstruct.py"
    script.write_bytes(bytes(jobs.download_job_script(job.id, settings).body))
    runpy.run_path(str(script), run_name="__main__")
    torch.testing.assert_close(
        IData.from_file(tmp_path / "reconstruction.h5").data, image.data
    )


@pytest.mark.parametrize("mode", ["global", "local"])
def test_low_rank_keeps_slices_separate(measurement, mode):
    measurement.data = torch.randn(6, 2, 1, 16, 16, dtype=torch.complex64)
    idx = measurement.header.acq_info.idx
    idx.slice = torch.tensor([0, 1, 0, 1, 0, 1]).view(6, 1, 1, 1, 1)
    idx.contrast = torch.tensor([0, 0, 1, 1, 2, 2]).view(6, 1, 1, 1, 1)
    params = LowRankParams(mode=mode, stride=4, iterations=2)
    image = LowRankAlgorithm().run(measurement, params)
    assert image.shape == (3, 2, 1, 1, 16, 16)
    with pytest.raises(ValueError, match="different slices"):
        LowRankAlgorithm().run(measurement, LowRankParams(series_dim=1))


def test_downloads_and_raw_data(tmp_path, settings, monkeypatch, measurement):
    source = tmp_path / "input.h5"
    measurement.to_file(source)
    monkeypatch.setattr(get_huey(), "enqueue", lambda task: task.execute())
    job = jobs.create_job(
        file=UploadFile(source.open("rb"), filename=source.name), settings=settings
    ).job
    assert kspace.get_job_kspace(job.id, settings=settings).body
    raw = kspace.download_kspace(job.id, settings)
    try:
        loaded = KData.from_file(raw.path)
        torch.testing.assert_close(loaded.data, measurement.data)
        torch.testing.assert_close(loaded.traj.as_tensor(), measurement.traj.as_tensor())
    finally:
        raw.background.func()
    image = IData.from_file(
        results.download_job_result(job.id, DownloadFormat.H5, settings).path
    )
    volume = results.get_job_volume(job.id, settings=settings)
    np.testing.assert_allclose(
        np.frombuffer(volume.body, np.float32), image.rss().numpy().ravel(), rtol=1e-6
    )
    for fmt in (DownloadFormat.NPY, DownloadFormat.NII, DownloadFormat.DICOM):
        download = results.download_job_result(job.id, fmt, settings)
        try:
            assert Path(download.path).stat().st_size > 0
            if fmt == DownloadFormat.NPY:
                np.testing.assert_array_equal(
                    np.load(download.path), image.data.numpy()
                )
        finally:
            download.background.func()


@pytest.mark.parametrize(
    "params",
    [
        '{"iterations":0}',
        '{"algorithm":"unknown"}',
        '{"trajectory_calculator":"pypulseq"}',
    ],
)
def test_invalid_params_before_upload(settings, params):
    with pytest.raises(HTTPException) as error:
        jobs.create_job(
            file=UploadFile(BytesIO(b"data")),
            algorithm="sense",
            params=params,
            settings=settings,
        )
    assert error.value.status_code == 422
    assert not list(Path(settings.inputs_dir).iterdir())


def test_reject_duplicate_upload_names(settings):
    with pytest.raises(HTTPException, match="filenames must differ"):
        jobs.create_job(
            file=UploadFile(BytesIO(b"data"), filename="same"),
            pulseq_file=UploadFile(BytesIO(b"sequence"), filename="same"),
            params='{"trajectory_calculator":"pypulseq"}',
            settings=settings,
        )
    assert not list(Path(settings.inputs_dir).iterdir())


def test_reject_parent_directory_as_input(settings):
    with pytest.raises(HTTPException, match="Invalid input filename"):
        jobs.create_job(
            file=UploadFile(BytesIO(b"data"), filename=".."), settings=settings
        )
    assert not list(Path(settings.inputs_dir).iterdir())


def test_calibration_uses_same_coil_transform(measurement):
    noise = KNoise(torch.randn(1, 2, 1, 1, 64, dtype=torch.complex64))
    data, calibration = preprocess(
        measurement, measurement, noise=noise, compressed_coils=1
    )
    assert data.shape[-4] == 1
    torch.testing.assert_close(calibration.data, data.data)


def test_cancel_before_worker_starts(settings, monkeypatch):
    pending = []
    monkeypatch.setattr(get_huey(), "enqueue", pending.append)
    monkeypatch.setattr(get_huey(), "revoke_by_id", lambda *args, **kwargs: None)
    job = jobs.create_job(file=UploadFile(BytesIO(b"data")), settings=settings).job
    jobs.abort_job(job.id, settings, get_huey())
    pending[0].execute()
    assert (
        load_job(Path(settings.results_dir) / f"{job.id}.json").status
        == JobStatus.CANCELED
    )


def test_reconstruct_again(settings, monkeypatch):
    monkeypatch.setattr(get_huey(), "enqueue", lambda task: None)
    inputs = Path(settings.inputs_dir)
    options = '{"trajectory_calculator":"pypulseq","prewhitening":"upload"}'
    source = jobs.create_job(
        file=UploadFile(BytesIO(b"data"), filename="scan.h5"),
        noise_file=UploadFile(BytesIO(b"noise"), filename="noise.h5"),
        pulseq_file=UploadFile(BytesIO(b"sequence"), filename="scan.seq"),
        name="original",
        algorithm="sense",
        params='{"trajectory_calculator":"pypulseq","prewhitening":"upload","iterations":3,"compressed_coils":2}',
        settings=settings,
    ).job
    source_id = UUID(source.id)
    rerun = jobs.create_job(
        source_job_id=source_id, params=options, settings=settings
    ).job
    changed = jobs.create_job(
        source_job_id=source_id,
        noise_file=UploadFile(BytesIO(b"replacement"), filename="noise.h5"),
        params='{"prewhitening":"upload"}',
        settings=settings,
    ).job
    delete_job(
        results_dir=Path(settings.results_dir), inputs_dir=inputs, job_id=source.id
    )

    assert not (inputs / source.id).exists()
    assert (
        jobs.download_job_input(rerun.id, settings=settings).path
        == inputs / rerun.id / "scan.h5"
    )
    assert rerun.algorithm == "direct_reconstruction"
    assert rerun.params.compressed_coils == 0
    assert (inputs / rerun.id / "scan.h5").read_bytes() == b"data"
    assert (inputs / rerun.id / "noise.h5").read_bytes() == b"noise"
    assert (inputs / rerun.id / "scan.seq").read_bytes() == b"sequence"
    assert (inputs / changed.id / "noise.h5").read_bytes() == b"replacement"
    assert not (inputs / changed.id / "scan.seq").exists()


def test_viewer_planes_and_batch(settings, monkeypatch):
    data = torch.arange(2 * 2 * 3 * 4 * 5).reshape(2, 2, 3, 4, 5).to(torch.complex64)
    data = data + 1j * data.flip(-1)
    header = IHeader(
        resolution=SpatialDimension(z=0.003, y=0.002, x=0.001),
        idx=ImageIdx(contrast=torch.arange(2).reshape(2, 1, 1, 1, 1)),
    )
    image = IData(data=data, header=header)
    image.save_as_mr2(Path(settings.results_dir) / "volume.h5")

    job = SimpleNamespace(
        id="volume", params=LowRankParams(), result_shape=list(image.shape)
    )
    monkeypatch.setattr(results, "_load_finished_job", lambda *_: job)
    for axis, plane in enumerate(("yx", "zx", "zy")):
        response = results.get_job_slice("volume", plane, 1, "1", settings)
        expected = image.rss()[1].select(axis, 1)
        actual = np.frombuffer(response.body, np.float32).reshape(expected.shape)
        np.testing.assert_allclose(actual, expected.numpy(), rtol=1e-6)
    stats = results.get_window_stats("volume", "1", settings)
    assert stats.spacing == (3, 2, 1)
    assert stats.batch_labels == ["Contrast"]

    assert sum(stats.histogram) == 3 * 4 * 5
    with pytest.raises(HTTPException, match="Select a coil"):
        results.get_job_slice("volume", "yx", 1, "1", settings, component="phase")
    plane = data[1, 1, 1]
    for component, expected in (
        ("phase", plane.angle()),
        ("real", plane.real),
        ("imaginary", plane.imag),
    ):
        response = results.get_job_slice(
            "volume", "yx", 1, "1", settings, component=component, coil=1
        )
        actual = np.frombuffer(response.body, np.float32).reshape(expected.shape)
        np.testing.assert_allclose(actual, expected.numpy(), rtol=1e-6)


@pytest.mark.parametrize(
    "reconstruction,joint",
    [*((name, False) for name in IMAGES_BY_ID), ("direct_reconstruction", True)],
)
def test_mapping_job(
    tmp_path, settings, monkeypatch, measurement, reconstruction, joint
):
    if reconstruction == "pnp_admm" and not os.getenv("MRUI_SNRAWARE_WEIGHTS"):
        pytest.skip("Set MRUI_SNRAWARE_WEIGHTS to test with a local checkpoint")
    solver = IMAGES_BY_ID[reconstruction]
    options = (
        {"iterations": 2} if "iterations" in solver.params_model.model_fields else {}
    )
    if joint:
        signal = MOLLIParams(
            t1=Grid(minimum=500, maximum=1500, samples=3, spacing="linear"),
            c=Grid(minimum=1, maximum=2, samples=3, spacing="linear"),
        )
        times = torch.tensor([0.1, 0.4, 1.0, 3.0])
        measurement.header.ti = times.tolist()
        curve = 1 - 2.5 * torch.exp(-times * 1.5)
        labels = ["T1 (ms)", "MOLLI c (unitless)"]
    else:
        signal = T2Params(
            decay_constant=Grid(minimum=40, maximum=120, samples=9, spacing="linear")
        )
        times = torch.tensor([0.01, 0.04, 0.08, 0.12])
        measurement.header.te = times.tolist()
        curve = torch.exp(-times / 0.08)
        labels = ["T2 (ms)"]
    measurement.header.acq_info.idx.contrast = torch.arange(4).view(-1, 1, 1, 1, 1)
    measurement.data = measurement.data * curve.view(-1, 1, 1, 1, 1)
    source = tmp_path / "input.mr2"
    measurement.save_as_mr2(source)
    monkeypatch.setattr(get_huey(), "enqueue", lambda task: task.execute())
    response = jobs.create_job(
        file=UploadFile(source.open("rb"), filename=source.name),
        algorithm="quantitative",
        params=json.dumps(
            dict(
                reconstruction=reconstruction,
                matching="complex",
                signal_model=signal.model_dump(),
                **options,
            )
        ),
        settings=settings,
    )
    job = load_job(Path(settings.results_dir) / f"{response.job.id}.json")
    assert job.status == JobStatus.FINISHED, job.error
    result = results.download_job_result(job.id, DownloadFormat.H5, settings)
    image = IData.from_file(result.path)
    assert image.shape == (len(labels) + 2, 1, 1, 16, 16)
    assert image.data.isfinite().all() and image.data[-2].max() > 0
    if reconstruction in ("direct_reconstruction", "sense"):
        for i, expected in enumerate([1000, 1.5] if joint else [80]):
            torch.testing.assert_close(
                image.data[i], torch.full_like(image.data[i], expected)
            )
        assert image.data[-1].max() < 1e-4
    stats = results.get_window_stats(job.id, "0", settings)
    assert stats.batch_labels == ["Map"]
    assert stats.map_axis == 0
    assert stats.map_labels == [
        *labels,
        "Amplitude (a.u.)",
        "Relative residual (unitless)",
    ]
    script = tmp_path / "reconstruct.py"
    script.write_bytes(bytes(jobs.download_job_script(job.id, settings).body))
    runpy.run_path(str(script), run_name="__main__")
    torch.testing.assert_close(
        IData.from_file(tmp_path / "reconstruction.h5").data, image.data
    )


@pytest.mark.parametrize("model", ["t2", "t2star", "inversion", "saturation", "molli"])
@pytest.mark.parametrize("matching", ["complex", "magnitude"])
def test_match_signals(model, matching):
    decay = model in ("t2", "t2star")
    grid = Grid(
        minimum=10 if decay else 100,
        maximum=400 if decay else 4000,
        samples=40,
        spacing="linear",
    )
    signal = {"model": model, "decay_constant" if decay else "t1": grid}
    if model == "molli":
        signal["c"] = 1.2
    params = QuantitativeParams.model_validate(
        dict(signal_model=signal, times_ms="10,50,100,500,1500,3000", matching=matching)
    )
    times = torch.tensor([0.01, 0.05, 0.1, 0.5, 1.5, 3.0])
    if model in ("t2", "t2star"):
        curve = torch.exp(-times / 0.08)
        expected = 80
    else:
        expected = 1000
        if model == "molli":
            curve = 1 - 2.2 * torch.exp(-times * 1.2)
        else:
            curve = 1 - (2 if model == "inversion" else 1) * torch.exp(-times)
    signals = curve[:, None] * torch.tensor([3 + 4j, 0])
    maps = match_signals(signals, times, params)
    torch.testing.assert_close(
        maps, torch.tensor([[expected, 0], [5, 0], [0, 0.0]]), atol=1e-4, rtol=1e-5
    )


def test_mapping_series(measurement):
    idx = measurement.header.acq_info.idx
    idx.slice = torch.tensor([0, 1] * 4).view(-1, 1, 1, 1, 1)
    idx.contrast = torch.arange(4).repeat_interleave(2).view(-1, 1, 1, 1, 1)
    times = torch.tensor([10, 20, 40, 80])
    decay = torch.exp(-times[:, None] / torch.tensor([40, 80]))
    measurement.data = measurement.data * decay.view(-1, 1, 1, 1, 1)
    params = QuantitativeParams(
        times_ms="10,20,40,80",
        csm_algorithm="none",
        signal_model=T2Params(
            decay_constant=Grid(minimum=40, maximum=120, samples=3, spacing="linear")
        ),
    )
    image = QuantitativeAlgorithm().run(measurement, params)
    assert image.shape == (3, 2, 1, 1, 16, 16)
    torch.testing.assert_close(
        image.data[0],
        torch.tensor([40.0, 80.0]).view(2, 1, 1, 1, 1).expand_as(image.data[0]),
    )
    with pytest.raises(ValueError, match="slices"):
        QuantitativeAlgorithm().run(measurement, QuantitativeParams(series_dim=1))


def test_mapping_times(measurement):
    measurement.data = measurement.data.expand(3, -1, -1, -1, -1)
    measurement.header.te = [0.01, 0.02, 0.03]
    measurement.header.acq_info.idx.contrast = torch.tensor([2, 0, 1]).view(
        -1, 1, 1, 1, 1
    )
    with pytest.raises(ValueError, match="ordered contrast"):
        acquisition_times(measurement, QuantitativeParams())
    with pytest.raises(ValueError, match="3 acquisition times"):
        acquisition_times(measurement, QuantitativeParams(times_ms="10,20"))
    times = acquisition_times(measurement, QuantitativeParams(times_ms="30,10,20"))
    torch.testing.assert_close(times, torch.tensor([0.03, 0.01, 0.02]))


def test_mapping_volume_batches(measurement):
    matrix = SpatialDimension(z=4, y=16, x=16)
    measurement.header.recon_matrix = measurement.header.encoding_matrix = matrix
    measurement.traj.kz = torch.arange(-2, 2, dtype=torch.float32).view(1, 1, 4, 1, 1)
    times = torch.tensor([10, 20, 40, 80])
    decay = torch.exp(-times / 80)
    measurement.data = torch.randn(
        2, 1, 1, 4, 16, 16, dtype=torch.complex64
    ) * decay.view(1, 4, 1, 1, 1, 1)
    params = QuantitativeParams(
        series_dim=1,
        times_ms="10,20,40,80",
        csm_algorithm="none",
        signal_model=T2Params(
            decay_constant=Grid(minimum=40, maximum=120, samples=3, spacing="linear")
        ),
    )
    image = QuantitativeAlgorithm().run(measurement, params)
    assert image.shape == (2, 3, 1, 4, 16, 16)
    torch.testing.assert_close(image.data[:, 0], torch.full_like(image.data[:, 0], 80))
    assert image.header.resolution.z == pytest.approx(0.0025)


def test_mapping_rejects_mixed_positions_and_uncombined_phase(measurement):
    measurement.data = measurement.data.expand(3, -1, -1, -1, -1)
    params = QuantitativeParams(times_ms="10,20,40", csm_algorithm="none")
    with pytest.raises(ValueError, match="coil combination"):
        QuantitativeAlgorithm().run(
            measurement, params.model_copy(update={"matching": "complex"})
        )
    measurement.header.acq_info.position.z = torch.arange(3.0).view(-1, 1, 1, 1, 1)
    with pytest.raises(ValueError, match="positions"):
        QuantitativeAlgorithm().run(measurement, params)


def test_mapping_solver_settings():
    for name, solver in IMAGES_BY_ID.items():
        shared = (
            QuantitativeParams.model_fields.keys()
            & solver.params_model.model_fields.keys()
        )
        assert shared - AlgorithmParamsBase.model_fields.keys() <= {"series_dim"}
        params = QuantitativeParams(reconstruction=name)
        assert params.image_settings() == solver.params_model()
        assert QuantitativeAlgorithm().requires_calibration(
            params
        ) == solver.requires_calibration(params.image_settings())
    for invalid in (
        {"post_equalization": "clahe"},
        {"reconstruction": "direct"},
        {"reconstruction": "quantitative"},
        {"reconstruction": "grappa", "kernel_radius": 7},
        {"reconstruction": "tv", "kernel_radius": 2},
        {"signal_model": "unknown"},
    ):
        with pytest.raises(ValueError):
            QuantitativeParams.model_validate(invalid)
    params = QuantitativeParams(
        reconstruction="low_rank", series_dim=1, mode="local", stride=2
    )
    assert params.image_settings() == LowRankParams(
        series_dim=1, mode="local", stride=2
    )


def test_t2_preparation_repeats(measurement):
    measurement.data = measurement.data.expand(6, -1, -1, -1, -1)
    measurement.header.acq_info.idx.set = torch.arange(6).view(-1, 1, 1, 1, 1)
    params = QuantitativeParams(times_ms="0,25,55,0,25,60")
    torch.testing.assert_close(
        acquisition_times(measurement, params),
        torch.tensor([0.0, 0.025, 0.055, 0.0, 0.025, 0.060]),
    )


@pytest.mark.parametrize(
    "solver, csm", [("direct_reconstruction", "espirit"), ("grappa", "walsh")]
)
def test_mapping_embedded_calibration(measurement, solver, csm):
    idx = measurement.header.acq_info.idx
    idx.slice = torch.tensor([0, 1] * 4).view(-1, 1, 1, 1, 1)
    idx.contrast = torch.arange(4).repeat_interleave(2).view(-1, 1, 1, 1, 1)
    measurement.data = measurement.data.repeat(8, 1, 1, 1, 1)
    params = QuantitativeParams(
        reconstruction=solver,
        times_ms="10,20,40,80",
        matching="complex",
        csm_algorithm=csm,
    )
    image = QuantitativeAlgorithm().run(
        measurement, params, ReconstructionContext(calibration=measurement.clone())
    )
    assert image.shape == (3, 2, 1, 1, 16, 16)
    assert image.data.isfinite().all()


@pytest.mark.parametrize(
    "times", ["10,20,", "1,,x", "10,nan,20", "10,-20,30", "10,10,10"]
)
def test_mapping_rejects_bad_times_at_submission(settings, times):
    with pytest.raises(HTTPException, match="times") as exc:
        jobs.create_job(
            file=UploadFile(BytesIO(b""), filename="test.mrd"),
            algorithm="quantitative",
            params=json.dumps({"times_ms": times}),
            settings=settings,
        )
    assert exc.value.status_code == 422


def test_mapping_grid_validation():
    with pytest.raises(ValueError, match="minimum"):
        Grid(minimum=5000, maximum=100)
    with pytest.raises(ValueError, match="saturation times"):
        QuantitativeParams.model_validate({"signal_model": {"model": "saturation"}})
    with pytest.raises(ValueError, match="at least one"):
        MOLLIParams(t1=1000)
    with pytest.raises(ValueError, match="combinations"):
        MOLLIParams(c=Grid(minimum=1, maximum=2, samples=257))
    with pytest.raises(ValueError, match="3 distinct"):
        QuantitativeParams(
            signal_model=MOLLIParams(c=Grid(minimum=1, maximum=2)), times_ms="10,20,10"
        )


@pytest.mark.parametrize("matching", ["complex", "magnitude"])
def test_molli_parameters(matching):
    times = torch.tensor([0.1, 0.3, 0.6, 1.2, 2.4])
    c = torch.tensor([1.0, 1.5, 2.0]).repeat(1400)
    curve = 1 - (1 + c) * torch.exp(-times[:, None] * c)
    grid = Grid(minimum=1, maximum=2, samples=3, spacing="linear")
    for t1 in (1000.0, Grid(minimum=500, maximum=1500, samples=3, spacing="linear")):
        params = QuantitativeParams(
            signal_model=MOLLIParams(t1=t1, c=grid), matching=matching
        )
        maps = match_signals(curve * (3 + 4j), times, params)
        if isinstance(t1, Grid):
            torch.testing.assert_close(maps[0], torch.full_like(c, 1000))
        torch.testing.assert_close(maps[-3], c)
        torch.testing.assert_close(maps[-2], torch.full_like(c, 5))
        assert maps[-1].max() < 1e-5


@pytest.mark.parametrize("target", ["tv", "direct_reconstruction"])
def test_mapping_mcp_change_solver(monkeypatch, target):
    pytest.importorskip("mcp")
    from mrui import mcp_server

    source = QuantitativeParams(
        reconstruction="sense",
        iterations=2,
        times_ms="10,20",
        compressed_coils=4,
        dcf="pipe",
        dcf_iterations=7,
    )
    monkeypatch.setattr(
        mcp_server,
        "job_status",
        lambda _: {
            "name": "map",
            "algorithm": "quantitative",
            "params": source.model_dump(),
        },
    )
    monkeypatch.setattr(
        mcp_server, "list_algorithms", lambda: list_algorithms().model_dump()
    )

    def submit(method, url, data):
        params = QuantitativeParams.model_validate_json(data["params"])
        shared = (
            {"dcf": "pipe", "dcf_iterations": 7}
            if target == "direct_reconstruction"
            else {}
        )
        assert params == QuantitativeParams(
            reconstruction=target, times_ms="10,20", compressed_coils=4, **shared
        )
        return {"job": {}}

    monkeypatch.setattr(mcp_server, "_request", submit)
    mcp_server.reconstruct_again(UUID(int=0), params={"reconstruction": target})
