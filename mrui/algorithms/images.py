"""Image reconstructions available on their own or before quantitative mapping."""

import sys
from importlib.util import module_from_spec, spec_from_file_location

from mrui.algorithms.direct_reconstruction import DirectReconstructionAlgorithm
from mrui.algorithms.grappa import GrappaAlgorithm
from mrui.algorithms.low_rank import LowRankAlgorithm
from mrui.algorithms.sense import SenseAlgorithm
from mrui.algorithms.snraware import SnrAwareAlgorithm
from mrui.algorithms.tgv import TgvAlgorithm
from mrui.algorithms.tv import TvAlgorithm
from mrui.algorithms.wavelet import WaveletAlgorithm
from mrui.reconstruction.base import ReconstructionAlgorithm
from mrui.settings import Settings


def _extra_algorithms():
    directory = Settings().algorithms_dir
    if directory is None:
        return
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith("_"):
            continue
        spec = spec_from_file_location(f"mrui_extra_{path.stem}", path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot load {path}")
        module = module_from_spec(spec)
        # The standalone script exporter looks up the solver's source module.
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        if not isinstance(getattr(module, "algorithm", None), ReconstructionAlgorithm):
            raise ValueError(f"{path} must define algorithm = MyAlgorithm()")
        yield module.algorithm


IMAGE_ALGORITHMS: list[ReconstructionAlgorithm] = [
    DirectReconstructionAlgorithm(),
    SenseAlgorithm(),
    WaveletAlgorithm(),
    GrappaAlgorithm(),
    TvAlgorithm(),
    TgvAlgorithm(),
    LowRankAlgorithm(),
    SnrAwareAlgorithm(),
    *_extra_algorithms(),
]
IMAGES_BY_ID: dict[str, ReconstructionAlgorithm] = {
    algorithm.id: algorithm for algorithm in IMAGE_ALGORITHMS
}
