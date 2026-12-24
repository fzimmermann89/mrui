"""Export a job as a standalone MRtwo reconstruction."""

import ast
import json
import sys
import tokenize
from importlib.metadata import distribution, version
from inspect import getsource, isfunction
from io import StringIO

from mrui.algorithms import get_algorithm, signals
from mrui.algorithms.quantitative import QuantitativeParams
from mrui.models import Job
from mrui.reconstruction import base, clahe, denoising, postprocessing, preprocessing
from mrui.reconstruction import input as measurement


def _settings(job: Job, steps: tuple) -> str:
    # Keep nested signal settings as constructors in the generated Python.
    values = dict(job.params)
    del values["algorithm"]
    if postprocessing.denoise_image not in steps:
        for key in postprocessing.DenoisingParams.model_fields:
            del values[key]
    if clahe.enhance_contrast not in steps:
        for key in postprocessing.ClaheParams.model_fields:
            values.pop(key, None)
    if isinstance(job.params, QuantitativeParams):
        del values["reconstruction"]
    values["trajectory_calculator"] = job.encoding.trajectory
    values["embedded_calibration"] = job.encoding.embedded_calibration
    fields = [
        "@dataclass",
        "class Settings:",
        f"    input_filename: str = {job.input_filename!r}",
    ]
    for key, value in values.items():
        kind = "str | None" if value is None else type(value).__name__
        fields.append(f"    {key}: {kind} = {value!r}")
    return "\n".join(fields)


def _definitions(source: str, nodes: list[ast.stmt]):
    """Copy functions and constants with their original decorators and comments."""
    lines = source.splitlines()
    for node in nodes:
        if isinstance(node, ast.FunctionDef):
            start = node.decorator_list[0] if node.decorator_list else node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            if isinstance(target, ast.Name) and not target.id.isupper():
                continue
            start = node
        else:
            continue
        yield "\n".join(lines[start.lineno - 1 : node.end_lineno])


def reconstruction_script(job: Job) -> str:
    mapping = job.params if isinstance(job.params, QuantitativeParams) else None
    algorithm = get_algorithm(job.algorithm)
    image_algorithm = get_algorithm(mapping.reconstruction) if mapping else algorithm
    cls = type(image_algorithm)
    solver = sys.modules[cls.__module__]
    sections = [getsource(base.ReconstructionContext)]
    helpers = []
    # Include numerical helpers imported by the solver, one module deep.
    modules = {base, preprocessing, solver, measurement}
    steps = job.params.postprocessing_steps()
    modules.update(sys.modules[step.__module__] for step in steps)
    if postprocessing.denoise_image in steps:
        modules.add(denoising)
    post = ""
    if steps:
        post = ", postprocess=(" + ", ".join(step.__name__ for step in steps) + ",)"
    if mapping:
        modules.add(signals)
        sections.extend(
            getsource(cls)
            for cls in (signals.Grid, signals.SignalParams, type(mapping.signal_model))
        )
        modules.add(sys.modules[QuantitativeParams.__module__])
    sections.append(_settings(job, steps))
    for obj in vars(solver).values():
        if isfunction(obj) and obj.__module__.startswith("mrui.reconstruction."):
            modules.add(sys.modules[obj.__module__])

    imports: list[ast.Import | ast.ImportFrom] = []
    for module in sorted(modules, key=lambda m: m.__name__.rsplit(".", 1)[-1]):
        source = getsource(module)
        nodes = ast.parse(source).body
        if module not in (base, signals, measurement):
            helpers.extend(_definitions(source, nodes))
            for obj in vars(module).values():
                if isfunction(obj) and obj.__module__ == base.__name__:
                    helpers.append(getsource(obj))
        for node in nodes:
            if isinstance(node, ast.ClassDef) and node.name == cls.__name__:
                methods = "\n\n".join(_definitions(source, node.body))
                sections.append(f"class {cls.__name__}:\n{methods}")
            elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                "mrui."
            ):
                continue
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                imports.append(node)

    sections.extend(dict.fromkeys(helpers))
    # Only Bruker archives need unpacking before MR2 can read the scan.
    if job.input_filename.lower().endswith(".zip"):
        sections.extend(
            [getsource(measurement.bruker_members), getsource(measurement.load_kdata)]
        )
    else:
        sections.append("load_kdata = KData.from_file")
    sections.extend(
        getsource(obj)
        for obj in (
            measurement.Encoding,
            measurement.trajectory,
            measurement.load_calibration,
            measurement.load_noise,
            base.reconstruct,
        )
    )
    runner = f"{cls.__name__}().run"
    if mapping:
        sections.append(f"""def run_mapping(kdata: KData, settings: Settings, context: ReconstructionContext) -> IData:
    def reconstruct_images(data: KData, ctx: ReconstructionContext) -> IData:
        return {runner}(data, settings, ctx)

    return map_series(kdata, settings, context, reconstruct_images{post})""")
        post = ""
        runner = "run_mapping"
    sections.append(f"""if __name__ == "__main__":
    settings = Settings()
    directory = Path(__file__).resolve().parent
    output = directory / "reconstruction.h5"
    if output.exists():
        raise FileExistsError(output)
    image = reconstruct(
        directory / settings.input_filename,
        settings,
        {runner}{post},
        encoding=Encoding(settings.trajectory_calculator, settings.embedded_calibration),
        needs_calibration={algorithm.requires_calibration(job.params)},
    )
    image.save_as_mr2(output)""")

    # Rename parameter types without changing comments, literals or uploaded names.
    body = "\n\n\n".join(section.rstrip() for section in sections)
    models = (*type(job.params).__mro__, *image_algorithm.params_model.__mro__)
    types = {c.__name__ for c in models if issubclass(c, base.CommonParams)}
    types.update(("ParamsT", "DenoisingParams", "ClaheParams"))
    body = tokenize.untokenize(
        token._replace(string="Settings")
        if token.type == tokenize.NAME and token.string in types
        else token
        for token in tokenize.generate_tokens(StringIO(body).readline)
    )
    used = {node.id for node in ast.walk(ast.parse(body)) if isinstance(node, ast.Name)}
    lines = []
    for node in imports:
        node.names = [name for name in node.names if (name.asname or name.name) in used]
        if node.names:
            lines.append(ast.unparse(node))
            used.difference_update(name.asname or name.name for name in node.names)
    # An unreleased MR2 archive can have the same version as the previous wheel.
    source = distribution("mrtwo").read_text("direct_url.json")
    url = json.loads(source)["url"] if source else ""
    mr2 = (
        url
        if url.startswith("https://github.com/fzimmermann89/mr2/archive/")
        else f"mrtwo=={version('mrtwo')}"
    )
    packages = ("torch", "h5py", "ismrmrd", "pypulseq")
    if mapping:
        packages += ("pydantic",)
    versions = " ".join(f"{name}=={version(name)}" for name in packages)
    return f'''"""Place the referenced files beside this script and run it with Python.
Exported from MRui {version("mrui")} with Python {sys.version.split()[0]}.
Dependencies: {mr2} {versions}
"""
from __future__ import annotations

{"\n".join(lines)}


{body}
'''
