import { useState, useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { Search, Upload, Download, Play, Star, User, PlayCircle, PauseCircle, RotateCw, Trash2, MoreVertical, Cpu } from 'lucide-react'
import axios from 'axios'
import { useAuth } from '@/hooks/auth/useAuth'
import useToast from '@/hooks/useToast'
import { env } from '@/config/env'
import { formatFileSize } from '@/utils/format'
import { PageHeader, Drawer, DrawerSection, DrawerField } from '@/components/ui'
import { useDeployTasksStore } from '@/store/useDeployTasksStore'
import { downloadAlgorithmFile } from '@/services/algorithmDownload'
import './AlgorithmSquare.css'
import '../AdditionalStyles.css'

// API 基址：来自唯一出口 config/env.ts（已归一化，不含 /api）
const API_BASE_URL = env.API_BASE_URL

// 算法部署状态 → 中文展示（卡片与详情抽屉共用）
const STATUS_LABELS = {
  running: '运行中',
  pending: '待部署',
  building: '构建中',
  error: '错误',
  stopped: '已停止',
}

const AlgorithmSquare = () => {
  const navigate = useNavigate()
  const { getAuthHeaders, user } = useAuth()
  const { addToast } = useToast()
  const [algorithms, setAlgorithms] = useState([])
  const [loading, setLoading] = useState(true)
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('')
  const [categories, setCategories] = useState([])
  const [showUpload, setShowUpload] = useState(false)
  const [showActionsForAlgorithm, setShowActionsForAlgorithm] = useState(null) // 控制哪个算法显示操作菜单
  // 算法详情抽屉：当前展示的算法对象（null = 收起）
  const [detailAlgo, setDetailAlgo] = useState(null)

  const submitDeployTask = useDeployTasksStore((s) => s.submit)

  // 加载算法列表
  const fetchAlgorithms = async () => {
    try {
      setLoading(true)
      const params = new URLSearchParams()
      if (search) params.append('search', search)
      if (category) params.append('category', category)
      params.append('page', '1')
      params.append('page_size', '20')

      const response = await axios.get(
        `${API_BASE_URL}/api/algorithms?${params}`,
        { headers: getAuthHeaders() }
      )
      setAlgorithms(response.data.items || [])
    } catch (error) {
      console.error('获取算法列表失败:', error)
    } finally {
      setLoading(false)
    }
  }

  // 加载分类
  const fetchCategories = async () => {
    try {
      const response = await axios.get(
        `${API_BASE_URL}/api/algorithms/categories`,
        { headers: getAuthHeaders() }
      )
      setCategories(response.data.categories || [])
    } catch (error) {
      console.error('获取分类失败:', error)
    }
  }

  useEffect(() => {
    fetchAlgorithms()
    fetchCategories()
  }, [search, category])

  // 构建任务一出终态就重拉列表：否则「构建成功」只能靠重进页面才看得到新状态。
  // 后端在推终态帧之前就已落库，此时拉到的一定是最新状态。
  const finishedSig = useDeployTasksStore((s) =>
    Object.values(s.tasks)
      .filter((t) => t.finishedAt)
      .map((t) => `${t.taskId}:${t.status}`)
      .join('|'),
  )
  // fetchAlgorithms 每次渲染都是新闭包；用 ref 拿最新的（带当前 search/category），
  // 这样 effect 只依赖 finishedSig，不会每次重渲染都重拉。
  const fetchRef = useRef(fetchAlgorithms)
  fetchRef.current = fetchAlgorithms

  useEffect(() => {
    if (!finishedSig) return
    fetchRef.current()
  }, [finishedSig])

  // 监听全局点击，用于关闭操作菜单
  useEffect(() => {
    const handleClickOutside = (event) => {
      if (showActionsForAlgorithm) {
        // 如果点击的不是菜单按钮或菜单内容，关闭菜单
        if (!event.target.closest('.action-menu-wrapper')) {
          setShowActionsForAlgorithm(null)
        }
      }
    }

    document.addEventListener('click', handleClickOutside)
    return () => {
      document.removeEventListener('click', handleClickOutside)
    }
  }, [showActionsForAlgorithm])

  // 下载算法 —— 优先预签名直连 MinIO（数据面绕过 FastAPI，只过一层 Nginx），
  // 30s 无字节判定停滞并自动换新连接重试；超大文件降级原生直链。
  // 进度写入 downloadProgress 驱动底部进度条：并行下载是先攒内存再保存，
  // 没有进度反馈时用户会误以为"点击后迟迟没反应"
  const [downloadProgress, setDownloadProgress] = useState(null)
  const handleDownload = async (algorithmId, algorithmName) => {
    let downloadUrl = `${API_BASE_URL}/api/algorithms/${algorithmId}/download`
    try {
      const { data } = await axios.get(`${downloadUrl}/presign`)
      if (data?.url) downloadUrl = data.url
    } catch {
      // 预签名不可用（未配置公网域名等），回退代理下载路径
    }
    // 进度节流：并行分块回调密集，200ms 批量刷新足够
    let lastTs = 0
    try {
      const mode = await downloadAlgorithmFile(downloadUrl, {
        onProgress: (loaded, total) => {
          const now = Date.now()
          if (total !== null && now - lastTs < 200 && loaded !== total) return
          lastTs = now
          setDownloadProgress({ name: algorithmName, loaded, total })
        },
      })
      setDownloadProgress(null)
      fetchAlgorithms() // 刷新下载次数显示
      if (mode === 'native') {
        addToast('文件较大，已转交浏览器下载栏下载', 'info')
      } else {
        addToast('下载完成，请查看浏览器下载内容', 'success')
      }
    } catch (error) {
      setDownloadProgress(null)
      console.error('下载失败:', error)
      addToast(`下载失败：${error.message || '未知错误'}。可手动打开 ${downloadUrl} 重试`, 'error')
    }
  }

  // 在线使用 - 跳转到使用页面
  const handleUseOnline = (algorithm) => {
    if (algorithm.status !== 'running') {
      addToast('算法尚未部署，请等待部署完成后再使用', 'warning')
      return
    }
    navigate(`/dashboard/algorithm-use/${algorithm.id}`)
  }

  // 构建部署算法 —— 改为 store.submit；store 在后台订阅 NDJSON 流并实时更新顶部条
  const handleBuild = async (algorithmId, algorithmName) => {
    try {
      await submitDeployTask(algorithmId, algorithmName, getAuthHeaders())
      // 乐观更新：后端此刻已把 DB 置为 building，卡片立刻跟着走，不用等流推回来
      setAlgorithms((prev) =>
        prev.map((a) => (String(a.id) === String(algorithmId) ? { ...a, status: 'building' } : a)),
      )
    } catch (e) {
      const msg = e?.message || '提交失败'
      if (msg.includes('正在构建')) {
        console.warn('已有构建任务，请到顶部条查看')
      } else {
        console.error('构建提交失败:', msg)
      }
    }
  }

  // 重新构建 = 同样调 submit（后端幂等：先 stop+remove 再 build）
  const handleRebuild = async (algorithmId, algorithmName) => {
    await handleBuild(algorithmId, algorithmName)
  }

  // 停止算法
  const handleStop = async (algorithmId) => {
    try {
      await axios.post(
        `${API_BASE_URL}/api/algorithms/${algorithmId}/stop`,
        {},
        { headers: getAuthHeaders() }
      )
      addToast('算法已停止', 'success')
      fetchAlgorithms()
    } catch (error) {
      console.error('停止失败:', error)
      addToast('停止失败: ' + (error.response?.data?.detail || error.message), 'error')
    }
  }

  // 重启算法
  const handleRestart = async (algorithmId) => {
    try {
      await axios.post(
        `${API_BASE_URL}/api/algorithms/${algorithmId}/restart`,
        {},
        { headers: getAuthHeaders() }
      )
      addToast('算法已重启', 'success')
      fetchAlgorithms()
    } catch (error) {
      console.error('重启失败:', error)
      addToast('重启失败: ' + (error.response?.data?.detail || error.message), 'error')
    }
  }

  // 删除算法
  const handleDelete = async (algorithmId, algorithmName) => {
    // 破坏性操作保留原生 confirm：toast 容易被忽略；删除不可逆需强提示
    if (!window.confirm(`确定要删除算法「${algorithmName}」吗？此操作不可恢复（容器、镜像、算法包都将被清理）。`)) {
      return
    }
    try {
      await axios.delete(
        `${API_BASE_URL}/api/algorithms/${algorithmId}`,
        { headers: getAuthHeaders() }
      )
      addToast('算法已删除', 'success')
      fetchAlgorithms()
    } catch (error) {
      console.error('删除失败:', error)
      addToast('删除失败: ' + (error.response?.data?.detail || error.message), 'error')
    }
  }

  // 格式化文件大小
  const formatFileSize = (bytes) => {
    if (!bytes) return ''
    if (bytes < 1024) return bytes + ' B'
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB'
    return (bytes / (1024 * 1024)).toFixed(1) + ' MB'
  }

  return (
    <div className="algorithm-square">
      <PageHeader
        icon={Cpu}
        title="算法广场"
        description="浏览和分享智能农业算法，一键部署到您的设备"
        actions={
          <button className="upload-btn" onClick={() => setShowUpload(true)}>
            <Upload size={18} />
            分享算法
          </button>
        }
      />

      <div className="search-section">
        <div className="search-input-wrapper">
          <Search className="search-icon" size={20} />
          <input
            type="text"
            placeholder="搜索算法名称、描述..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <select
          className="category-filter"
          value={category}
          onChange={(e) => setCategory(e.target.value)}
        >
          <option value="">全部分类</option>
          {categories.map(cat => (
            <option key={cat} value={cat}>{cat}</option>
          ))}
        </select>
      </div>

      {loading ? (
        <div className="dashboard-loading">
          <div className="dashboard-loading-dots">
            <div className="dashboard-loading-dot"></div>
            <div className="dashboard-loading-dot"></div>
            <div className="dashboard-loading-dot"></div>
          </div>
          <div className="dashboard-loading-text">正在加载算法...</div>
        </div>
      ) : algorithms.length === 0 ? (
        <div className="empty-state">
          <Search size={48} />
          <p>暂无算法，快来分享第一个算法吧！</p>
        </div>
      ) : (
        <div className="algorithm-grid">
          {algorithms.map(algo => (
            <div
              key={algo.id}
              className="algorithm-card"
              onClick={() => setDetailAlgo(algo)}
            >
              <div className="algorithm-card-header">
                <span className="algorithm-name">{algo.name}</span>
                <span className="algorithm-version">v{algo.version}</span>
              </div>

              <div className="algorithm-status">
                <span className={`algorithm-status-tag ${algo.status}`}>
                  {algo.status === 'running' ? '运行中' : 
                   algo.status === 'pending' ? '待部署' : 
                   algo.status === 'building' ? '构建中' :
                   algo.status === 'error' ? '错误' :
                   algo.status === 'stopped' ? '已停止' : algo.status}
                </span>
              </div>
              
              <p className="algorithm-description">
                {algo.description || '暂无描述'}
              </p>

              <div className="algorithm-meta">
                {algo.category && (
                  <span className="algorithm-category">{algo.category}</span>
                )}
                {algo.framework && (
                  <span className="algorithm-tag">{algo.framework}</span>
                )}
                {algo.tags?.slice(0, 2).map((tag, idx) => (
                  <span key={idx} className="algorithm-tag">{tag}</span>
                ))}
              </div>

              <div className="algorithm-footer">
                <span className="algorithm-author">
                  <User size={14} />
                  {algo.author_name || '未知'}
                </span>
                <div className="algorithm-stats">
                  <span className="stat-item">
                    <Download size={14} />
                    {algo.downloads || 0}
                  </span>
                  {algo.rating && (
                    <span className="stat-item">
                      <Star size={14} />
                      {algo.rating}
                    </span>
                  )}
                </div>
              </div>

              <div
                className="algorithm-actions"
                onClick={(e) => e.stopPropagation()}
              >
                {/* 主操作按钮 - 根据状态显示 */}
                <div className="primary-actions">
                  {algo.status === 'running' ? (
                    <button
                      className="action-btn primary"
                      onClick={() => handleUseOnline(algo)}
                    >
                      <Play size={14} />
                      在线使用
                    </button>
                  ) : (algo.status === 'pending' || algo.status === 'error' || algo.status === 'stopped') && user?.id === algo.author_id ? (
                    <button
                      className="action-btn primary"
                      onClick={() => handleBuild(algo.id, algo.name)}
                    >
                      <PlayCircle size={14} />
                      {algo.status === 'stopped' ? '启动' : '提交构建'}
                    </button>
                  ) : algo.status === 'building' && user?.id === algo.author_id ? (
                    <button className="action-btn primary" disabled>
                      <RotateCw size={14} className="spin" />
                      构建中...
                    </button>
                  ) : (
                    <button
                      className="action-btn primary"
                      onClick={() => handleUseOnline(algo)}
                      disabled={algo.status !== 'running'}
                    >
                      <Play size={14} />
                      在线使用
                    </button>
                  )}
                  
                  <button
                    className="action-btn secondary"
                    onClick={() => handleDownload(algo.id, algo.name)}
                  >
                    <Download size={14} />
                    下载算法
                  </button>
                </div>
                
                {/* 操作菜单按钮 - 仅算法归属用户可见 */}
                {user?.id === algo.author_id && (
                  <div className="action-menu-wrapper">
                    <button
                      className="action-menu-btn"
                      onClick={() => setShowActionsForAlgorithm(showActionsForAlgorithm === algo.id ? null : algo.id)}
                    >
                      <MoreVertical size={16} />
                    </button>
                    
                    {/* 操作菜单下拉 */}
                    {showActionsForAlgorithm === algo.id && (
                      <div className="action-menu-dropdown">
                        {/* 通用操作 */}
                        <button
                          className="menu-item"
                          onClick={() => {
                            handleDownload(algo.id, algo.name)
                            setShowActionsForAlgorithm(null)
                          }}
                        >
                          <Download size={14} />
                          下载算法
                        </button>
                        
                        {/* 所有者专属操作 */}
                        {user?.id === algo.author_id && (
                          <>
                            {algo.status === 'running' && (
                              <>
                                <button
                                  className="menu-item"
                                  onClick={() => {
                                    handleStop(algo.id)
                                    setShowActionsForAlgorithm(null)
                                  }}
                                >
                                  <PauseCircle size={14} />
                                  停止
                                </button>
                                <button
                                  className="menu-item"
                                  onClick={() => {
                                    handleRebuild(algo.id, algo.name)
                                    setShowActionsForAlgorithm(null)
                                  }}
                                >
                                  <RotateCw size={14} />
                                  重新部署
                                </button>
                              </>
                            )}
                            
                            {algo.status === 'stopped' && (
                              <button
                                className="menu-item"
                                onClick={() => {
                                  handleRestart(algo.id)
                                  setShowActionsForAlgorithm(null)
                                }}
                              >
                                <RotateCw size={14} />
                                启动
                              </button>
                            )}
                            
                            {(algo.status === 'pending' || algo.status === 'error') && (
                              <button
                                className="menu-item"
                                onClick={() => {
                                  handleBuild(algo.id, algo.name)
                                  setShowActionsForAlgorithm(null)
                                }}
                              >
                                <PlayCircle size={14} />
                                提交构建
                              </button>
                            )}
                            
                            <div className="menu-divider" />
                            
                            <button
                              className="menu-item danger"
                              onClick={() => {
                                handleDelete(algo.id, algo.name)
                                setShowActionsForAlgorithm(null)
                              }}
                            >
                              <Trash2 size={14} />
                              删除算法
                            </button>
                          </>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* 上传弹窗 */}
      {showUpload && (
        <AlgorithmUploadModal
          onClose={() => setShowUpload(false)}
          onSuccess={() => {
            setShowUpload(false)
            fetchAlgorithms()
          }}
        />
      )}

      {/* 下载进度条：并行分块下载先攒内存再保存，无浏览器下载栏反馈 */}
      {downloadProgress && (
        <div className="download-progress-chip" role="status">
          <Download size={14} className="spin" />
          <span className="download-progress-name">
            {downloadProgress.name || '算法包'}
          </span>
          <div className="download-progress-track">
            <div
              className="download-progress-fill"
              style={{
                width: downloadProgress.total
                  ? `${Math.min(100, Math.round((downloadProgress.loaded / downloadProgress.total) * 100))}%`
                  : '100%',
              }}
            />
          </div>
          <span className="download-progress-text">
            {downloadProgress.total
              ? `${Math.min(100, Math.round((downloadProgress.loaded / downloadProgress.total) * 100))}%`
              : `${(downloadProgress.loaded / 1048576).toFixed(1)} MB`}
          </span>
        </div>
      )}

      {/* 算法详情抽屉：点击卡片打开；鼠标进入后首次离开 / 点击抽屉外 / Esc 收回 */}
      {detailAlgo && (
        <Drawer
          isOpen
          onClose={() => setDetailAlgo(null)}
          title={detailAlgo.name}
          subtitle={`v${detailAlgo.version} · ${detailAlgo.author_name || '未知作者'}`}
          width={420}
          closeOnMouseLeave
          footer={
            <>
              {detailAlgo.status === 'running' ? (
                <button
                  className="action-btn primary"
                  onClick={() => handleUseOnline(detailAlgo)}
                >
                  <Play size={14} />
                  在线使用
                </button>
              ) : (detailAlgo.status === 'pending' || detailAlgo.status === 'error' || detailAlgo.status === 'stopped') && user?.id === detailAlgo.author_id ? (
                <button
                  className="action-btn primary"
                  onClick={() => handleBuild(detailAlgo.id, detailAlgo.name)}
                >
                  <PlayCircle size={14} />
                  {detailAlgo.status === 'stopped' ? '启动' : '提交构建'}
                </button>
              ) : detailAlgo.status === 'building' && user?.id === detailAlgo.author_id ? (
                <button className="action-btn primary" disabled>
                  <RotateCw size={14} className="spin" />
                  构建中...
                </button>
              ) : (
                <button
                  className="action-btn primary"
                  onClick={() => handleUseOnline(detailAlgo)}
                  disabled={detailAlgo.status !== 'running'}
                >
                  <Play size={14} />
                  在线使用
                </button>
              )}
              <button
                className="action-btn secondary"
                onClick={() => handleDownload(detailAlgo.id, detailAlgo.name)}
              >
                <Download size={14} />
                下载算法
              </button>
            </>
          }
        >
          <DrawerSection title="基本信息">
            <DrawerField
              label="状态"
              value={STATUS_LABELS[detailAlgo.status] || detailAlgo.status}
            />
            {detailAlgo.category && (
              <DrawerField label="分类" value={detailAlgo.category} />
            )}
            {detailAlgo.framework && (
              <DrawerField label="框架" value={detailAlgo.framework} />
            )}
            {detailAlgo.file_size ? (
              <DrawerField label="包大小" value={formatFileSize(detailAlgo.file_size)} />
            ) : null}
            {detailAlgo.created_at && (
              <DrawerField
                label="创建时间"
                value={new Date(detailAlgo.created_at).toLocaleString('zh-CN')}
              />
            )}
          </DrawerSection>

          <DrawerSection title="描述">
            <p className="drawer-description">
              {detailAlgo.description || '暂无描述'}
            </p>
          </DrawerSection>

          {detailAlgo.tags?.length > 0 && (
            <DrawerSection title="标签">
              <div className="algorithm-meta">
                {detailAlgo.tags.map((tag, idx) => (
                  <span key={idx} className="algorithm-tag">{tag}</span>
                ))}
              </div>
            </DrawerSection>
          )}

          <DrawerSection title="使用统计">
            <DrawerField label="下载次数" value={detailAlgo.downloads ?? 0} />
            {detailAlgo.rating && (
              <DrawerField label="评分" value={detailAlgo.rating} />
            )}
          </DrawerSection>
        </Drawer>
      )}

      </div>
  )
}

// 上传弹窗组件
const AlgorithmUploadModal = ({ onClose, onSuccess }) => {
  const { getAuthHeaders } = useAuth()
  const { addToast } = useToast()
  const uploadTask = useDeployTasksStore((s) => s.upload)
  const [formData, setFormData] = useState({
    name: '',
    description: '',
    category: '',
    tags: '',
    version: '1.0.0',
    framework: 'pytorch',
  })
  const [file, setFile] = useState(null)

  const handleFileChange = (e) => {
    const f = e.target.files?.[0] || null
    if (!f) {
      setFile(null)
      return
    }
    // 前端先做大小 + 后缀校验，避免无效上传打到后端
    // 防御：某些宿主/扩展会注入非标准 File 对象，name 可能缺失
    const filename = typeof f.name === 'string' ? f.name : ''
    if (!filename.toLowerCase().endsWith('.zip')) {
      addToast('仅支持 .zip 格式算法包', 'warning')
      e.target.value = ''
      setFile(null)
      return
    }
    if (f.size > env.MAX_FILE_SIZE) {
      addToast(`文件大小超过限制（${formatFileSize(env.MAX_FILE_SIZE)}），请压缩后重试`, 'error')
      e.target.value = ''
      setFile(null)
      return
    }
    setFile(f)
  }

  const handleSubmit = (e) => {
    e.preventDefault()
    if (!file) {
      addToast('请选择算法文件', 'warning')
      return
    }

    const data = new FormData()
    data.append('file', file)
    data.append('name', formData.name)
    data.append('description', formData.description)
    data.append('category', formData.category)
    data.append('tags', JSON.stringify(formData.tags.split(',').map(t => t.trim()).filter(Boolean)))
    data.append('version', formData.version)
    data.append('framework', formData.framework)
    // input_type / output_type 由后端 algorithm.yaml 覆盖，前端表单不再冗余展示

    // ★ fire-and-forget：把上传动作移交给 store，弹窗立刻关闭；
    // 顶部 FAB 实时显示进度；后端返回 task_id 后自动订阅 build/stream。
    uploadTask(data, formData.name, getAuthHeaders())
    addToast('已转入后台上传，可在顶部查看进度', 'success')
    onSuccess()
  }

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content" onClick={e => e.stopPropagation()}>
        <h2>分享算法</h2>
        <form onSubmit={handleSubmit}>
          <div className="form-group">
            <label>算法名称 *</label>
            <input
              type="text"
              value={formData.name}
              onChange={e => setFormData({...formData, name: e.target.value})}
              required
            />
          </div>
          <div className="form-group">
            <label>描述</label>
            <textarea
              value={formData.description}
              onChange={e => setFormData({...formData, description: e.target.value})}
              rows={3}
            />
          </div>
          <div className="form-row">
            <div className="form-group">
              <label>分类</label>
              <select
                value={formData.category}
                onChange={e => setFormData({...formData, category: e.target.value})}
              >
                <option value="">选择分类</option>
                <option value="目标检测">目标检测</option>
                <option value="图像分类">图像分类</option>
                <option value="语义分割">语义分割</option>
                <option value="目标追踪">目标追踪</option>
                <option value="其他">其他</option>
              </select>
            </div>
            <div className="form-group">
              <label>版本</label>
              <input
                type="text"
                value={formData.version}
                onChange={e => setFormData({...formData, version: e.target.value})}
              />
            </div>
          </div>
          <div className="form-row">
            <div className="form-group">
              <label>框架</label>
              <select
                value={formData.framework}
                onChange={e => setFormData({...formData, framework: e.target.value})}
              >
                <option value="pytorch">PyTorch</option>
                <option value="tensorflow">TensorFlow</option>
                <option value="onnx">ONNX</option>
                <option value="opencv">OpenCV</option>
              </select>
            </div>
            <div className="form-group">
              <label>标签（逗号分隔）</label>
              <input
                type="text"
                value={formData.tags}
                onChange={e => setFormData({...formData, tags: e.target.value})}
                placeholder="水稻,病害,YOLO"
              />
            </div>
          </div>
          <div className="form-group">
            <label>算法文件 * (.zip)</label>
            <input
              type="file"
              accept=".zip"
              onChange={handleFileChange}
              required
            />
            <small>
              请上传包含 algorithm.yaml 的 ZIP 包，单文件 ≤ {formatFileSize(env.MAX_FILE_SIZE)}
            </small>
            {file && (
              <small className="algorithm-file-info">
                已选择：{file.name}（{formatFileSize(file.size)}）
              </small>
            )}
          </div>
          <div className="modal-actions">
            <button type="button" className="btn-cancel" onClick={onClose}>
              取消
            </button>
            <button type="submit" className="btn-submit">
              上传
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

export default AlgorithmSquare