import numpy as np
import onnx
import onnxruntime as ort
from onnx import TensorProto, helper as h, numpy_helper as nh

from whispa.tts_model import optimized_path


def model(step=5):
    node = h.make_node("STFT", ["x", "step", "window", "length"], ["y"],
                       name="/decoder/decoder/generator/STFT", onesided=1)
    graph = h.make_graph(
        [node], "test",
        [h.make_tensor_value_info("x", TensorProto.FLOAT, [None, None])],
        [h.make_tensor_value_info("y", TensorProto.FLOAT, [None, None, 11, 2])],
        [nh.from_array(np.int64(step), "step"),
         nh.from_array(np.hanning(21)[:-1].astype(np.float32), "window"),
         nh.from_array(np.int64(20), "length")])
    return h.make_model(graph, opset_imports=[h.make_opsetid("", 17)], ir_version=9)


def test_filter_bank_matches_runtime(tmp_path, monkeypatch):
    source = tmp_path / "model.onnx"
    cache = tmp_path / "cache"
    onnx.save(model(), str(source))
    original = source.read_bytes()
    path = optimized_path(source, cache)
    assert source != path and source.read_bytes() == original
    onnx.checker.check_model(str(path))
    sessions = [ort.InferenceSession(str(p), providers=["CPUExecutionProvider"])
                for p in (source, path)]
    rng = np.random.default_rng(42)
    for shape in [(1, 20), (2, 133), (1, 2400)]:
        x = rng.standard_normal(shape).astype(np.float32)
        before, after = [s.run(None, {"x": x})[0] for s in sessions]
        np.testing.assert_allclose(before, after, atol=3e-5)
    monkeypatch.setattr(onnx, "load", None)
    assert optimized_path(source, cache) == path


def test_unknown_stride_keeps_original(tmp_path):
    source = tmp_path / "model.onnx"
    onnx.save(model(step=4), str(source))
    assert optimized_path(source, tmp_path / "cache") == source


def test_failed_warmup_uses_stock_model(tmp_path, monkeypatch):
    import huggingface_hub
    from whispa import asr, speak, tts_model

    tokenizer = tmp_path / "tokenizer.json"
    tokenizer.write_text('{"model":{"vocab":{}}}')
    monkeypatch.setattr(huggingface_hub, "try_to_load_from_cache",
                        lambda repo, name: str(tmp_path / name))
    monkeypatch.setattr(asr, "select_providers", lambda device: (["CPUExecutionProvider"], "CPU"))
    monkeypatch.setattr(speak, "Espeak", object)
    monkeypatch.setattr(tts_model, "optimized_path", lambda source, cache: tmp_path / "fast")
    monkeypatch.setattr(ort, "InferenceSession", lambda path, opts, providers: path)
    monkeypatch.setattr(speak.Kokoro, "tokens", lambda self, text: [1])
    warmups = iter([np.array([np.nan]), np.ones(3)])
    monkeypatch.setattr(speak.Kokoro, "synth", lambda self, *args: next(warmups))
    engine = speak.Kokoro()
    assert not engine.optimized and engine._run_options is None
    assert engine.session == str(tmp_path / speak.MODEL_CPU)


def test_mac_pairs_preserve_order_and_stop(monkeypatch):
    import threading
    from whispa import speak

    monkeypatch.setattr(speak.sys, "platform", "darwin")
    monkeypatch.setattr(speak.platform, "machine", lambda: "arm64")
    second_ready = threading.Event()
    calls = []

    class Engine:
        optimized = True
        backend = "CPU"

        def voice(self, name):
            self.loaded = name

        def synth(self, tokens, name, speed):
            assert self.loaded == name
            calls.append(tokens[0])
            if tokens[0] == 1:
                assert second_ready.wait(2)
            else:
                second_ready.set()
            return tokens[0]

    active = True
    audio = speak.synth_pieces(Engine(), [[1]*110, [2]*119, [3]], "af_heart", 1, lambda: active)
    assert next(audio) == 1
    assert next(audio) == 2
    active = False
    assert list(audio) == []
    assert sorted(calls) == [1, 2]


def test_mac_long_chunks_stay_serial(monkeypatch):
    from whispa import speak

    monkeypatch.setattr(speak.sys, "platform", "darwin")
    monkeypatch.setattr(speak.platform, "machine", lambda: "arm64")

    class Engine:
        optimized = True
        backend = "CPU"

        def synth(self, tokens, name, speed):
            return tokens[0]

    pieces = [[1]*121, [2]*120, [3]*400]
    assert list(speak.synth_pieces(Engine(), pieces, "af_heart", 1)) == [1, 2, 3]
