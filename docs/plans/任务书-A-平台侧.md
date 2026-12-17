# 任务书 · 成员 A：平台侧改造

> 2026-12-17 接口收敛：边缘包上传入口已合并进唯一算法上传 `POST /api/algorithms/upload`（同一算法 ZIP 同时作为边缘包登记并自动部署最高精度），`POST /api/algorithms/{algorithm_id}/edge/packages` 已移除；下文任务 2 中独立上传接口为历史设计，其余下载/manifest/部署/删除接口仍有效。

仓库：`https://github.com/jiangxiaoxuan0721/green_tracker.git`

## 目标

让平台能做三件事：存边缘部署包并下发清单、登记边缘推理相关指令、接收边缘推理结果并落库。不做模型训练、量化、剪枝——平台不持有数据集与训练代码，这些处理由成员 B 在本地完成。

## 开工前先读

- `backend/api/routes/algorithm.py`：算法上传/下载/推理代理的现有写法，边缘包接口照它的风格写
- `backend/storage/minio_client.py`：`MinioClient` 的公开方法（`upload_file` / `iter_object` / `stat_object_size` / `remove_object`），不要直访 `_client`
- `backend/database/db_models/meta_model.py`：`Algorithm` 表结构，边缘包表与它关联
- `backend/mqtt/command_defs.py`：云端指令唯一清单
- `backend/api/routes/raw_data.py`：`upload-file` 与 `tags` / `ai-status` 端点的现有实现
- `backend/database/db_services/raw_data_service.py`：`add_raw_data_tag`、`update_ai_status` 的签名
- `backend/database/migrations/20261120_add_annotation_tables.py`：迁移脚本写法

## 依赖的契约

C1（manifest 下发）、C2（边缘包上传与下载接口、MinIO 路径）、C3（指令定义登记）、C4（推理结果上报）。字段与路径以《契约约定.md》为准，不自行增删字段。

---

## 任务 1：边缘包数据表与迁移

在**元数据库**新增表 `algorithm_edge_packages`。注意 `algorithms` 表位于元数据库（`MetaBase`，库名取 `META_DB_NAME`，默认 `green_tracker_meta`），而现有迁移脚本连的是用户模板库 `TEMPLATE_DB_NAME`——本任务的迁移脚本要连元数据库，这是与现有脚本不同的地方。

字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | String(36) PK | 记录 ID，uuid4 |
| `algorithm_id` | String(36) FK | 关联 `algorithms.id`，`ondelete='CASCADE'`，建索引 |
| `arch` | String(50) | 架构标识 |
| `precision` | String(20) | 精度档位 |
| `format` | String(20) | onnx / rknn / pth |
| `backend` | String(20) | cpu / npu |
| `object_key` | String(500) | MinIO 对象路径 |
| `file_size` | Integer | 字节数，服务端计算 |
| `sha256` | String(64) | 服务端对上传内容计算 |
| `params_m` | Float，可空 | 参数量（百万） |
| `flops_g` | Float，可空 | 计算量 |
| `top1` | Float，可空 | 允许为空 |
| `macro_f1` | Float，可空 | 允许为空 |
| `latency_ms_ref` | Float，可空 | 参考延迟 |
| `classes` | Text | JSON 数组字符串 |
| `class_names_zh` | Text，可空 | JSON 对象字符串 |
| `input` | Text | JSON 对象字符串 |
| `created_at` | DateTime | 服务端默认当前时间 |

唯一约束：`(algorithm_id, arch, precision)`。同一算法下同架构同精度只保留一条。

模型类加在 `meta_model.py`，命名 `AlgorithmEdgePackage`，继承 `MetaBase`。

迁移脚本：`backend/database/migrations/20261210_add_edge_packages.py`，用 `AlgorithmEdgePackage.__table__.create(bind=engine, checkfirst=True)`，幂等可重复执行。

服务层新建 `backend/database/db_services/algorithm_edge_service.py`，函数：

```python
def upsert_edge_package(db, algorithm_id, **fields) -> AlgorithmEdgePackage
def list_edge_packages(db, algorithm_id) -> List[AlgorithmEdgePackage]
def get_edge_package(db, algorithm_id, arch, precision) -> Optional[AlgorithmEdgePackage]
def delete_edge_package(db, algorithm_id, arch, precision) -> bool
```

覆盖写入时返回新记录并删除旧记录（同一事务内）。

## 任务 2：边缘包上传、下载、删除接口

新建 `backend/api/routes/algorithm_edge.py`，`APIRouter(prefix="/algorithms", tags=["algorithms"])`，在 `backend/main.py` 中与 `algorithm` 路由同级注册。三个端点：

**上传** `POST /{algorithm_id}/edge/packages`

- 鉴权 `get_current_user`（JWT），与算法上传一致
- 表单字段见契约 C2；`input`、`classes`、`class_names_zh` 为 JSON 字符串，服务端 `json.loads` 解析，解析失败返回 400
- 大小上限沿用 `MAX_ALGORITHM_PACKAGE_SIZE`（1 GB），用 `_resolve_upload_size` 的方式取大小，不把内容整体读入内存
- 对象路径 `{algorithm.uuid}/edge/{arch}/{precision}/model.zip`，桶用 `MinioClient.ALGORITHMS_BUCKET`
- 上传走线程池（`run_in_threadpool`），避免阻塞事件循环，与 `upload_algorithm` 一致
- `file_size` 与 `sha256` 由服务端计算。sha256 需要读一遍内容：流式分块计算，不要 `await file.read()` 全量载入
- 同 `arch`+`precision` 已存在时先 `remove_object` 旧对象再写新对象，然后 `upsert_edge_package`
- 记录操作日志 `create_log(db, "info", "algorithm.edge_upload", ...)`

**下载** `GET /{algorithm_id}/edge/packages/{arch}/{precision}/download`

- 公开访问，与现有 `GET /api/algorithms/{id}/download` 一致（不加鉴权）
- 用 `minio_client.iter_object` + `StreamingResponse` 流式返回，`Content-Type: application/zip`
- `Content-Disposition` 用 `attachment; filename="{arch}_{precision}.zip"`，文件名全 ASCII，无需 RFC 5987 编码
- 用 `stat_object_size` 设置 `Content-Length`，取不到时降级为无 `Content-Length` 流
- 包不存在返回 404

**删除** `DELETE /{algorithm_id}/edge/packages/{arch}/{precision}`

- 鉴权 `get_current_user`
- 删除 MinIO 对象与数据库记录

## 任务 3：manifest 下发接口

`GET /{algorithm_id}/edge/manifest`

- 公开访问（客户端用 API Key 也可访问，保持与下载接口一致的公开性）
- 响应体严格按契约 C1 的结构，**裸 JSON 对象**，不套信封
- `models[]` 由 `list_edge_packages` 的记录拼装：`download_url` 用 `f"/api/algorithms/{algorithm_id}/edge/packages/{arch}/{precision}/download"`；`created_at` 输出 ISO 8601
- `updated_at` 取该算法所有边缘包中最大的 `created_at`；无包时 `models` 为空数组，`updated_at` 取当前时间
- `name` 取 `algorithms.name`，`task` 固定 `"classification"`，`algorithm_uuid` 取 `algorithms.uuid`
- `input` / `classes` / `class_names_zh` 从数据库 JSON 字符串反序列化为对象输出
- 记录不存在返回 404

## 任务 4：登记边缘推理指令

在 `backend/mqtt/command_defs.py` 的 `COMMAND_DEFS` 中新增 4 条，字段沿用现有格式（`label` / `description` / `icon` / `require_confirm` / `params_schema`）：

| id | label | params_schema | require_confirm |
|---|---|---|---|
| `list_models` | 已装模型列表 | 无 | False |
| `load_model` | 加载模型 | `{"arch": "string", "precision": "string", "backend": "string"}` | False |
| `unload_model` | 卸载模型 | 无 | True |
| `get_inference_stats` | 推理统计 | `{"reset": "boolean"}` | False |

指令下发链路本身不改：`POST /api/device-commands/` 已支持任意 `command` + `params`，MQTT 控制台与设备控制接口共用 `COMMAND_DEFS`，登记后前端指令面板即可看到。

验证方式：设备端执行 `list_commands` 返回的 `commands` 数组中包含这 4 条。

## 任务 5：推理结果上报接口

在 `backend/api/routes/raw_data.py` 新增 `POST /{raw_data_id}/inference`，并在 `backend/api/schemas/raw_data_upload.py` 中新增请求模型 `InferenceReportRequest`（字段见契约 C4）。

鉴权：`require_data_upload`（支持 API Key），用 `principal.open_user_db()` 取用户库，与 `upload-file` 一致。

服务端处理顺序：

1. `get_raw_data_by_id` 校验记录存在，不存在返回 404
2. 合并写入 `raw_data.file_meta["inference"]`。现有服务层没有更新 `file_meta` 的函数，在 `raw_data_service.py` 中新增：

```python
def merge_file_meta(db, raw_data_id: str, patch: Dict[str, Any]) -> bool
```

实现方式：读取现有 `file_meta`（可能为 `None`），`dict` 合并 `patch` 后写回，不覆盖其他键。
3. `update_ai_status(db, raw_data_id, "completed")`，并把 `ai_analyzed_at` 置为当前时间。现有 `update_ai_status` 只更新 `ai_status`，需要扩展它或在 `merge_file_meta` 旁新增 `mark_ai_analyzed(db, raw_data_id)`
4. `add_raw_data_tag(db, raw_data_id, tag_category="病虫害", tag_value=result.label, confidence=result.confidence, source="ai")`
5. `alert.triggered` 为真时，再写一条 `tag_category="告警"` 的标签，`tag_value` 取 `result.label`，`confidence` 取 `result.confidence`，`source="ai"`
6. 记录日志 `create_log(db, "info", "data.inference", ...)`
7. 返回信封 `{"code": 200, "message": "success", "data": {"raw_data_id": ..., "tag_id": ..., "ai_status": "completed"}}`

`label_zh` 为空时 `tag_value` 回落为 `label`。请求体校验失败返回 422（FastAPI 默认）。

## 任务 6：前端展示（可后置）

在 `frontend/src/pages/Dashboard/AlgorithmSquare/AlgorithmSquare.jsx` 的算法详情中增加「边缘版本」区块：拉取 manifest，以表格列出 `arch` / `precision` / `format` / 文件大小 / `top1` / 参考延迟，提供下载链接。新增 `frontend/src/services/algorithmEdgeService.ts` 封装接口调用。

此项不影响其他三人开工，排在任务 1–5 之后。

---

## 交付物

1. 迁移脚本 `20261210_add_edge_packages.py` 与模型类 `AlgorithmEdgePackage`
2. `algorithm_edge_service.py`、`algorithm_edge.py` 路由及其在 `main.py` 中的注册
3. `COMMAND_DEFS` 中的 4 条指令定义
4. `raw_data.py` 的推理上报端点、`InferenceReportRequest` schema、`raw_data_service.py` 的 `merge_file_meta` 与 AI 标记函数
5. 接口自测记录：每个端点的请求示例与实际响应（curl 或 Swagger 截图均可），存 `docs/edge_api_selftest.md`
6. 前端边缘版本展示（可后置）

## 验收标准

- 用 `curl` 上传一个测试 zip 到某算法，manifest 接口返回的 `object_key`、`file_size`、`sha256` 与实际文件一致，`sha256` 与本地 `certutil -hashfile model.zip SHA256` 结果相同
- 下载接口返回的字节流与上传文件逐字节一致
- 同一 `arch`+`precision` 重复上传后数据库只有一条记录，MinIO 中旧对象已删除
- 设备端 `list_commands` 能看到 4 条新指令，云端下发 `load_model` 后设备返回 `acked`
- 推理上报接口在 `raw_data.file_meta` 中写入 `inference` 键，`raw_data_tags` 新增 `source="ai"` 的标签，`ai_status` 变为 `completed`
- 现有算法上传/下载/在线推理功能不受影响（回归验证至少一次）

## 边界

- 平台不新增任何训练、量化、剪枝、格式转换代码
- 不改 `algorithms` 表结构，不改现有算法包上传与构建链路
- 不改 MinIO 桶划分，边缘包与算法包同在 `algorithms` 桶
- 不改 MQTT 主题与消息信封格式
- 不在平台侧存储数据集或校准数据
