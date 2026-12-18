# 边缘部署接口自测记录（任务书 A）

> 口径说明：第 12 节（2026-12-17）已收敛为统一上传入口与“算法包即边缘包”规则；第 1–11 节保留为历史自测记录。

- 日期：2026-12-06（同日追加多精度包改造）
- 环境：本机后端 `uvicorn main:app --reload --port 6130`，PostgreSQL 元数据库 `green_tracker_meta`，MinIO `algorithms` 桶
- 脚本：`backend/scripts_edge_selftest.py`（幂等可重复，自动清理测试数据）
- 结果：**53 项断言全部 PASS**（初版 33 项；多精度改造后新增 20 项，两轮重跑均通过）

## 1. 边缘包上传（契约 C2）

`POST /api/algorithms/{algorithm_id}/edge/packages`（JWT），multipart/form-data：
`file` + `arch/precision/format/backend/params_m/flops_g/top1/macro_f1/latency_ms_ref` +
`classes`（JSON 数组串）/`class_names_zh`（JSON 对象串，可空）/`input`（JSON 对象串）。

响应（实测）：

```json
{
  "message": "边缘包上传成功",
  "arch": "resnet50",
  "precision": "fp32",
  "object_key": "acc8f5ec-ee42-493b-8b2e-5f13c4605852/edge/resnet50/fp32/model.zip",
  "file_size": 16930,
  "sha256": "c7b000add861…"
}
```

验证：
- `file_size` = 本地字节数 ✓（服务端计算，不信任客户端）
- `sha256` = 本地 `sha256sum model.zip` 结果 ✓（流式分块计算，未全量载入内存）
- `object_key` 符合契约 `{algorithm_uuid}/edge/{arch}/{precision}/model.zip` ✓
- 非法 `classes` JSON → **400**（`classes 不是合法的 JSON 数组`）✓
- 不存在的精度下载 → **404** ✓
- 上传走 `run_in_threadpool`，1 GB 上限（`413` 兜底）✓

## 2. manifest 下发（契约 C1）

`GET /api/algorithms/{id}/edge/manifest`（公开，无需鉴权）。

- 裸 JSON，无 `{code,message,data}` 信封 ✓；`schema_version "1.0"`、`task "classification"` ✓
- `models[]` 一条/组合：`download_url` 为相对路径、`sha256`/`file_size` 与上传一致 ✓
- `input`/`classes`/`class_names_zh` 从库内 JSON 字符串反序列化为对象/数组 ✓
- `updated_at` 取各包最大 `created_at`；无包时为当前时间、`models` 为空数组（404 仅在算法不存在时）✓

## 3. 下载（契约 C2）

`GET /api/algorithms/{id}/edge/packages/{arch}/{precision}/download`（公开）

- `Content-Type: application/zip`、`Content-Disposition: attachment; filename="resnet50_fp32.zip"`、
  `Content-Length` 来自 `stat_object_size`（失败降级无长度流）✓
- **字节流与上传文件逐字节一致**（响应内容与原始字节全等，SHA-256 相同）✓

## 4. 覆盖写与多精度并存（验收标准 3）

- 同 `resnet50/fp32` 重复上传（内容不同）：DB `algorithm_edge_packages` 仍 1 条，`sha256` 更新为新值，下载内容为新包（旧对象已删除）✓
- 追加 `resnet50/int8`：manifest `models[]` 同时含 `fp32` 与 `int8` ✓

> **结论（一个压缩包是否只能上传一个精度版本）**：一个 zip 上传时必须绑定一个
> `(arch, precision)` 组合，同组合重复上传是**覆盖旧版本**；不同精度的包各自独立
> 存储、可并存多个（`fp32`/`int8` 同时存在实测通过）。

## 5. 删除（验收）

`DELETE /api/algorithms/{id}/edge/packages/{arch}/{precision}`（JWT）→ 200；再下载 → 404；manifest 少一条 ✓

## 6. 指令登记（契约 C3）

`COMMAND_DEFS` 新增 `list_models` / `load_model` / `unload_model` / `get_inference_stats`。
`list_command_definitions()` 实际输出包含全部 4 条 ✓。
设备端 `list_commands` 验证依赖成员 C 的注册，云端侧清单已就绪。

## 7. 推理结果上报（契约 C4）

`POST /api/raw-data/{raw_data_id}/inference`（JWT 或 X-API-Key，需 `data_upload` 权限），请求体按契约 C4。

SQL 直查用户库验证：

| 检查项 | 结果 |
|---|---|
| `raw_data.file_meta["inference"]` 写入完整请求体（去 image） | ✓ `result.label == "Tomato___Late_blight"` |
| `ai_status` → `completed` 且 `ai_analyzed_at` 非空 | ✓ |
| `raw_data_tags` 新增 `source='ai'` 标签 | ✓ `病虫害` + `告警`（alert.triggered=true）两条 |
| 响应信封 `{code:200, data:{raw_data_id, tag_id, ai_status}}` | ✓ |

## 8. 回归

- 现有 `GET /api/algorithms/{id}`（详情）正常 ✓
- 现有算法上传/下载/构建链路未改动（本次仅新增文件与 `COMMAND_DEFS` 条目、raw_data 新端点，无既有端点行为变更）✓

## 9. 实施中发现并修复的问题

- `upload_edge_package` 中 `_resolve_upload_size` 为同步函数却误用 `await`，触发
  `TypeError: object int can't be used in 'await' expression`（500）。已改为同步调用，
  由临时 uvicorn 实例复现 → 定位 → 修复 → 全量自测通过。

## 10. 迁移执行记录

```
$ python3 database/migrations/20261210_add_edge_packages.py
[元数据库] green_tracker_meta: ensured algorithm_edge_packages
```

幂等（`checkfirst=True`），可重复执行；仅动元数据库，不涉及用户库。

## 11. 追加改造：单 zip 多精度 + 自动部署最高精度

需求变更：用户上传**一个 zip 内含 N 个精度变体**，全部可下载，云端自动部署精度最高的那个。

**包内结构约定**（成员 B 打包，zip 根目录放 `edge-manifest.json`）：

```json
{
  "arch": "resnet50",
  "classes": ["Tomato___healthy", "Tomato___Late_blight"],
  "class_names_zh": {"Tomato___healthy": "健康"},
  "input": {"width": 224, "height": 224, "layout": "NCHW", "dtype": "float32", "color": "RGB"},
  "variants": [
    {"precision": "fp32", "format": "onnx", "backend": "cpu", "prefix": "fp32/", "params_m": 25.6, "top1": 0.9812},
    {"precision": "fp16", "format": "onnx", "backend": "cpu", "prefix": "fp16/"},
    {"precision": "int8", "format": "onnx", "backend": "cpu", "prefix": "int8/", "top1": 0.9640}
  ]
}
```

**平台行为**：
- 拆分：每个变体抽取为**自包含 zip**（该变体目录条目去前缀 + 根级 `config.json` 完整元数据），
  独立存 MinIO `{uuid}/edge/{arch}/{precision}/model.zip` → **下载契约 C2 完全不变**，
  每个精度仍有独立 download_url 与 sha256
- 自动部署：精度排序 `fp32 > bf16 > fp16 > int8 > 其他`，上传完成后自动把最高者标记为
  云端部署版本（表新增 `is_deployed` 列，迁移 `20261206_add_edge_deployed.py` 已执行）
- 覆盖：同 arch 重新上传多精度包时，变体集合之外的旧变体自动清理（对象+记录）
- 手动切换：`PUT /{id}/edge/deploy` `{arch, precision}`（JWT）可改部署版本
- manifest：顶层新增 `deployed_model: {arch, precision, download_url}`（无部署时 null），
  各 model 新增 `deployed: true/false`
- 兼容：zip 无内嵌清单时回落原单精度表单模式；单精度上传同样自动部署

**实测结果**（新增 20 项断言全 PASS）：
- 3 变体包（fp32/fp16/int8）上传 → 3 条记录入库，各自下载解压内容正确、config.json 元数据完整
- 自动部署 fp32；手动切 int8 后 manifest `deployed_model` 同步；切回 fp32
- 覆盖上传去掉 fp16 → fp16 记录与对象被清理，部署保持 fp32，fp32 内容为新版本
- 内嵌清单缺 `variants` → 400

**给成员 C 的含义**：manifest 中 `deployed_model` 就是"云端部署的那个"——设备默认加载它；
`load_model` 指令仍可临时加载任意其他已入库变体（A/B 对比实验用 int8/fp32 对照）。

## 12. 2026-12-17 接口收敛：上传入口合并为单一算法上传

- 移除独立边缘包上传入口 `POST /api/algorithms/{algorithm_id}/edge/packages`（现返回 404）。
- 统一入口为 `POST /api/algorithms/upload`（分片上传为同一逻辑入口的 `/upload/chunk` + `/upload/complete`）：
  同一算法 zip 内可同时包含容器文件（`algorithm.yaml`、`src/` 等）与边缘包内容；平台先将其实例化为容器服务，
  同时提取边缘变体写入 `{algorithm_uuid}/edge/{arch}/{precision}/model.zip`，并自动部署精度最高版本。
- 边缘内容识别：根目录 `edge-manifest.json` 走多精度拆分；根目录 `config.json` + 权重文件走单精度；
  根目录 `fp32/`/`bf16/`/`fp16/`/`int8/` 目录自动发现多精度；普通算法包不要求任何边缘专用文件，
  整包本身直接作为边缘部署包登记（`object_key` 复用上传算法包 MinIO 对象，不再复制第二份）。
- 上传响应新增 `edge` 字段（`arch` / `variants` / `deployed`），便于前端展示登记结果。
- 删除算法时级联清理其全部边缘包对象与记录。
- 存量回填：已将两个已有算法包（`rice_disease_algorithm` 91 MB、番茄 `tomato-disease-vit-b16-fp32` 318 MB）
  回填为各自的边缘部署包，manifest 可直接查到并下载真实算法包（原占位边缘包已清理）。
- 自测（`backend/scripts_edge_selftest.py`）：31 项断言全部 PASS，覆盖统一上传、多精度拆分与自动部署、
  manifest、各精度下载、整包边缘下载字节一致、部署切换、旧入口 404、删除清理及推理上报回归。

## 13. 2026-12-18 联调问题修复

- 共享对象删除保护：整包复用时边缘记录与容器算法包共用同一 MinIO 对象；`DELETE /edge/packages/{arch}/{precision}`
  现在检测 `object_key == algorithm.minio_path` 或其它边缘记录引用，共享时只删数据库记录、不删对象；
  实测删除后 `GET /api/algorithms/{id}/download` 仍返回上传的完整算法包。
- 精度目录优先级：`extract_edge_packages` 改为「edge-manifest → 精度目录与根级 config+权重合并 → 根级单精度 → 整包复用」；
  根级 fp32 与 `int8/`、`fp32/` 同时存在时全部登记，同精度以精度目录版本为准，不再跳过 `int8/`。
- 预处理默认值与平台补齐：`normalize_input` 对 `input` 统一补齐 `width=224`/`height=224`/`mean=[0,0,0]`/
  `std=[1,1,1]`/`layout=NCHW`/`dtype=float32`/`color=RGB`；manifest 与拆分生成的 `config.json` 均输出完整字段，
  水稻算法清单现已带 `mean`/`std` 默认值，`mean`/`std`/`dtype` 等不再作为上传、下载或加载前置条件。
- 下载 Range：`/api/algorithms/{id}/download` 与 `/api/algorithms/{id}/edge/packages/{arch}/{precision}/download`
  支持 `Range: bytes=start-end`，返回 `206` + `Content-Range` + `Accept-Ranges: bytes`；无 Range 200 整包；
  越界/非法返回 `416`；`MinioClient.iter_object` 支持 offset/length 流式分段读取。
- 自测结果：`backend/scripts_edge_selftest.py` **35 项断言 PASS**；后端 `pytest` **49 passed**。
- 契约与算法开发指南同步补充：预处理参数默认值/可省略、Range 下载、共享对象引用保护、云端/算法端/客户端三端跨平台（Windows/Linux）适配约定。
