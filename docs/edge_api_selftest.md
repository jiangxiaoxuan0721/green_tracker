# 边缘部署接口自测记录（任务书 A）

- 日期：2026-12-06
- 环境：本机后端 `uvicorn main:app --reload --port 6130`，PostgreSQL 元数据库 `green_tracker_meta`，MinIO `algorithms` 桶
- 脚本：`backend/scripts_edge_selftest.py`（幂等可重复，自动清理测试数据）
- 结果：**33 项断言全部 PASS**（发现并修复 1 处 `await` 同步函数误用后）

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

