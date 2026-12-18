# 任务书 · 成员 B：本地模型与轻量化

仓库：本地工作目录（可复用 `D:\workspace\rice_disease` 的数据集与训练代码），产出上传到 `green_tracker` 平台。

## 目标

产出两组模型各三个精度档位的边缘部署包，按契约打包并上传平台，同时给出每个版本的精度与规模数据，供成员 D 做对比实验。

| 角色 | 架构 | 数据集 | 类别数 |
|---|---|---|---|
| 轻量对照端 | ResNet50（25.6M） | 现有水稻病害数据集 | 4 |
| 大模型端 | ViT-B/16（86M） | PlantVillage 番茄子集 | 10 |

两组模型任务难度不同，精度数字不可横向比较，这是实验设计的既定前提，报告里按此表述。

## 开工前先读

- 《契约约定.md》C1、C2、C5
- `D:\workspace\rice_disease\src\train.py`、`src\predict.py`：现有 ResNet50 的网络定义与类别映射
- `D:\workspace\rice_disease\algorithm.yaml`：算法包清单写法
- 成员 A 提供的上传接口自测记录（确认字段与鉴权方式）

## 任务 1：ResNet50 三个精度版本

现有权重 `D:\workspace\rice_disease\rice_disease_model_best.pth`（FP32，94 MB，4 类：Blast / Bacterialblight / Brownspot / Tungro）已可用，不需要重新训练。

1. 从 `src/predict.py` 的 `RiceDiseaseClassifier` 类定义重建网络并加载权重，确认在测试集上的准确率与 `training_history.json` 记录一致
2. 导出 ONNX：`torch.onnx.export`，`opset_version=17`，输入 shape 固定 `[1, 3, 224, 224]`（边缘端单张推理，不开动态 batch），`do_constant_folding=True`
3. 产出三个版本：

| precision | 做法 |
|---|---|
| `fp32` | 直接导出的 ONNX |
| `fp16` | 用 `onnxconverter_common.float16.convert_float_to_float16` 转换，或 `torch.onnx.export` 前把模型 `.half()` 后导出 |
| `int8` | `onnxruntime.quantization.quantize_static`，校准集从训练集随机抽 100–200 张 |

INT8 量化参数：

```python
quantize_static(
    model_input="model_fp32.onnx",
    model_output="model_int8.onnx",
    calibration_data_reader=CalibReader(...),   # 逐张喂入预处理后的张量
    quant_format=QuantFormat.QDQ,
    activation_type=QuantType.QUInt8,
    weight_type=QuantType.QInt8,
    per_channel=True,
    calibrate_method=CalibrationMethod.MinMax,
)
```

4. 每个版本在固定测试集上评一次：Top-1、宏平均 F1、各类别精确率/召回率/F1、混淆矩阵。测试集划分与训练时一致（8:1:1 分层，seed 42），不要重新划分

## 任务 2：ViT-B/16 训练

数据来源：PlantVillage（Hughes & Salathé, 2015），优先从 Mendeley 官方仓库下载 `https://data.mendeley.com/datasets/tywbtsjrjv/1`；不可访问时用 Hugging Face 或 Kaggle 的镜像，并在报告中写明实际来源。

只保留 10 个番茄类别目录，其余 28 类丢弃：

```
Tomato___Bacterial_spot
Tomato___Early_blight
Tomato___Late_blight
Tomato___Leaf_Mold
Tomato___Septoria_leaf_spot
Tomato___Spider_mites Two-spotted_spider_mite
Tomato___Target_Spot
Tomato___Tomato_Yellow_Leaf_Curl_Virus
Tomato___Tomato_mosaic_virus
Tomato___healthy
```

目录名以实际下载结果为准（含空格的 `Spider_mites` 一项尤其注意），按实际目录名建立映射，不要按记忆中的拼写硬编码。

预处理：224×224，ImageNet 归一化（mean `[0.485, 0.456, 0.406]`，std `[0.229, 0.224, 0.225]`）。训练集增强：随机水平翻转、随机旋转 ±15°、随机裁剪；验证集与测试集只做中心裁剪。

划分：8:1:1 分层，固定随机种子 42，生成并保存 `class_to_idx.json`。

模型：`google/vit-base-patch16-224`（Hugging Face）或 `timm` 的 `vit_base_patch16_224.augreg_in21k`，加载 ImageNet 预训练权重，分类头替换为 10 类。

两阶段微调：

| 阶段 | 训练范围 | 学习率 | 轮数 | 其他 |
|---|---|---|---|---|
| 一 | 冻结主干，只训分类头 | 1e-3 | 3 | AdamW，weight decay 0.01，batch 32 |
| 二 | 解冻最后 3 个 Transformer 编码器块（共 12 块） | 1e-4 | 至验证集收敛，最多 15 | 余弦衰减，warmup 比例 0.1 |

只解冻最后 3 块而不是全参微调，是为了避免小数据集上冲毁预训练特征。保存验证集宏平均 F1 最高的检查点。

训练结束后按任务 1 的同样方式导出 FP32 / FP16 / INT8 三个 ONNX 版本，INT8 校准集从番茄训练集抽取。

## 任务 3：结构化剪枝（条件性任务）

剪枝会改变网络结构，剪完精度下降，必须微调恢复，因此需要训练代码与数据集——这正是放在本地做的原因。

做法：用 `torch-pruning` 或 `torch.nn.utils.prune` 的结构化剪枝，对 ViT-B/16 的 MLP 通道或注意力头做 30%–50% 剪枝，剪后以 1e-4 学习率微调 3–5 个 epoch 恢复精度。

执行条件：任务 1、2 全部完成且成员 D 的 benchmark 脚本已能跑通。若周期紧张，剪枝改为报告中的原理分析与适用性讨论，不产出剪枝版本——量化和剪枝同时铺开会让实验矩阵失控。

若产出剪枝版本，精度档位仍标 `fp32` / `fp16` / `int8`，剪枝信息写入 `config.json` 的额外字段 `pruned_ratio` 与 `pruned_params_m`，并在 manifest 的 `notes` 中说明。

## 任务 4：打包与上传

按契约 C2 打包，平台只有一个上传入口 `POST /api/algorithms/upload`（算法广场上传 ZIP 即可）：**上传的算法包本身就是边缘部署包，不需要另外打一套边缘包，也不需要单独调用已移除的 `/edge/packages` 接口**。平台会用同一个 ZIP 构建云端容器，并直接把同一份 ZIP 登记为边缘部署包供客户端真实下载。

按 `docs/features/algorithm_development_guide.md` 的容器结构打包即可：ZIP 根目录放 `algorithm.yaml`、`requirements.txt`、`src/` 和真实权重（如 `model.onnx`）。如果一个算法包要同时提供三个精度，在根目录加 `fp32/`、`fp16/`、`int8/` 三个子目录，各目录放对应精度的真实 `model.onnx`；平台会自动识别并拆分各精度变体、默认部署精度最高的 `fp32`，无需 `edge-manifest.json`。包内可放 `labels.json` 或 `config.json` 提供类别名/中文名/图像尺寸/`mean`/`std`/`layout`/`dtype` 等预处理信息；这些预处理字段可省略，平台会补齐默认值（`width=224`/`height=224`/`mean=[0,0,0]`/`std=[1,1,1]`/`layout=NCHW`/`dtype=float32`/`color=RGB`，即不做归一化）。只有训练确实采用非默认预处理（如 ImageNet 均值方差）时才必须写明。`top1`、`macro_f1`、`latency_ms_ref` 等指标非必填，未评测留空，平台显示「未报告」。ZIP 内路径使用 `/`、JSON 用 UTF-8 无 BOM，不放入符号链接或 OS 专有二进制，Windows/Linux 打包结果可直接互通。

```bash
cd build/vit_b16 && zip -r ../../dist/vit_b16_algorithm.zip .   # 根目录含 algorithm.yaml/requirements.txt/src + 可选 fp32/ fp16/ int8/ 目录
```

`class_names_zh` 至少覆盖两组模型的全部类别（可从 `labels.json` 或 `edge-manifest.json` 提供）：

- 水稻：Blast 稻瘟病、Bacterialblight 白叶枯病、Brownspot 褐斑病、Tungro 病毒病
- 番茄：细菌性斑点病、早疫病、晚疫病、叶霉病、Septoria 叶斑病、红蜘蛛、靶斑病、黄化曲叶病毒病、花叶病毒病、健康

上传前本地校验（必须用真实权重，禁止用占位文本）：每个精度目录的 `model.onnx` 能被 `onnxruntime.InferenceSession(..., providers=["CPUExecutionProvider"])` 在 CPU 上加载并跑通一次推理；`classes` 长度等于模型输出维度且顺序与训练 `class_to_idx.json` 一致；若使用非默认预处理，`input` 参数必须与训练一致并写入包内，否则确认可接受平台默认无归一化；ZIP 根目录包含 `algorithm.yaml` 和 `src/`（多精度时含 `fp32/`、`fp16/`、`int8/`）。上传成功后用 `GET /api/algorithms/{algorithm_id}/edge/manifest` 确认精度条目齐全，并实际调用 `download_url` 下载验证可得真实算法包/变体，再用 `onnxruntime` 加载下载所得包。

## 任务 5：数据交付给成员 D

为每个版本提供：

| 数据 | 说明 |
|---|---|
| 测试集精度 | Top-1、宏平均 F1、混淆矩阵图 |
| 测试集样本数 | 实际参与评测的样本数，两组模型不同 |
| 模型规模 | 参数量（M）、计算量（GFLOPs，用 `thop` 或 `fvcore` 测）、ONNX 文件大小 |
| 推理基准 | 在开发机上用 `onnxruntime` 跑一次单张延迟，供 D 核对口径 |

精度数据按契约 C5 的 `accuracy` 字段结构交付，延迟与内存由 D 在目标设备上统一测，你提供的开发机数据只作参考。

---

## 交付物

1. 两组模型 × 三个精度档位共 6 个边缘部署包（已上传平台）
2. 训练与导出脚本：数据下载与划分、ViT-B/16 微调、ONNX 导出、FP16 转换、INT8 量化、打包、上传
3. `class_to_idx.json`（番茄 10 类）、两组模型的测试集划分索引文件
4. 精度报告：每个版本的 Top-1、宏平均 F1、各类别指标、混淆矩阵
5. 规模数据表：参数量、计算量、文件大小
6. 剪枝版本或剪枝适用性分析

## 验收标准

- 6 个包均能通过平台 manifest 接口查到，`sha256` 与本地文件一致
- 每个包用 `onnxruntime` 在本地能加载并推理，输出维度等于类别数
- INT8 版本的 Top-1 相对 FP32 下降不超过 2 个百分点；超过时说明原因并保留数据，不做人工挑选
- `config.json` 与 manifest 对应条目的 `input`、`classes` 完全一致
- 训练与导出脚本在干净环境下可重复运行，随机种子固定
- 番茄数据集的类别数以实际目录为准，报告中写明实际样本数与各类别分布

## 边界

- 不修改 `D:\workspace\rice_disease` 的现有算法包（云端在运行），新增内容放在独立目录
- 不在平台侧做任何处理，平台不持有数据集
- 不改动类别定义与数据集划分口径，划分一经确定即固定，供 D 复现
- 不承担客户端加载与边缘推理实现，那部分由成员 C 完成
- 不做知识蒸馏与低秩适配的实验实现，报告中的原理分析由 D 整合
