"""Measurement loading shared by the worker, k-space viewer and MR2 download."""

import shutil
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile, ZipInfo

import h5py
import ismrmrd
import torch
from mr2.data import KData, KNoise, read_twix
from mr2.data.acq_filters import is_coil_calibration_acquisition, is_noise_acquisition
from mr2.data.traj_calculators import (
    KTrajectoryCalculator,
    KTrajectoryCartesian,
    KTrajectoryIsmrmrd,
    KTrajectoryPulseq,
)


@dataclass(frozen=True)
class Encoding:
    """Resolved trajectory and calibration for a job."""

    trajectory: str
    embedded_calibration: bool = False


def read_encoding(path: Path, trajectory: str) -> Encoding:
    """Resolve the trajectory before loading the full measurement."""
    if path.suffix.lower() == ".zip":
        with ZipFile(path) as archive:
            members = bruker_members(archive)
            if trajectory == "auto":
                if "traj" in members:
                    return Encoding("bruker")
                with archive.open(members["method"]) as method:
                    if not any(
                        line.startswith(b"##$PVM_EncSteps1=") for line in method
                    ):
                        raise ValueError(
                            "No Bruker trajectory or phase steps found. Select a trajectory."
                        )
                trajectory = "cartesian"
            if trajectory == "ismrmrd":
                if "traj" not in members:
                    raise ValueError(
                        "This Bruker scan has no traj file. Select a trajectory."
                    )
                trajectory = "bruker"
        return Encoding(trajectory)
    if path.suffix.lower() == ".dat":
        header, _ = read_twix(path)
        if (
            trajectory == "auto"
            and header.encoding[0].trajectory == ismrmrd.xsd.trajectoryType.CARTESIAN
        ):
            trajectory = "cartesian"
        if trajectory not in ("cartesian", "pypulseq"):
            raise ValueError(
                "Twix has no stored coordinates. Select Cartesian or supply a Pulseq sequence."
            )
        return Encoding(trajectory)
    if not h5py.is_hdf5(path):
        return Encoding("ismrmrd" if trajectory == "auto" else trajectory)
    with h5py.File(path) as file:
        if "class_name" in file.attrs and "py_module" in file.attrs:
            return Encoding("mr2")
        xml = file.get(f"{list(file)[-1]}/xml") if len(file) else None
        if not isinstance(xml, h5py.Dataset):
            raise ValueError("Missing ISMRMRD header")
        encoding = ElementTree.fromstring(xml[0]).find("{*}encoding")
    if encoding is None:
        raise ValueError("Missing ISMRMRD encoding")
    if trajectory == "auto":
        trajectory = (
            "cartesian"
            if encoding.findtext("{*}trajectory") == "cartesian"
            else "ismrmrd"
        )
    embedded = encoding.findtext("{*}parallelImaging/{*}calibrationMode") == "embedded"
    return Encoding(trajectory, embedded)


def trajectory(
    input_path: Path, name: str, pulseq_filename: str | None
) -> KTrajectoryCalculator | KTrajectoryIsmrmrd | None:
    if name in ("mr2", "bruker"):
        return None
    if name == "pypulseq" and pulseq_filename:
        return KTrajectoryPulseq(input_path.with_name(Path(pulseq_filename).name))
    if name == "cartesian":
        return KTrajectoryCartesian()
    if name == "ismrmrd":
        return KTrajectoryIsmrmrd()
    raise ValueError(f"Invalid trajectory or missing sequence: {name}")


def bruker_members(archive: ZipFile) -> dict[str, ZipInfo]:
    """Accept one scan, optionally nested. Never extract paths supplied by the archive."""
    scans: dict[str, dict[str, ZipInfo]] = {}
    for member in archive.infolist():
        folder, _, name = member.filename.rpartition("/")
        if name in ("acqp", "method", "fid", "rawdata.job0", "traj"):
            scans.setdefault(folder, {})[name] = member
    matches = [
        files
        for files in scans.values()
        if "acqp" in files
        and "method" in files
        and ("fid" in files or "rawdata.job0" in files)
    ]
    if len(matches) != 1:
        raise ValueError(
            "Choose one Bruker scan containing acqp, method and fid or rawdata.job0."
        )
    files = matches[0]
    if "fid" in files:
        files.pop("rawdata.job0", None)
    if any(f.flag_bits & 1 for f in files.values()):
        raise ValueError("Choose an unencrypted Bruker ZIP.")
    if sum(f.file_size for f in files.values()) > 16 * 1024**3:
        raise ValueError("Unpacked Bruker scan exceeds 16 GiB.")
    return files


def load_kdata(
    path: Path, calculator: KTrajectoryCalculator | KTrajectoryIsmrmrd | None
) -> KData:
    if path.suffix.lower() != ".zip":
        return KData.from_file(path, trajectory=calculator)
    with TemporaryDirectory() as directory, ZipFile(path) as archive:
        scan = Path(directory)
        for name, member in bruker_members(archive).items():
            with archive.open(member) as src, (scan / name).open("wb") as dst:
                shutil.copyfileobj(src, dst)
        return KData.from_file(scan, trajectory=calculator)


def load_calibration(
    path: Path,
    calculator: KTrajectoryCalculator | KTrajectoryIsmrmrd | None,
    embedded: bool,
) -> KData | None:
    if embedded:
        return KData.from_file(
            path,
            trajectory=calculator,
            acquisition_filter_criterion=is_coil_calibration_acquisition,
        )
    # Pulseq coordinates describe the imaging ADCs, not a filtered reference scan.
    if path.suffix.lower() == ".dat" and isinstance(calculator, KTrajectoryCartesian):
        header, acquisitions = read_twix(path)
        scans = list(filter(is_coil_calibration_acquisition, acquisitions))
        if scans:
            return KData.from_ismrmrd(
                header, scans, calculator, acquisition_filter_criterion=None
            )
    return None


def load_noise(path: Path) -> KNoise:
    """Read flagged noise scans from the last measurement or an MR2 KNoise file."""
    try:
        if h5py.is_hdf5(path):
            return KNoise.from_file(path)
        if path.suffix.lower() == ".dat":
            _, acquisitions = read_twix(path)
            # Match MR2's Siemens conjugation of the imaging data.
            samples = [
                torch.as_tensor(a.data) for a in acquisitions if is_noise_acquisition(a)
            ]
            if not samples:
                raise ValueError("No Twix noise scans found")
            return KNoise(torch.cat(samples, dim=-1).conj()[None, :, None, None, :])
        scans = []
        with (
            path.open("rb") as stream,
            ismrmrd.serialization.ProtocolDeserializer(stream) as reader,
        ):
            for obj in reader.deserialize():
                if isinstance(obj, ismrmrd.xsd.ismrmrdHeader):
                    scans.clear()
                elif isinstance(obj, ismrmrd.Acquisition) and is_noise_acquisition(obj):
                    scans.append(torch.as_tensor(obj.data))
        if not scans:
            raise ValueError("No noise scans found")
        return KNoise(torch.cat(scans, dim=-1)[None, :, None, None, :])
    except Exception as exc:
        raise ValueError(
            "Prewhitening requires Twix or ISMRMRD noise scans or an MR2 noise measurement. "
            f"Could not load noise: {exc}"
        ) from exc
