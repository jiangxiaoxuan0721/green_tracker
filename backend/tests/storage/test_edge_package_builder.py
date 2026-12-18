"""统一上传：从单个算法包 zip 提取边缘部署包的解析测试。"""
import io
import json
import zipfile

import pytest

from storage.edge_package_builder import extract_edge_packages


def _zip_bytes(entries: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            if isinstance(data, (dict, list)):
                data = json.dumps(data, ensure_ascii=False)
            if isinstance(data, str):
                data = data.encode("utf-8")
            z.writestr(name, data)
    return buf.getvalue()


def test_extract_multi_variant_with_container_files():
    """同一 zip 同时含容器代码与 edge-manifest.json：按精度拆出全部变体。"""
    manifest = {
        "arch": "resnet50",
        "classes": ["Tomato___healthy", "Tomato___Late_blight"],
        "class_names_zh": {"Tomato___healthy": "健康"},
        "input": {"width": 224, "height": 224, "mean": [0.485, 0.456, 0.406],
                  "std": [0.229, 0.224, 0.225], "layout": "NCHW", "dtype": "float32", "color": "RGB"},
        "variants": [
            {"precision": "fp32", "format": "onnx", "backend": "cpu", "top1": 0.98},
            {"precision": "int8", "format": "onnx", "backend": "cpu", "top1": 0.96, "params_m": 6.4},
        ],
    }
    raw = _zip_bytes({
        "algorithm.yaml": "framework: python\n",
        "requirements.txt": "numpy\n",
        "src/predict.py": "app = None\n",
        "edge-manifest.json": manifest,
        "fp32/model.onnx": b"FP32-WEIGHTS",
        "int8/model.onnx": b"INT8-WEIGHTS",
        "int8/quant.json": b"{}",
    })
    stream = io.BytesIO(raw)
    extracted = extract_edge_packages(stream)

    assert extracted is not None
    assert extracted["arch"] == "resnet50"
    assert extracted["classes"] == ["Tomato___healthy", "Tomato___Late_blight"]
    assert [v["precision"] for v in extracted["variants"]] == ["fp32", "int8"]
    assert extracted["variants"][1]["params_m"] == 6.4
    assert stream.tell() == 0
    for v in extracted["variants"]:
        with zipfile.ZipFile(io.BytesIO(v["data"])) as z:
            names = set(z.namelist())
            assert "config.json" in names
            assert f"model.onnx" in names
            assert "algorithm.yaml" not in names
            cfg = json.loads(z.read("config.json"))
            assert cfg["precision"] == v["precision"]
            assert cfg["arch"] == "resnet50"
            assert cfg["input"]["mean"] == [0.485, 0.456, 0.406]


def test_extract_single_precision_with_container_files():
    """根目录 config.json + model.onnx：单精度边缘内容，只保留边缘相关文件。"""
    config = {
        "arch": "vit_b16", "precision": "fp16", "format": "onnx", "backend": "cpu",
        "classes": ["A", "B"],
        "input": {"width": 224, "height": 224},
        "top1": 0.95,
    }
    raw = _zip_bytes({
        "algorithm.yaml": "framework: onnx\n",
        "src/predict.py": "x",
        "config.json": config,
        "model.onnx": b"ONNX-WEIGHTS",
        "labels.txt": "A\nB\n",
    })
    extracted = extract_edge_packages(io.BytesIO(raw))
    assert extracted is not None
    assert extracted["arch"] == "vit_b16"
    assert len(extracted["variants"]) == 1
    v = extracted["variants"][0]
    assert v["precision"] == "fp16"
    assert v["top1"] == 0.95
    with zipfile.ZipFile(io.BytesIO(v["data"])) as z:
        assert set(z.namelist()) == {"config.json", "model.onnx", "labels.txt"}


def test_plain_container_package_is_also_edge_package():
    """普通算法包本身就是边缘部署包：不要求 edge-manifest.json，整个包复用。"""
    raw = _zip_bytes({
        "algorithm.yaml": "framework: pytorch\nmetadata:\n  model: google/vit-base-patch16-224\n  precision: FP32\n",
        "requirements.txt": "torch\n",
        "src/predict.py": "app = None\n",
        "src/labels.json": {"class_names": ["A", "B"], "image_size": 224,
                            "chinese_names": {"A": "甲"}},
    })
    stream = io.BytesIO(raw)
    extracted = extract_edge_packages(stream, "tomato-disease-vit-b16-fp32.zip")
    assert extracted is not None
    assert extracted["arch"] == "vit_b16"
    assert extracted["classes"] == ["A", "B"]
    assert extracted["class_names_zh"] == {"A": "甲"}
    assert extracted["input"]["width"] == 224
    assert extracted["input"]["mean"] == [0, 0, 0]
    assert extracted["input"]["std"] == [1, 1, 1]
    assert len(extracted["variants"]) == 1
    v = extracted["variants"][0]
    assert v["precision"] == "fp32"
    assert v["format"] == "pth"
    assert v["use_source"] is True
    assert v["file_size"] == len(raw)
    assert v["sha256"]
    assert stream.tell() == 0


def test_precision_dirs_without_manifest_are_discovered():
    """包内只要根目录有 fp32/fp16/int8 目录，就自动拆成多精度边缘包。"""
    raw = _zip_bytes({
        "algorithm.yaml": "framework: pytorch\nmetadata:\n  model: resnet50\n",
        "fp32/model.onnx": b"FP32",
        "fp16/model.onnx": b"FP16",
        "int8/model.onnx": b"INT8",
    })
    extracted = extract_edge_packages(io.BytesIO(raw), "rice.zip")
    assert extracted is not None
    assert extracted["arch"] == "resnet50"
    assert [v["precision"] for v in extracted["variants"]] == ["fp32", "fp16", "int8"]
    for v in extracted["variants"]:
        assert v["format"] == "onnx"
        with zipfile.ZipFile(io.BytesIO(v["data"])) as z:
            assert "config.json" in z.namelist()
            assert "model.onnx" in z.namelist()


def test_root_config_and_precision_dirs_are_merged():
    """根级 config.json+权重 与精度子目录共存时都要登记，精度目录优先。"""
    config = {
        "arch": "resnet50", "precision": "fp32", "format": "onnx", "backend": "cpu",
        "classes": ["A", "B"], "input": {"width": 224, "height": 224},
    }
    raw = _zip_bytes({
        "config.json": config,
        "model.onnx": b"ROOT-FP32",
        "int8/model.onnx": b"DIR-CPU-INT8",
        "fp32/model.onnx": b"DIR-FP32",
    })
    extracted = extract_edge_packages(io.BytesIO(raw), "mixed.zip")
    assert extracted is not None
    assert extracted["arch"] == "resnet50"
    assert extracted["input"]["mean"] == [0, 0, 0]
    assert extracted["input"]["std"] == [1, 1, 1]
    by_precision = {v["precision"]: v for v in extracted["variants"]}
    assert sorted(by_precision) == ["fp32", "int8"]
    # 同精度 fp32 以精度目录版本为准，而不是根级 model.onnx
    with zipfile.ZipFile(io.BytesIO(by_precision["fp32"]["data"])) as z:
        assert z.read("model.onnx") == b"DIR-FP32"
    with zipfile.ZipFile(io.BytesIO(by_precision["int8"]["data"])) as z:
        assert z.read("model.onnx") == b"DIR-CPU-INT8"
        cfg = json.loads(z.read("config.json"))
        assert cfg["input"]["mean"] == [0, 0, 0]


def test_root_config_only_kept_when_precision_dir_not_overlapping():
    """根级 fp32 与 int8 目录并存时，两者都保留（int8 不被跳过）。"""
    config = {
        "arch": "vit_b16", "precision": "fp32", "format": "onnx", "backend": "cpu",
        "classes": ["A"], "input": {"width": 224, "height": 224, "std": [0.5]},
    }
    raw = _zip_bytes({
        "config.json": config,
        "model.onnx": b"ROOT-FP32",
        "int8/model.onnx": b"DIR-INT8",
    })
    extracted = extract_edge_packages(io.BytesIO(raw), "mixed.zip")
    assert extracted is not None
    assert sorted(v["precision"] for v in extracted["variants"]) == ["fp32", "int8"]
    assert extracted["input"]["std"] == [0.5]
    assert extracted["input"]["mean"] == [0, 0, 0]


def test_extract_invalid_manifest_raises():
    raw = _zip_bytes({"edge-manifest.json": {"arch": "resnet50"}})
    with pytest.raises(ValueError):
        extract_edge_packages(io.BytesIO(raw))
