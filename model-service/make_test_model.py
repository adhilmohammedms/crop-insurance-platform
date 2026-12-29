"""
Writes two tiny stand-in models for automated tests: python make_test_model.py <folder>

They only look at colour (bluish pixels = flood, greenish or reddish = crop, dark = outside), so they are
NOT flood detectors. They exist because the real weights may not be published (see models/README.md) and
the tests need something that behaves like them. Results made with them are labelled as a test model.
"""
import json
import sys
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

CLASSES = {"0": "healthy_corn", "1": "storm_damage", "2": "flood_damage", "3": "out_of_field_area"}


def build(path: Path, name: str) -> None:
    #                 R     G     B
    weights = np.array([[20., 20., -20.],    # crop
                        [0., 0., 0.],        # storm: never wins
                        [-20., -10., 40.],   # flood
                        [-30., -30., -30.]], dtype=np.float32).reshape(4, 3, 1, 1)
    bias = np.array([0., -50., 0., 12.], dtype=np.float32)
    graph = helper.make_graph(
        [helper.make_node("Conv", ["input", "w", "b"], ["logits"]),
         helper.make_node("Softmax", ["logits"], ["probabilities"], axis=1)],
        name,
        [helper.make_tensor_value_info("input", TensorProto.FLOAT, [1, 3, 512, 512])],
        [helper.make_tensor_value_info("probabilities", TensorProto.FLOAT, [1, 4, 512, 512])],
        [numpy_helper.from_array(weights, "w"), numpy_helper.from_array(bias, "b")],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 9
    helper.set_model_props(model, {k: json.dumps(v) for k, v in {
        "model_type": "Segmentor", "class_names": CLASSES, "resolution": 10, "tiles_size": 512,
        "tiles_overlap": 50, "seg_thresh": 0.5, "seg_small_segment": 11, "model_version": "test-model",
        "test_model": True}.items()})
    onnx.checker.check_model(model)
    onnx.save(model, str(path))


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    for kind in ("infrared", "colour"):
        target = folder / f"flood_{kind}.onnx"
        if target.exists():
            sys.exit(f"{target} already exists, not replacing it")
        build(target, kind)
        print("wrote", target)
