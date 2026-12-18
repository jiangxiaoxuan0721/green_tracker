# 环境配置说明

## 概述

本项目使用环境变量进行配置管理，所有配置都集中在根目录的 `.env` 文件中。`.env.example` 文件提供了配置模板，请勿将包含敏感信息的 `.env` 文件提交到版本控制系统。

## 配置文件

- `.env.example` - 配置模板文件
- `.env` - 实际环境配置文件（不提交到版本控制）

## 主要配置项

### 站点域名与 HTTPS 配置（推荐使用）

用于 `make setup-https` 自动配置 HTTPS 证书和 Nginx 反向代理。

- `DOMAIN` - 站点主域名，访问地址为 `https://${DOMAIN}`，默认 `green-tracker.cn`
- `SSL_EMAIL` - Let's Encrypt 注册邮箱，接收证书续期提醒

详细 HTTPS 部署文档见 [https-setup.md](https-setup.md)（同目录）。

### 前端配置

- `PORT` - 前端服务器端口，默认为 3010
- `VITE_API_BASE_URL` - 前端 API 请求的 origin 前缀（**不含 `/api`**），默认为空（同源相对路径）。
  代码中请求路径已自带 `/api` 前缀，请勿填 `/api`，否则会变成 `/api/api/...` 报 404
- `VITE_API_TIMEOUT` - API请求超时时间（毫秒），默认为 30000
- `VITE_ALLOWED_HOSTS` - 允许的主机列表（逗号分隔）

#### 文件处理配置

- `VITE_MAX_FILE_SIZE` - 最大文件大小（字节），默认为 10485760 (10MB)
- `VITE_ALLOWED_IMAGE_FORMATS` - 允许的图片格式，默认为 jpg,jpeg,png,gif,webp,bmp
- `VITE_THUMBNAIL_SIZE` - 缩略图尺寸，默认为 150
- `VITE_IMAGE_LAZY_LOADING` - 是否启用图片懒加载，默认为 true
- `VITE_THUMBNAIL_CACHE_TTL` - 缩略图缓存时间（秒），默认为 3600
- `VITE_IMAGE_CACHE_LIMIT` - 图片缓存数量限制，默认为 100

#### 性能配置

- `VITE_ENABLE_VIRTUAL_SCROLL` - 是否启用虚拟滚动，默认为 false
- `VITE_PAGE_SIZE` - 默认分页大小，默认为 20
- `VITE_MAX_CONCURRENT_REQUESTS` - 最大并发请求数，默认为 5

### 高德地图配置

- `VITE_AMAP_KEY` - 高德地图 Web JS API Key（地块地图功能必需）
- `VITE_AMAP_SERVICE_KEY` - 高德地图 Web服务 API Key（搜索功能必需）
- `VITE_AMAP_SECURITY_CODE` - 高德安全密钥（jscode），与 `VITE_AMAP_KEY` 在同一应用下配对获取。
  JSAPI 2.0 的搜索/地理编码等服务插件必需；不配置时地图可显示，但地址搜索会报 INVALID_USER_SCODE

> 申请地址: https://console.amap.com/dev/key/app （对应 Key 右侧「安全密钥」列）

### 后端API配置

- `API_HOST` - API服务器主机，默认为 `127.0.0.1`（仅本地监听，由 Nginx 反向代理转发）
- `API_PORT` - API服务器端口，默认为 6130
- `BACKEND_USE_HTTPS` - 后端独立启用 HTTPS（一般不需要），默认为 false
- `BACKEND_SSL_CERTFILE` / `BACKEND_SSL_KEYFILE` - 后端 HTTPS 证书路径（可选）
- `SECRET_KEY` - JWT密钥（生产环境请使用强随机密钥）
- `JWT_ALGORITHM` - JWT算法，默认为 HS256
- `JWT_EXPIRE_MINUTES` - JWT过期时间（分钟），默认为 30

### 管理员账号配置

- `ADMIN_BOOTSTRAP` - 是否在启动时初始化管理员账号，默认为 `true`
- `ADMIN_USERNAME` - 管理员用户名，默认为 `admin`
- `ADMIN_PASSWORD` - 管理员初始密码，默认为 `123456`；仅新建账号时生效，生产环境务必修改
- `ADMIN_EMAIL` - 管理员邮箱，默认为空

同名用户已存在时只提升为 `admin` 角色，不会覆盖其原有密码。也可手动执行：

```bash
cd backend && python database/migrations/20261209_add_user_role.py
```

### 数据库配置

系统采用多数据库架构（元数据库 + 用户模板库 + 用户独立数据库）：

- `DB_HOST` - 数据库主机，默认为 localhost
- `DB_PORT` - 数据库端口（本机实际部署为 5433；`.env.example` 中的 5432 为 PostgreSQL 出厂默认值，以 `.env` 为准）
- `META_DB_NAME` - 元数据库名称（存储用户、数据库等元数据），默认为 `green_tracker_meta`
- `TEMPLATE_DB_NAME` - 用户数据库模板名称，默认为 `green_tracker_template`
- `USER_DB_PREFIX` - 用户数据库前缀，默认为 `green_tracker_user_`
- `DB_USER` - 数据库用户名
- `DB_PASSWORD` - 数据库密码
- `DB_SUPERUSER` - 超级用户（用于创建数据库），默认为 postgres
- `DB_SUPERPASSWORD` - 超级用户密码
- `DB_POOL_SIZE` - 数据库连接池大小，默认为 10
- `DB_MAX_OVERFLOW` - 数据库连接池最大溢出，默认为 20

### 对象存储配置

- `MINIO_ENDPOINT` - MinIO服务端点（对外地址，用于预签名等）
- `MINIO_PORT` - MinIO服务端口
- `MINIO_INTERNAL_ENDPOINT` - 后端内部读写 MinIO 使用的内网/本机地址，默认沿用 `MINIO_ENDPOINT`；算法包下载建议设为 `127.0.0.1` 避免绕公网
- `MINIO_INTERNAL_PORT` - 后端内部读写 MinIO 使用的端口，默认沿用 `MINIO_PORT`
- `MINIO_ACCESS_KEY` - MinIO访问密钥
- `MINIO_SECRET_KEY` - MinIO秘密密钥
- `MINIO_BUCKET_NAME` - MinIO存储桶名称
- `MINIO_SECURE` - 是否使用HTTPS连接MinIO，默认为 false

### 日志配置

- `LOG_LEVEL` - 日志级别，可选值：DEBUG, INFO, WARNING, ERROR, CRITICAL
- `LOG_FILE_PATH` - 日志文件路径（可选，默认为控制台输出）

### CORS配置

- `CORS_ORIGINS` - 允许的源（逗号分隔）
- `CORS_METHODS` - 允许的HTTP方法（逗号分隔）
- `CORS_HEADERS` - 允许的HTTP头部（逗号分隔）

### 文件上传配置

- `MAX_UPLOAD_SIZE` - 最大文件上传大小（字节）
- `ALLOWED_FILE_TYPES` - 允许的文件类型（逗号分隔）

### UI/UX 相关配置

#### 动画和交互设置
项目的UI系统已经进行了全面优化，以下配置和行为由前端代码自动管理：

- **动画系统**: 使用`framer-motion`实现的流畅动画，支持减少动画模式 (`prefers-reduced-motion`)
- **主题系统**: 6种预定义主题（黑蓝、明亮、深色、薄荷绿、日落橙、天空蓝）
- **响应式设计**: 自动适配移动端（<768px）、平板端（768px-1024px）、桌面端（>1024px）
- **增强组件**: 加载动画、骨架屏、进度条、状态管理等组件已标准化
- **步骤式界面**: 数据上传页面采用步骤条导航设计

#### 前端性能优化
- **代码分割**: 页面按需加载，提升首次加载速度
- **图片优化**: 支持懒加载和WebP格式（如果浏览器支持）
- **缓存策略**: API响应和静态资源使用适当的缓存策略
- **动画优化**: 动画使用`will-change`和`translate3d`触发GPU加速
- **可访问性**: 遵循WCAG 2.1标准，支持键盘导航和屏幕阅读器

#### 浏览器兼容性
- **核心支持**: Chrome 90+, Firefox 88+, Safari 14+, Edge 90+
- **降级策略**: 在不支持现代特性的浏览器中提供降级体验
- **功能检测**: 动态检测浏览器支持的功能并相应调整

### 算法容器配置

#### Docker 配置
算法部署功能使用 Docker 容器化运行：

- `DOCKER_REGISTRY` - Docker 镜像仓库地址，开发环境默认为 `localhost:5000`
- `ALGORITHM_PORT_START` - 容器端口范围起始，默认为 8000
- `ALGORITHM_PORT_END` - 容器端口范围结束，默认为 9000
- `DOCKER_BUILD_TIMEOUT` - 镜像构建超时时间（秒），默认为 600
- `CONTAINER_MEMORY_LIMIT` - 容器内存限制，默认为 4g

#### 端口配置
- **容器内部端口**: 固定 8001
- **容器外部端口**: 动态分配（避免端口冲突）
- **健康检查间隔**: 30秒
- **健康检查超时**: 60秒

### MQTT 设备通信配置

- `MQTT_BROKER_HOST` - MQTT Broker 主机地址，默认为 localhost
- `MQTT_BROKER_PORT` - MQTT Broker TCP 端口，默认为 1883
- `MQTT_WS_PORT` - MQTT WebSocket 端口（前端直连用），默认为 9001
- `MQTT_USERNAME` - MQTT Broker 管理员账号
- `MQTT_PASSWORD` - MQTT Broker 管理员密码
- `MQTT_LOG_LEVEL` - MQTT 日志级别 (DEBUG/INFO/WARNING/ERROR)，默认为 INFO
- `MQTT_PORT` - MQTT 服务端口（docker-compose 用），默认为 1883
- `SERVER_PORT` - 服务端口（docker-compose 用），默认为 8080

### 邮件服务配置 (SMTP)

用于发送邮箱验证码、密码重置等邮件：

- `SMTP_HOST` - SMTP 服务器地址（QQ邮箱: smtp.qq.com, Gmail: smtp.gmail.com）
- `SMTP_PORT` - SMTP 端口，默认为 465（SSL）
- `SMTP_USER` - SMTP 账号（QQ邮箱需使用授权码）
- `SMTP_PASSWORD` - SMTP 密码/授权码
- `SMTP_FROM_NAME` - 发件人显示名称，默认为 "绿意追踪农业管控云服务平台"

### MinIO 前端配置

- `VITE_MINIO_ENDPOINT` - MinIO 服务端点
- `VITE_MINIO_PORT` - MinIO 服务端口，默认为 9100
- `VITE_MINIO_BUCKET` - MinIO 存储桶名称
- `VITE_MINIO_SECURE` - 是否使用 HTTPS，默认为 false
- `VITE_MINIO_PUBLIC_URL` - MinIO 公开访问 URL，**推荐使用相对路径 `/minio/<bucket>`**（由 Nginx 反代到 MinIO，避免出现 `:9100` 端口号）

## 使用说明

1. 复制 `.env.example` 为 `.env`：
   ```bash
   cp .env.example .env
   ```

2. 根据实际环境修改 `.env` 文件中的配置值

3. 确保 `.env` 文件已添加到 `.gitignore` 中（已默认配置）

## 开发环境注意事项

1. 开发环境中的默认凭据（`VITE_DEFAULT_USERNAME` 和 `VITE_DEFAULT_PASSWORD`）仅用于测试，前端未读取；后端管理员账号由 `ADMIN_USERNAME` / `ADMIN_PASSWORD` 控制
2. 生产环境请使用强随机密钥替换 `SECRET_KEY`，并修改 `ADMIN_PASSWORD`
3. 生产环境请根据实际网络安全需求配置 `CORS_ORIGINS`

## 生产环境部署

> 更新（2026-09-15）：项目现支持 **dev/prod 双模式**（`scripts/render_nginx.sh` 渲染不同站点，`make serve-dev` / `make serve-prod` 切换）。以下流程以生产模式为准；开发模式详见 [https-setup.md](https-setup.md)。

1. **配置 HTTPS 证书**（推荐 Let's Encrypt 自动申请）：
   ```bash
   make setup-https
   ```

2. **使用环境变量管理工具**（如 Docker 环境变量或 Kubernetes ConfigMap）

3. **确保敏感信息不会泄露**：
   - `SECRET_KEY` 必须使用强随机密钥（至少 32 位）
   - `DB_PASSWORD` / `MINIO_SECRET_KEY` 不要使用默认值
   - `.env` 文件已在 `.gitignore` 中，请勿提交

4. **配置日志级别和日志路径**（`LOG_LEVEL` / `LOG_FILE_PATH`）

5. **暴露端口最小化**：
   - 公网只暴露 Nginx 80/443
   - 后端 6130 与 MinIO 9100 保持 127.0.0.1 监听，仅 Nginx 可访问

6. **HTTPS 安全响应头**已由 `nginx/ssl-params.conf` 自动配置（HSTS / X-Frame-Options 等）
## 流式 API 长连接（NDJSON 构建日志）

`/api/algorithms/{id}/build/stream` 是 NDJSON 长连接（算法构建日志实时推送）。nginx 默认会缓冲响应导致日志看不到实时输出。在 `/api` location 必须配置：

```nginx
proxy_buffering off;
proxy_cache off;
proxy_read_timeout 600s;
proxy_send_timeout 600s;
chunked_transfer_encoding on;
```

参考 `nginx/green-tracker.conf.template` 第 76-87 行。

**算法部署新流程**：

- 点击「提交构建」→ 后端立即返回 202 → 顶部条出现进度卡片
- 卡片显示实时日志（构建/启动/健康检查三阶段）
- 用户可切到其他页面，卡片持续显示（zustand store + sessionStorage 持久化）
- 同一算法并发构建会被后端拒绝（409）
- 后端崩溃后任务标记为「后端已丢失此任务」（lost 状态）

后端实现见 `backend/storage/algorithm_deploy_service.py` 与 `backend/api/routes/algorithm.py`。
前端实现见 `frontend/src/store/useDeployTasksStore.ts` 与 `frontend/src/components/deploy/DeployTasksFab.tsx`。
