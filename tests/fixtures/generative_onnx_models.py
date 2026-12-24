# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Generative engine ONNX contract fixtures
"""Build the ONNX graphs that exercise the native generative engine contract.

These are not trained models and say nothing about soundscape quality. Each graph
is the smallest valid ONNX model that drives one branch of
``fluctara_audio::generative::GenerativeEngine::generate``: a bounded valid
output, non-finite output, a missing output name, a mismatched input name, a
non-float output, an empty output, and a file that is not a model.

The graphs are encoded directly as ONNX protocol buffers (``onnx.proto`` IR
version 8, default-domain opset 17) so no model toolkit dependency is needed.
The committed files in ``tests/fixtures/generative/`` must equal this module's
output; ``tests/unit/test_generative_onnx_fixtures.py`` enforces that.

Run ``python -m tests.fixtures.generative_onnx_models`` from the repository root
to regenerate them.
"""

from __future__ import annotations

import platform
import struct
import sys
from pathlib import Path


def host_lacks_onnx_instructions() -> bool:
    """Check Linux x86-64 CPU flags independently of the native runtime guard."""
    if sys.platform != "linux" or platform.machine() != "x86_64":
        return False
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("flags"):
            return "avx2" not in line.split()
    raise AssertionError("No x86 CPU flags reported")


LATENT_DIM = 16
"""Latent width every fixture graph accepts."""

TILE_REPEATS = 50
"""Valid graph output length is ``LATENT_DIM * TILE_REPEATS`` = 800 samples."""

FIXTURE_DIRECTORY = Path(__file__).parent / "generative"
"""Committed location read by the Rust and Python tests."""

_FLOAT = 1
_INT64 = 7
_DOUBLE = 11
_ATTRIBUTE_INT = 2


def _varint(value: int) -> bytes:
    """Encode a non-negative integer as a protobuf base-128 varint.

    Every field these graphs use (sizes, dimensions, enum values) is non-negative.
    """
    encoded = bytearray()
    while True:
        low, value = value & 0x7F, value >> 7
        encoded.append(low | 0x80 if value else low)
        if not value:
            return bytes(encoded)


def _integer(field: int, value: int) -> bytes:
    """Encode one varint field."""
    return _varint(field << 3) + _varint(value)


def _message(field: int, payload: bytes) -> bytes:
    """Encode one length-delimited field: a nested message, string or bytes."""
    return _varint(field << 3 | 2) + _varint(len(payload)) + payload


def _text(field: int, value: str) -> bytes:
    """Encode one UTF-8 string field."""
    return _message(field, value.encode("utf-8"))


def _value_info(name: str, element_type: int, dims: tuple[int, ...]) -> bytes:
    """Describe a graph input or output tensor (``ValueInfoProto``)."""
    shape = b"".join(_message(1, _integer(1, dim)) for dim in dims)
    tensor = _integer(1, element_type) + _message(2, shape)
    return _text(1, name) + _message(2, _message(1, tensor))


def _int64_tensor(name: str, values: tuple[int, ...]) -> bytes:
    """Encode a one-dimensional int64 initializer (``TensorProto``)."""
    raw = b"".join(struct.pack("<q", value) for value in values)
    return _integer(1, len(values)) + _integer(2, _INT64) + _text(8, name) + _message(9, raw)


def _node(op_type: str, inputs: tuple[str, ...], output: str, attributes: bytes = b"") -> bytes:
    """Encode one operator node (``NodeProto``) with a single output."""
    encoded = b"".join(_text(1, name) for name in inputs)
    return (
        encoded
        + _text(2, output)
        + _text(3, f"{op_type.lower()}_{output}")
        + _text(4, op_type)
        + attributes
    )


def _model(
    nodes: tuple[bytes, ...],
    *,
    initializers: tuple[bytes, ...] = (),
    input_name: str = "input",
    output_name: str = "output",
    output_type: int = _FLOAT,
    output_dims: tuple[int, ...] = (1, LATENT_DIM),
) -> bytes:
    """Wrap nodes into a complete ``ModelProto`` with one float input and one output."""
    graph = (
        b"".join(_message(1, node) for node in nodes)
        + _text(2, "generative_contract")
        + b"".join(_message(5, tensor) for tensor in initializers)
        + _message(11, _value_info(input_name, _FLOAT, (1, LATENT_DIM)))
        + _message(12, _value_info(output_name, output_type, output_dims))
    )
    opset = _integer(2, 17)
    return (
        _integer(1, 8)
        + _text(2, "fluctara-contract-fixtures")
        + _message(7, graph)
        + _message(8, opset)
    )


def build_fixtures() -> dict[str, bytes]:
    """Return every fixture file name with its exact bytes.

    Returns
    -------
    dict of str to bytes
        ``tile_tanh.onnx`` returns ``tanh`` of the latent repeated 50 times (800
        finite samples in [-1, 1]); ``log_zero.onnx`` returns ``log(x - x)``, all
        negative infinity; ``renamed_output.onnx`` names its output ``audio``;
        ``renamed_input.onnx`` expects an input named ``latent``;
        ``double_output.onnx`` returns float64; ``empty_output.onnx`` returns a
        ``[1, 0]`` tensor; ``not_a_model.onnx`` is plain text.
    """
    return {
        "tile_tanh.onnx": _model(
            (
                _node("Tile", ("input", "repeats"), "tiled"),
                _node("Tanh", ("tiled",), "output"),
            ),
            initializers=(_int64_tensor("repeats", (1, TILE_REPEATS)),),
            output_dims=(1, LATENT_DIM * TILE_REPEATS),
        ),
        "log_zero.onnx": _model(
            (
                _node("Sub", ("input", "input"), "zero"),
                _node("Log", ("zero",), "output"),
            )
        ),
        "renamed_output.onnx": _model((_node("Tanh", ("input",), "audio"),), output_name="audio"),
        "renamed_input.onnx": _model((_node("Tanh", ("latent",), "output"),), input_name="latent"),
        "double_output.onnx": _model(
            (
                _node(
                    "Cast",
                    ("input",),
                    "output",
                    _message(
                        5, _text(1, "to") + _integer(3, _DOUBLE) + _integer(20, _ATTRIBUTE_INT)
                    ),
                ),
            ),
            output_type=_DOUBLE,
        ),
        "empty_output.onnx": _model(
            (_node("Slice", ("input", "starts", "ends", "axes"), "output"),),
            initializers=(
                _int64_tensor("starts", (0,)),
                _int64_tensor("ends", (0,)),
                _int64_tensor("axes", (1,)),
            ),
            output_dims=(1, 0),
        ),
        "not_a_model.onnx": b"This file is deliberately not an ONNX model.\n",
    }


def write_fixtures(directory: Path = FIXTURE_DIRECTORY) -> list[Path]:
    """Write every fixture into ``directory`` and return the written paths."""
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for name, data in sorted(build_fixtures().items()):
        path = directory / name
        path.write_bytes(data)
        written.append(path)
    return written


if __name__ == "__main__":
    for written_path in write_fixtures():
        print(written_path)
