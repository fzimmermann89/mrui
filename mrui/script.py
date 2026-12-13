"""Export a job as a standalone MRtwo reconstruction."""

import ast
import sys
from enum import Enum
from importlib.metadata import version
from inspect import getsource

from mrui.algorithms import base, get_algorithm, iterative, preprocessing
from mrui.models import Job


def _settings(job: Job) -> str:
    fields = [
        "@dataclass",
        "class Settings:",
        f"    input_filename: str = {job.input_filename!r}",
    ]
    for key in type(job.params).model_fields:
        value = getattr(job.params, key)
        if isinstance(value, Enum):
            kind = type(value).__name__
            default = f"{kind}.{value.name}"
        else:
            kind = "str | None" if value is None else type(value).__name__
            default = repr(value)
        fields.append(f"    {key}: {kind} = {default}")
    if isinstance(job.params, base.DensityCompensationParams):
        fields.append("\n" + getsource(base.DensityCompensationParams.density_weights))
    return "\n".join(fields)


def reconstruction_script(job: Job) -> str:
    algorithm = get_algorithm(job.algorithm)
    solver = sys.modules[type(algorithm).__module__]
    sections = [
        getsource(base._encoding_field),
        getsource(base.ReconstructionTask),
        getsource(base.ReconstructionResult),
        getsource(base._separate_slice_stacks),
    ]
    # Keep module helpers and constants verbatim, omitting API models and other solvers.
    imports: list[ast.Import | ast.ImportFrom] = []
    modules = [base, preprocessing]
    if hasattr(solver, "encoding"):
        modules.append(iterative)
    modules.append(solver)
    for module in modules:
        source = getsource(module)
        for node in ast.parse(source).body:
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                "mrui."
            ):
                continue
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                imports.append(node)
            elif module is not base and isinstance(node, ast.FunctionDef):
                sections.append(getsource(getattr(module, node.name)))
            elif module is solver and isinstance(node, ast.Assign):
                sections.append(ast.unparse(node))

    sections.append(
        f"class Reconstruction:\n    needs_calibration = {algorithm.needs_calibration}\n\n"
        + getsource(algorithm.run)
        + "\n"
        + getsource(algorithm.reconstruct)
    )
    sections.append("""if __name__ == "__main__":
    settings = Settings()
    directory = Path(__file__).resolve().parent
    output = directory / "reconstruction.h5"
    if output.exists():
        raise FileExistsError(output)
    task = ReconstructionTask(
        input_path=directory / settings.input_filename,
        output_path=output,
    )
    Reconstruction().reconstruct(task, settings)""")
    settings = [
        getsource(base.TrajectoryCalculator),
        getsource(base.CsmAlgorithm),
        _settings(job),
    ]
    body = "\n".join(settings + sections)
    used = {node.id for node in ast.walk(ast.parse(body)) if isinstance(node, ast.Name)}
    # The worker annotates the same settings with both base and concrete types.
    aliases = [cls.__name__ for cls in type(job.params).__mro__ if cls.__name__ in used]
    settings.append(" = ".join(["ParamsT", *aliases, "Settings"]))
    lines = []
    for node in imports:
        node.names = [name for name in node.names if (name.asname or name.name) in used]
        if node.names:
            lines.append(ast.unparse(node))
            used.difference_update(name.asname or name.name for name in node.names)
    packages = ("mrtwo", "torch", "h5py", "ismrmrd", "pypulseq")
    versions = " ".join(f"{name}=={version(name)}" for name in packages)
    return f'''"""Place the referenced files beside this script and run it with Python.
Exported from MRui {version("mrui")} with Python {sys.version.split()[0]}.
Dependencies: {versions}
"""
from __future__ import annotations

{"\n".join(lines)}


{"\n\n\n".join(section.rstrip() for section in settings + sections)}
'''
