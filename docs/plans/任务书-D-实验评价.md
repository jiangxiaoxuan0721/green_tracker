# 任务书 · 成员 D：实验评价与报告

仓库：`green-tracker-client`（benchmark 脚本放 `tools/benchmark/`，不随客户端打包分发）+ 课程设计目录。

## 目标

用统一口径跑完 6 组对比实验，产出可复现的数据、图表与课程设计报告。评价的是「部署策略」之间的差异，不是模型精度上限——这一条决定了所有分析口径。

## 开工前先读

- 《契约约定.md》C5（benchmark 记录格式），以及 C2 的 `config.json` 结构
- 成员 C 的 `inference/engine.py` 与 `inference/metrics.py` 接口
- 成员 B 的精度报告与测试集划分索引文件
- 任务书原文 `任务书.md`，报告章节需逐项对应其五项任务

## 依赖

B 的 6 个边缘部署包与测试集划分、C 的 `inference` 包与 `measure_*` 函数、A 的平台接口（仅场景验证用到）。

---

## 任务 1：benchmark 脚本

`green-tracker-client/tools/benchmark/run_benchmark.py`，命令行：

```bash
python tools/benchmark/run_benchmark.py \
  --models resnet50:fp32 resnet50:fp16 resnet50:int8 \
           vit_b16:fp32 vit_b16:fp16 vit_b16:int8 \
  --images /path/to/test_images \
  --labels /path/to/test_labels.json \
  --warmup 10 --repeat 100 --threads 4 \
  --out results/benchmark.jsonl
```

要求：

1. 通过 `inference.engine.get_engine()` 与 `InferenceEngine.load/predict` 调用，不走 MQTT、不走 UI
2. 每组实验前重新加载模型，测完卸载，避免上一组的内存残留影响下一组
3. 延迟口径固定：预热 10 次不计入，正式测量 100 次，报告 mean / p50 / p95 / min / max，延迟为单张端到端（含预处理）
4. 内存口径：加载前 RSS、推理期峰值 RSS（用后台线程每 20 ms 采样一次 `psutil.Process().memory_info().rss`，取最大值）
5. 吞吐 = 1000 / mean_latency_ms
6. 精度：在同一批测试图像上跑完整推理，统计 Top-1 与宏平均 F1，记录实际样本数。测试集与 B 的划分一致，用 B 提供的索引文件，不重新划分
7. 模型文件大小取本地 `model.onnx` 的实际字节数
8. 功耗：`psutil.sensors_battery()` 在笔记本上可读到放电功率时记录，否则填 `null` 并在 `notes` 写明原因，不用估算值
9. 每组一行 JSON 追加写入 `results/benchmark.jsonl`，格式严格按契约 C5
10. 脚本可重复运行，同一 `--run-id` 下重复运行会追加新行，需在分析前按 `run_id` 去重

同时输出 `results/summary.csv`，列为：`arch, precision, format, params_m, flops_g, model_size_mb, top1, macro_f1, latency_mean_ms, latency_p95_ms, fps, rss_peak_mb, power_mean_w, test_samples`，供制表与绘图。

## 任务 2：跑完 6 组实验

变量只有两个：模型规模（`resnet50` / `vit_b16`）× 量化精度（`fp32` / `fp16` / `int8`）。推理后端固定 `cpu`，不作为变量。

实验编号固定为：

| 编号 | arch | precision |
|---|---|---|
| R50-FP32 | resnet50 | fp32 |
| R50-FP16 | resnet50 | fp16 |
| R50-INT8 | resnet50 | int8 |
| ViTB-FP32 | vit_b16 | fp32 |
| ViTB-FP16 | vit_b16 | fp16 |
| ViTB-INT8 | vit_b16 | int8 |

设备信息（型号、内存、系统、Python 与 onnxruntime 版本、线程数）写入每条记录的 `device` 与 `protocol` 字段。

若最终有 RK3588 等真实边缘设备，脚本不改，直接在设备上再跑一遍，用不同 `run_id` 区分，两批数据分开呈现，不混在一张表里。

## 任务 3：数据分析

必须处理的三条口径问题：

1. **精度不可横比**。ResNet50 是 4 类水稻、ViT-B/16 是 10 类番茄，任务难度不同。精度只在同一模型内部做 FP32 / FP16 / INT8 的纵向对比（看量化后精度保持了多少），跨模型只比推理速度与资源消耗。报告里不出现「ViT-B 精度高于 ResNet50」这类结论。

2. **FP16 + CPU 可能只有体积收益**。x86 与 Arm 的 CPU 对 FP16 的支持差异大，若出现「文件减半但延迟未降甚至略升」，如实记录并分析原因（指令集与算子实现），不作为无效数据剔除。这是本课题的分析增量之一。

3. **压缩收益的参照系**。量化收益用「相对同架构 FP32 的变化」表达（延迟下降百分比、体积压缩比、精度下降百分点），不用绝对值跨架构比较。

产出四张图：

| 图 | 内容 |
|---|---|
| 图 1 | 各组延迟（mean 与 P95）柱状图，按模型分组 |
| 图 2 | 模型体积与延迟的散点图，标注精度档位 |
| 图 3 | 精度保持率折线图：横轴精度档位，纵轴为相对 FP32 的 Top-1 保持比例，两条线对应两个模型 |
| 图 4 | 内存峰值堆叠图：模型加载前后 RSS 与推理期增量 |

产出三张表：实验结果总表、精度与规模表、资源占用表。

## 任务 4：场景验证

在 GTClient 上跑通完整闭环并记录：

1. 采集图像 → 本地预处理 → 本地推理 → 置信度超阈值触发本地告警 → 图片与推理结果上传平台
2. 记录改造前后的差异：上传数据量（原始图片全量上传 vs 携带推理结果）、响应延迟（云端往返 vs 本地推理）、断网期间的可用性
3. 断网验证引用成员 C 的 `doc/edge_offline_verification.md`，在报告中作为场景验证的一节
4. 平台侧确认：`raw_data.file_meta.inference` 有内容、`ai_status` 为 `completed`、`raw_data_tags` 有 `source="ai"` 的标签

## 任务 5：课程设计报告

章节结构与任务书五项任务对应：

| 章节 | 内容 | 主要素材来源 |
|---|---|---|
| 一、绪论 | 研究背景、任务目标、术语界定（「大模型」指原始架构参数量千万级以上的视觉模型，量化后体积缩小不改变其身份） | 自撰 |
| 二、现有系统与缺口 | 云—边—端架构、平台能力边界、GTClient 现状、四个缺口 | 开题方案 |
| 三、边缘部署环境搭建 | 平台侧接口改造、客户端推理模块、依赖与配置 | A、C 的交付物 |
| 四、模型轻量化 | 量化原理、FP32/FP16/INT8 三档实现、ViT-B/16 微调、剪枝与知识蒸馏的适用性讨论 | B 的交付物 + 自撰原理 |
| 五、推理优化 | 预处理与推理分离计时、线程数配置、内存峰值控制、KV Cache 等语言模型优化手段为何不适用于视觉模型 | C 的实现 + 自撰分析 |
| 六、对比实验与性能评价 | 实验矩阵、指标体系、6 组数据、四张图、权衡关系分析 | 任务 1–3 产出 |
| 七、场景验证 | 闭环演示、上传数据量与延迟对比、断网自治 | 任务 4 产出 |
| 八、结论与展望 | 结论、局限（单后端、两套数据集、样本量）、后续（INT4、NPU、剪枝） | 自撰 |

报告需明确写出的限制：推理后端固定 CPU 未做 NPU 对照；两组模型数据集不同精度不可横比；测试集规模有限；功耗数据若无实测则说明缺失原因。

---

## 交付物

1. `tools/benchmark/run_benchmark.py` 与运行说明
2. `results/benchmark.jsonl`（6 行）与 `results/summary.csv`
3. 四张图（PNG，300 dpi）与三张表
4. 场景验证记录（含前后对比数据）
5. 课程设计报告（Markdown 或 Word），含任务书五项任务的逐项对应说明
6. 报告整合：把 A、B、C 的交付物说明汇总进报告相应章节，统一术语与口径

## 验收标准

- `benchmark.jsonl` 6 条记录字段完整，`protocol` 与 `device` 信息一致，`notes` 中说明了缺失数据的理由
- 重跑脚本得到同组数据的延迟差异在 5% 以内（同一设备同一线程数）
- 每张图的数据可追溯到 `benchmark.jsonl` 的具体行
- 报告中不出现跨模型的精度比较结论
- FP16 若无加速，报告中有明确分析而非省略该组数据
- 任务书五项任务在报告中各有对应章节，可逐条核对

## 边界

- 不修改 `inference/` 的实现，指标采集口径有异议时与成员 C 协商后统一改
- 不重新划分测试集，不改动 B 的类别定义
- 不为缺失数据填估算值，缺失就写明缺失
- 不把开发机数据与边缘设备数据混在同一张表或同一张图
- 不承担平台与客户端的功能开发，只做评价与整合
