"""Replace Kokoro's 20-point STFT with a bank of equivalent FIR filters."""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

import numpy as np


def _filters(window: np.ndarray) -> np.ndarray:
    """Measure the runtime's actual transform on each unit impulse.

    Kokoro uses the sign of tiny imaginary components to calculate phase.
    Ideal sin/cos coefficients change those signs and the voice's loudness.
    """
    import onnxruntime as ort
    from onnx import helper as h, numpy_helper as nh, TensorProto

    node = h.make_node("STFT", ["x", "step", "window", "length"], ["y"], onesided=1)
    graph = h.make_graph(
        [node], "basis", [h.make_tensor_value_info("x", TensorProto.FLOAT, [20, 20])],
        [h.make_tensor_value_info("y", TensorProto.FLOAT, [20, 1, 11, 2])],
        [nh.from_array(np.int64(5), "step"), nh.from_array(window, "window"),
         nh.from_array(np.int64(20), "length")])
    model = h.make_model(graph, opset_imports=[h.make_opsetid("", 17)], ir_version=9)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    session = ort.InferenceSession(model.SerializeToString(), opts, providers=["CPUExecutionProvider"])
    basis = session.run(None, {"x": np.eye(20, dtype=np.float32)})[0]
    return basis.reshape(20, 22).T.copy().reshape(22, 1, 20)


def optimize(model) -> bool:
    """Only handle the known real, unbatched-channel Kokoro export."""
    from onnx import helper as h, numpy_helper as nh

    graph = model.graph
    nodes = [(i, n) for i, n in enumerate(graph.node) if n.op_type == "STFT"]
    if len(nodes) != 1:
        return False
    i, node = nodes[0]
    if (node.name != "/decoder/decoder/generator/STFT" or len(node.input) != 4
            or any(a.name == "onesided" and not a.i for a in node.attribute)):
        return False
    values = {w.name: nh.to_array(w) for w in graph.initializer if w.name in node.input[1:]}
    if len(values) != 3:
        return False
    step, window, length = (values[name] for name in node.input[1:])
    if step.item() != 5 or length.item() != 20 or window.shape != (20,) or window.dtype != np.float32:
        return False
    graph.initializer.extend([
        nh.from_array(_filters(window), "murmr_filters"),
        nh.from_array(np.array([1], np.int64), "murmr_axis"),
        nh.from_array(np.array([0, -1, 11, 2], np.int64), "murmr_shape"),
    ])
    # [batch, samples] -> [batch, 22, frames] -> [batch, frames, 11, real/imag]
    ops = [
        h.make_node("Unsqueeze", [node.input[0], "murmr_axis"], ["murmr_signal"]),
        h.make_node("Conv", ["murmr_signal", "murmr_filters"], ["murmr_bins"], strides=[5]),
        h.make_node("Transpose", ["murmr_bins"], ["murmr_frames"], perm=[0, 2, 1]),
        h.make_node("Reshape", ["murmr_frames", "murmr_shape"], [node.output[0]]),
    ]
    del graph.node[i]
    for op in reversed(ops):
        graph.node.insert(i, op)
    return True


def optimized_path(source: Path, cache: Path) -> Path:
    """Build once per model revision and runtime. Never change the downloaded model."""
    import onnxruntime as ort

    stat = source.stat()
    key = f"v1:{source.resolve()}:{stat.st_size}:{stat.st_mtime_ns}:{ort.__version__}"
    target = cache / (hashlib.sha256(key.encode()).hexdigest()[:24] + ".onnx")
    if target.is_file():
        return target
    import onnx

    model = onnx.load(str(source), load_external_data=False)
    if any(w.data_location == onnx.TensorProto.EXTERNAL for w in model.graph.initializer):
        return source
    if not optimize(model):
        return source
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=cache, delete=False) as f:
        temp = Path(f.name)
    try:
        onnx.save(model, str(temp))
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return target
