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

from mrui.algorithms.low_rank import LowRankAlgorithm, LowRankParams
from mrui.api import jobs, kspace, results
from mrui.api.algorithms import list_algorithms
from mrui.deps import get_huey
from mrui.job_status import JobStatus
from mrui.models import DownloadFormat
from mrui.reconstruction.preprocessing import preprocess
from mrui.settings import Settings
from mrui.storage import delete_job, load_job


def test_algorithm_fields():
    algorithms = {info.id: info for info in list_algorithms().algorithms}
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


@pytest.mark.parametrize(
    "algorithm, extension, params",
    [
        ("direct_reconstruction", "mr2", '{"csm_algorithm":"none"}'),
        ("direct_reconstruction", "h5", '{"csm_algorithm":"none"}'),
        ("sense", "mr2", None),
        ("wavelet", "mr2", None),
        ("tv", "mr2", None),
        ("tgv", "mr2", None),
        ("grappa", "mr2", '{"csm_algorithm":"espirit"}'),
    ],
)
def test_job_roundtrip(
    tmp_path, settings, monkeypatch, measurement, algorithm, extension, params
):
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
    source = tmp_path / "input.mr2"
    measurement.save_as_mr2(source)
    monkeypatch.setattr(get_huey(), "enqueue", lambda task: task.execute())
    job = jobs.create_job(
        file=UploadFile(source.open("rb"), filename=source.name), settings=settings
    ).job
    assert kspace.get_job_kspace(job.id, settings=settings).body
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

    job = SimpleNamespace(id="volume", result_shape=list(image.shape))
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
