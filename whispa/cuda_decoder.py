"""Optional fixed-shape decoder for the stock Parakeet TDT CUDA export."""

from copy import copy
from pathlib import Path

import numpy as np


def accelerated_asr(asr):
    # Keep the original adapter intact for timestamps, background jobs and retries.
    path = asr._decoder_joint._model_path
    if Path(path).name != "decoder_joint-model.onnx" or asr._vocab_size != 8193:
        return None
    decoder = _Decoder(path, asr._blank_idx, asr._vocab_size)
    fast = copy(asr)
    # Let onnx-asr handle blank tokens, durations and detokenization as usual.
    fast._create_state = decoder.reset
    fast._decode = decoder.decode
    return fast


class _Decoder:
    """State indices are valid only during one serialized recognition call."""

    def __init__(self, path, blank, vocab):
        import onnxruntime as ort

        self.blank, self.vocab = blank, vocab
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        opts.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
        self.session = ort.InferenceSession(path, opts, providers=[
            ("CUDAExecutionProvider", {"enable_cuda_graph": "1"})])
        inputs = {x.name: x.shape for x in self.session.get_inputs()}
        if (inputs["encoder_outputs"][1] != 1024 or
                any(inputs[f"input_states_{i}"][::2] != [2, 640] for i in (1, 2)) or
                self.session.get_outputs()[0].shape[-1] != 8198):
            raise ValueError("Unexpected Parakeet decoder dimensions")

        def gpu(array):
            return ort.OrtValue.ortvalue_from_numpy(array, "cuda", 0)

        self.zero = np.zeros((2, 1, 640), np.float32)
        self.states = [[gpu(self.zero), gpu(self.zero)] for _ in range(2)]
        self.frame = gpu(np.zeros((1, 1024, 1), np.float32))
        self.target = gpu(np.array([[blank]], np.int32))
        self.length = gpu(np.array([1], np.int32))
        self.output = gpu(np.zeros((1, 1, 1, 8198), np.float32))
        self.runs = []
        for index in range(2):
            binding = self.session.io_binding()
            binding.bind_ortvalue_input("encoder_outputs", self.frame)
            binding.bind_ortvalue_input("targets", self.target)
            binding.bind_ortvalue_input("target_length", self.length)
            for i in range(2):
                binding.bind_ortvalue_input(f"input_states_{i+1}", self.states[index][i])
                binding.bind_ortvalue_output(f"output_states_{i+1}", self.states[1-index][i])
            binding.bind_ortvalue_output("outputs", self.output)
            options = ort.RunOptions()
            options.add_run_config_entry("gpu_graph_id", str(index))
            self.session.run_with_iobinding(binding, options)
            self.runs.append((binding, options))

    def reset(self):
        for state in self.states[0]:
            state.update_inplace(self.zero)
        self.last_token = self.last_frame = None
        return 0

    def decode(self, tokens, state, frame):
        token = tokens[-1] if tokens else self.blank
        if token != self.last_token:
            self.target.update_inplace(np.array([[token]], np.int32))
            self.last_token = token
        if frame.ctypes.data != self.last_frame:
            self.frame.update_inplace(np.ascontiguousarray(frame.reshape(1, 1024, 1)))
            self.last_frame = frame.ctypes.data
        self.session.run_with_iobinding(*self.runs[state])
        scores = self.output.numpy().reshape(-1)
        return scores[:self.vocab], int(scores[self.vocab:].argmax()), 1 - state
