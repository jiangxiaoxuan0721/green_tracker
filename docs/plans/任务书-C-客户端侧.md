# 任务书 · 成员 C：客户端侧改造

仓库：`https://github.com/jiangxiaoxuan0721/green-tracker-client.git`

## 目标

让 GTClient 能拉取模型清单、按需下载边缘部署包、在本地加载并推理、把推理结果落盘并上报平台，同时通过 MQTT 接受云端的模型切换指令。改造遵循一条原则：能用现有注册机制扩展的，不改框架。

## 开工前先读

- 《契约约定.md》全部五份契约
- `mqtt/commands.py`：`CommandHandler.register` 装饰器、`execute` 的门控与返回结构、`visibility` / `enabled` 语义
- `mqtt/client.py`：`_handle_command` 的消息解析与回执链路（命令在 MQTT 网络线程同步执行）
- `config/command_policy.json`：本地指令策略文件
- `storage/paths.py`：全项目唯一的路径拼接处
- `storage/batch.py`：`SessionStore` 的会话目录读写
- `device/collector.py`：`SessionCollector._collect_device` 的采集循环
- `api/device_commands.py`：HTTP 请求封装与响应信封解包
- `api/upload_file_data.py`：图片上传与 `server_data_id` 的来源
- `ui/main_window.py`：`show_xxx_page` 的页面切换模式

## 依赖的契约

C1（manifest 解析）、C2（包结构与本地路径）、C3（4 条指令的 params/result）、C4（推理结果落盘与上报）、C5（为 D 提供的接口）。

---

## 任务 1：路径与依赖

`storage/paths.py` 新增四个函数，保持「全项目唯一路径拼接处」的约定：

```python
MODELS_DIRNAME = "models"
MANIFEST_CACHE_FILENAME = "manifest_cache.json"
INFERENCE_DIRNAME = "inference"

def models_root() -> str                                  # {DATA_ROOT}/models
def model_dir(arch: str, precision: str) -> str           # {DATA_ROOT}/models/{arch}/{precision}
def manifest_cache_json() -> str                          # {DATA_ROOT}/models/manifest_cache.json
def inference_dir(session_id: str) -> str                 # {DATA_ROOT}/{session_id}/inference
```

`requirements.txt` 追加（版本锁定）：

```
onnxruntime==1.17.3
numpy==1.26.4
Pillow==10.4.0
```

用 `onnxruntime` 的 CPU 版本，不要引入 `opencv-python`（预处理用 Pillow + numpy 足够，减少打包体积）。同步检查 `packaging/linux/build_deb.sh` 与 `packaging/windows/install.ps1` 是否需要登记新依赖。

## 任务 2：inference 包

新建 `inference/` 包，与 `device/`、`storage/` 平级。

### inference/manifest.py

```python
def fetch_manifest(algorithm_id: str, timeout: float = 10.0) -> dict
def load_cached_manifest() -> dict          # 读 manifest_cache.json，无缓存返回 {}
def save_manifest_cache(manifest: dict) -> None
def select_model(manifest: dict, arch: str, precision: str) -> dict   # 取 models[] 中匹配项
```

`fetch_manifest` 请求 `{api_base_url()}/api/algorithms/{algorithm_id}/edge/manifest`，不带鉴权头（接口公开），响应按契约 C1 解析：兼容裸对象与 `{code,message,data}` 两种形式。`schema_version` 不是 `"1.0"` 时记录 WARNING 并放弃解析，返回空 dict，不覆盖本地缓存。解析成功后写缓存。

### inference/downloader.py

```python
def download_package(algorithm_id: str, arch: str, precision: str, entry: dict) -> str
```

流程：

1. 目标目录 `paths.model_dir(arch, precision)`，临时文件 `model.zip.part`
2. 流式下载 `api_base_url() + entry["download_url"]`，`requests.get(stream=True)`，`chunk_size=1MB`
3. 下载完成后计算 sha256，与 `entry["sha256"]` 比对；不一致则删除临时文件并抛 `ValueError`
4. 解压到目标目录，只取 `config.json` 与权重文件（`model.onnx` / `model.rknn` / `model.pth` / `model_def.py` / `labels.txt`），跳过其他条目，防目录穿越（解压路径必须在目标目录内）
5. 解压后删除 zip，返回目标目录路径

已存在且 sha256 校验通过时不重复下载。

### inference/preprocess.py

```python
def build_preprocess(config: dict) -> Callable[[str], np.ndarray]
```

完全按 `config["input"]` 实现：读图转 RGB、resize 到 `(width, height)`、按 `mean`/`std` 归一化、按 `layout` 调整维度顺序、按 `dtype` 转换类型。参数优先从 config/manifest 读取；仅当字段缺失时按契约 C1 默认值回退（`224×224`、`mean=[0,0,0]`、`std=[1,1,1]`、`NCHW`、`float32`、`RGB`），不得因缺少 `mean`/`std` 拒绝下载或加载，有值时也不在代码里写死或改为 ImageNet 常量——换数据集时只换包，不改代码。

### inference/engine.py

```python
class InferenceEngine:
    def __init__(self) -> None
    def load(self, arch: str, precision: str, backend: str = "cpu") -> dict
    def unload(self) -> dict
    def predict(self, image_path: str) -> dict
    @property
    def active(self) -> Optional[dict]
    def stats(self, reset: bool = False) -> dict
```

实现要点：

- `load` 读 `model_dir/.../config.json`，按 `format` 分派：当前只实现 `onnx`（`onnxruntime.InferenceSession`，`providers=["CPUExecutionProvider"]`）；`rknn`、`pth` 先抛 `NotImplementedError` 并在日志中说明
- 会话参数：`intra_op_num_threads` 从环境变量 `GT_INFER_THREADS` 读，默认 4；`graph_optimization_level` 用 `ORT_ENABLE_ALL`
- 加载前后各采一次进程常驻内存（`psutil.Process().memory_info().rss`，`psutil` 未装时用 `resource` 或返回 `None`），`load` 返回 `load_ms`、`rss_before_mb`、`rss_after_mb`
- `predict` 返回：

```python
{
    "label": "Tomato___Late_blight",
    "label_zh": "晚疫病",          # 来自 config.class_names_zh，缺失时等于 label
    "confidence": 0.9312,
    "top3": [{"label": ..., "confidence": ...}, ...],
    "preprocess_ms": 6.1,
    "inference_ms": 42.1,
    "peak_rss_mb": 412.7,
}
```

- `predict` 内部用 `time.perf_counter` 分别计时预处理与推理，不把两者混算
- `stats` 维护累计次数、延迟均值与 P95（用定长 `collections.deque(maxlen=1000)` 存最近延迟）、告警计数、最后一次结果；`reset=True` 时返回后清零
- 模块级单例 `get_engine()`，供指令、流水线、UI、benchmark 共用

### inference/commands.py

用现有装饰器注册 4 条指令，`params` 与 `result` 严格按契约 C3：

```python
@CommandHandler.register("list_models", visibility=VISIBILITY_EXTENSION, enabled=True,
                         description="已安装的边缘模型与当前加载状态")
def cmd_list_models(params: dict) -> dict: ...

@CommandHandler.register("load_model", visibility=VISIBILITY_EXTENSION, enabled=True,
                         description="加载指定架构与精度的边缘模型")
def cmd_load_model(params: dict) -> dict: ...

@CommandHandler.register("unload_model", visibility=VISIBILITY_EXTENSION, enabled=True,
                         description="卸载当前模型并释放内存")
def cmd_unload_model(params: dict) -> dict: ...

@CommandHandler.register("get_inference_stats", visibility=VISIBILITY_EXTENSION, enabled=True,
                         description="推理次数、延迟统计与最近一次结果")
def cmd_get_inference_stats(params: dict) -> dict: ...
```

`list_models` 的 `installed` 需遍历 `paths.models_root()` 下已解压的目录，读取各自的 `config.json`，并用 `manifest_cache.json` 里的 sha256 标记 `verified`。

**线程约束**：命令在 MQTT 网络线程同步执行（见 `mqtt/client.py` 的 `_handle_command`），耗时过长会阻塞状态上报与心跳。`load_model` 的加载时间上限设为 30 秒，超时抛异常并返回 `success=false`；不要在命令处理器里做推理。模型加载的实测耗时写进日志，便于判断是否需要改为后台线程。

`config/command_policy.json` 追加四项，默认 `true`：

```json
{
  "execute_shell": true,
  "terminal_reset": false,
  "terminal_interrupt": false,
  "reboot": false,
  "set_config": false,
  "list_models": true,
  "load_model": true,
  "unload_model": true,
  "get_inference_stats": true
}
```

在 `mqtt/commands.py` 末尾导入 `inference.commands`，确保进程启动时完成注册（`import` 副作用即注册）。

## 任务 3：采集流水线接入推理

`device/collector.py` 的 `_collect_device` 中，对 `LocalFileRecord` 在落盘计数之后追加推理步骤。为避免污染采集主流程，把逻辑放在 `inference/pipeline.py`：

```python
def infer_and_report(session_id: str, record: LocalFileRecord) -> Optional[dict]
```

流程：

1. `get_engine().active` 为 `None` 时直接返回 `None`，不推理（未加载模型时保持原有行为）
2. 调用 `engine.predict(record.local_path)`
3. 按契约 C4 落盘 `{session_id}/inference/{image_stem}.json`
4. 记录已存在且内容一致时跳过重复推理（同一张图不重复算）
5. `record.server_data_id` 存在时调用上报；不存在（图片尚未上传）时先落盘，等上传完成后再报

上报函数放 `api/upload_inference.py`：

```python
def upload_inference(raw_data_id: str, payload: dict) -> dict
```

请求 `{api_base_url()}/api/raw-data/{raw_data_id}/inference`，带 `X-API-Key` 与 `X-Device-Id`（复用 `api/device_commands.py` 的 `_headers` 逻辑或同样从 `config` 取值），解包 `{code,message,data}` 信封。失败时记录 WARNING 并把失败原因写入本地 json 的 `report_error` 字段，不抛出到采集循环。

`ui/batch_upload.py` 的图片上传成功后（`server_data_id` 已回填处）补一次上报调用：若该图片的推理 json 已存在且尚未成功上报，则调用 `upload_inference`。

## 任务 4：模型管理面板

新建 `ui/model_panel.py`，参照 `ui/mqtt_panel.py` 的结构：

- 顶部：算法 ID 输入框 + 「刷新清单」按钮
- 清单表格：`arch` / `precision` / `format` / 文件大小 / `top1` / 参考延迟 / 本地是否已安装
- 操作按钮：下载选中项、加载选中项、卸载当前模型
- 状态区：当前加载的模型、加载耗时、进程内存、推理次数与平均延迟、最近一次推理结果
- 下载与加载放 `QThread`（参照 `ui/main_window.py` 的 `FetchTasksThread` 写法），不阻塞界面

在 `ui/main_window.py` 的 `MainWindow` 中加 `show_model_panel_page()`，并在导航区加入口。

## 任务 5：断网可用性验证

1. 加载模型后断开外网（Windows 用防火墙规则阻断到平台域名的出站，或直接断开网络并保留回环），确认本地推理仍可执行、结果仍落盘
2. 恢复网络后，`batch_upload` 能把断网期间产生的图片与推理结果补传
3. 记录断网期间与恢复后的行为差异，写入 `doc/edge_offline_verification.md`

## 任务 6：为成员 D 预留接口

D 的 benchmark 脚本在本地直接 `import inference`，不通过 MQTT。需要保证：

- `inference.engine.get_engine()`、`InferenceEngine.load/predict/stats` 的签名与返回结构稳定
- 预处理与推理分离计时（`preprocess_ms` / `inference_ms` 分开返回）
- 提供 `inference/metrics.py`：

```python
def measure_latency(engine, image_paths: list, warmup: int = 10, repeat: int = 100) -> dict
def measure_memory() -> dict          # rss_before_mb / rss_peak_mb
def measure_power() -> Optional[dict]  # 无手段时返回 None
```

`measure_latency` 严格按契约 C5 的口径：预热 10 次、正式 100 次、报 mean / p50 / p95 / min / max。

---

## 交付物

1. `storage/paths.py` 的四个新函数与 `requirements.txt` 新依赖
2. `inference/` 包：`manifest.py`、`downloader.py`、`preprocess.py`、`engine.py`、`commands.py`、`pipeline.py`、`metrics.py`
3. `api/upload_inference.py`
4. `device/collector.py` 与 `ui/batch_upload.py` 的接入改动
5. `ui/model_panel.py` 与 `main_window.py` 的入口
6. `config/command_policy.json` 的四项
7. 测试：`tests/test_inference_*.py`，覆盖预处理参数读取、sha256 校验失败、指令返回结构、推理结果落盘格式
8. `doc/edge_offline_verification.md` 断网验证记录

## 验收标准

- 平台 manifest 有 3 个精度版本时，面板能列出，下载其中一个后 `list_models` 返回 `verified=true`
- sha256 不匹配时下载被拒绝，目录中不残留半成品文件
- 云端下发 `load_model` 后返回 `acked`，`result` 含 `load_ms` 与内存变化；下发 `unload_model` 后内存回落
- 采集一张图片后，`{session_id}/inference/` 下生成结果 json，图片上传后平台 `raw_data.file_meta.inference` 有对应内容、`ai_status` 为 `completed`
- 未加载模型时采集流程行为与改造前一致，不报错、不阻塞
- 断网状态下推理正常，恢复后补传成功
- 现有测试套件（`pytest`）全部通过

## 边界

- 不改 MQTT 主题、消息信封、指令执行门控逻辑
- 不改 `storage/batch.py` 的 CSV 表头与 `images_status.json` 结构
- 不在客户端做量化、剪枝、格式转换，模型一律从平台下载
- 不引入 GPU / NPU 依赖，`backend` 固定 `cpu`，代码里保留字段但不实现 NPU 分支
- 推理只在采集线程与后台线程执行，不在 UI 线程与 MQTT 网络线程执行
