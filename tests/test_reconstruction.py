from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import torch
from fastapi import HTTPException, UploadFile
from mr2.data import IData, IHeader, KData, KHeader, KTrajectory, SpatialDimension
from mr2.data.AcqInfo import AcqIdx, AcqInfo
from mr2.data.IHeader import ImageIdx

from mrui import main
from mrui.algorithms.base import DownloadFormat
from mrui.job_status import JobStatus
from mrui.settings import Settings
from mrui.storage import load_job


def test_algorithm_fields():
    algorithms = {info.id: info for info in main.list_algorithms().algorithms}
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


@pytest.mark.parametrize(
    "algorithm, extension",
    [
        ("direct_reconstruction", "mr2"),
        ("direct_reconstruction", "h5"),
        ("sense", "mr2"),
        ("wavelet", "mr2"),
        ("tv", "mr2"),
        ("tgv", "mr2"),
        ("grappa", "mr2"),
    ],
)
def test_job_roundtrip(tmp_path, settings, monkeypatch, algorithm, extension):
    matrix = SpatialDimension(z=1, y=16, x=16)
    fov = SpatialDimension(z=0.01, y=0.2, x=0.2)
    grid = torch.arange(-8, 8, dtype=torch.float32)
    kdata = KData(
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
    source = tmp_path / f"input.{extension}"
    if extension == "h5":
        kdata.to_file(source)
    else:
        kdata.save_as_mr2(source)
    monkeypatch.setattr(main.get_huey(), "enqueue", lambda task: task.execute())
    response = main.create_job(
        file=UploadFile(source.open("rb"), filename=source.name),
        pulseq_file=None,
        name="example",
        algorithm=algorithm,
        params='{"csm_algorithm":"none"}'
        if algorithm == "direct_reconstruction"
        else '{"csm_algorithm":"espirit"}'
        if algorithm == "grappa"
        else None,
        settings=settings,
    )
    job = load_job(Path(settings.results_dir) / f"{response.job.id}.json")
    assert job.status == JobStatus.FINISHED, job.error
    assert job.queue_task_id == response.job.queue_task_id
    assert job.result_shape == [
        1,
        2 if algorithm == "direct_reconstruction" else 1,
        1,
        16,
        16,
    ]
    result = main.download_job_result(job.id, DownloadFormat.H5, settings)
    image = IData.from_file(result.path)
    volume = main._load_rss_volume(job, settings)
    torch.testing.assert_close(volume, image.rss())
    assert volume.isfinite().all() and volume.max() > 0
    export = main.download_job_result(job.id, DownloadFormat.NPY, settings)
    np.testing.assert_array_equal(np.load(export.path), image.data.numpy())
    main._cleanup_temp_dir(Path(export.path).parent)
    if algorithm == "sense":
        for fmt in (DownloadFormat.NII, DownloadFormat.DICOM):
            download = main.download_job_result(job.id, fmt, settings)
            assert Path(download.path).stat().st_size > 0
            main._cleanup_temp_dir(Path(download.path).parent)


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
        main.create_job(
            file=UploadFile(BytesIO(b"data")),
            pulseq_file=None,
            name=None,
            algorithm="sense",
            params=params,
            settings=settings,
        )
    assert error.value.status_code == 422
    assert not list(Path(settings.inputs_dir).iterdir())


def test_reject_duplicate_upload_names(settings):
    with pytest.raises(HTTPException, match="filenames must differ"):
        main.create_job(
            file=UploadFile(BytesIO(b"data"), filename="same"),
            pulseq_file=UploadFile(BytesIO(b"sequence"), filename="same"),
            name=None,
            algorithm="direct_reconstruction",
            params='{"trajectory_calculator":"pypulseq"}',
            settings=settings,
        )
    assert not list(Path(settings.inputs_dir).iterdir())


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
    monkeypatch.setattr(main, "_load_finished_job", lambda *_: job)
    for axis, plane in enumerate(("yx", "zx", "zy")):
        response = main.get_job_slice("volume", plane, 1, "1", settings)
        expected = image.rss()[1].select(axis, 1)
        actual = np.frombuffer(response.body, np.float32).reshape(expected.shape)
        np.testing.assert_allclose(actual, expected.numpy(), rtol=1e-6)
    stats = main.get_window_stats("volume", "1", settings)
    assert stats.spacing == (3, 2, 1)
    assert stats.batch_labels == ["Contrast"]

    assert sum(stats.histogram) == 3 * 4 * 5
    with pytest.raises(HTTPException, match="Select a coil"):
        main.get_job_slice("volume", "yx", 1, "1", settings, component="phase")
    plane = data[1, 1, 1]
    for component, expected in (
        ("phase", plane.angle()),
        ("real", plane.real),
        ("imaginary", plane.imag),
    ):
        response = main.get_job_slice(
            "volume", "yx", 1, "1", settings, component=component, coil=1
        )
        actual = np.frombuffer(response.body, np.float32).reshape(expected.shape)
        np.testing.assert_allclose(actual, expected.numpy(), rtol=1e-6)
