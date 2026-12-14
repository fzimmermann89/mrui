"""Image reconstructions available on their own or before quantitative mapping."""

from mrui.algorithms.direct_reconstruction import DirectReconstructionAlgorithm
from mrui.algorithms.grappa import GrappaAlgorithm
from mrui.algorithms.low_rank import LowRankAlgorithm
from mrui.algorithms.sense import SenseAlgorithm
from mrui.algorithms.snraware import SnrAwareAlgorithm
from mrui.algorithms.tgv import TgvAlgorithm
from mrui.algorithms.tv import TvAlgorithm
from mrui.algorithms.wavelet import WaveletAlgorithm
from mrui.reconstruction.base import ReconstructionAlgorithm

IMAGE_ALGORITHMS: tuple[ReconstructionAlgorithm, ...] = (
    DirectReconstructionAlgorithm(),
    SenseAlgorithm(),
    WaveletAlgorithm(),
    GrappaAlgorithm(),
    TvAlgorithm(),
    TgvAlgorithm(),
    LowRankAlgorithm(),
    SnrAwareAlgorithm(),
)
IMAGES_BY_ID: dict[str, ReconstructionAlgorithm] = {
    algorithm.id: algorithm for algorithm in IMAGE_ALGORITHMS
}
