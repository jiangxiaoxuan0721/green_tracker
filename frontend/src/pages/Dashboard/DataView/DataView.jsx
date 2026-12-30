import { useState, useEffect, useRef } from 'react'
import { Database, Upload, Download } from 'lucide-react'
import { useAuth } from '@/hooks/auth/useAuth'
import { rawDataService, splitTagSelection, FREE_TAG_GROUP_ID } from '@/services/rawDataService'
import { collectionSessionService } from '@/services/collectionSessionService'
import { Button, PageHeader } from '@/components/ui'
import { DataTable, FilterPanel, FilterInput, FilterSelect, FilterMultiSelect } from '@/components/business'
import ImageThumbnail from '@/components/ui/ImageThumbnail'
import { DATA_SUBTYPE_LABELS } from '@/config/dataSubtypes'
import DataUploadDialog from './DataUploadDialog'
import DataDetailDrawer, { TagBadge, NEUTRAL_TAG_COLOR } from './DataDetailDrawer'
import '../AdditionalStyles.css'
import './DataView.css'

const INITIAL_FILTERS = {
  sessionId: 'all',
  dataType: 'all',
  dataSubtype: 'all',
  startTime: '',
  endTime: '',
  // 选中的标签 id 列表（标签组体系标签与自由文本标签混存，请求时再用 splitTagSelection 拆分）
  tagIds: [],
  // 多个标签之间的匹配方式：any=满足任一 / all=全部满足
  tagMatch: 'any'
}

// 表格「标签」列最多直接展示的徽章数，超出部分折叠为「+N」
const MAX_VISIBLE_TAGS = 3

// 标签匹配方式选项
const TAG_MATCH_OPTIONS = [
  { value: 'any', label: '满足任一' },
  { value: 'all', label: '全部满足' }
]

/**
 * 表格「标签」单元格
 * - 无标签时显示「暂无标签」
 * - 超过 MAX_VISIBLE_TAGS 个时折叠为「+N」，悬停可在 title 中看到全部
 */
const TagCell = ({ tags }) => {
  if (!tags.length) {
    return <span className="dv-tag-empty">暂无标签</span>
  }

  const visible = tags.slice(0, MAX_VISIBLE_TAGS)
  const hidden = tags.slice(MAX_VISIBLE_TAGS)
  const fullText = tags
    .map(t => (t.tag_category ? `${t.tag_category}:${t.tag_value}` : t.tag_value))
    .join('、')

  return (
    <span className="dv-tag-cell" title={fullText}>
      {visible.map(tag => <TagBadge key={tag.id} tag={tag} />)}
      {hidden.length > 0 && (
        <span
          className="dv-tag-more"
          style={{
            color: NEUTRAL_TAG_COLOR,
            backgroundColor: `${NEUTRAL_TAG_COLOR}1f`
          }}
          title={`另有 ${hidden.length} 个标签：${hidden
            .map(t => (t.tag_category ? `${t.tag_category}:${t.tag_value}` : t.tag_value))
            .join('、')}`}
        >
          +{hidden.length}
        </span>
      )}
    </span>
  )
}

const DataView = () => {
  const { user } = useAuth()
  const [sessions, setSessions] = useState([])
  const [availableDataTypes, setAvailableDataTypes] = useState([])
  const [availableDataSubtypes, setAvailableDataSubtypes] = useState([])
  
  const [filters, setFilters] = useState(INITIAL_FILTERS)
  
  const [currentPage, setCurrentPage] = useState(1)
  const [total, setTotal] = useState(0)
  const [data, setData] = useState([])
  const [loading, setLoading] = useState(false)
  // 筛选条件变更后、结果返回前的查询态，用于与「查无数据」区分
  const [querying, setQuerying] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [showExportMenu, setShowExportMenu] = useState(false)
  const [showUploadDialog, setShowUploadDialog] = useState(false)
  // 标签筛选选项（按标签组分组）
  const [tagGroups, setTagGroups] = useState([])
  // 当前查看详情的数据 id，非空时打开右侧抽屉
  const [detailId, setDetailId] = useState(null)

  // 翻译映射：仅三大数据大类，旧类型保留兼容
  const dataTypeTranslations = {
    'environmental': '环境数据',
    'soil': '土壤数据',
    'file': '文件数据',
    // 旧类型兼容（数据库中可能仍有历史数据）
    'image': '图像',
    'video': '视频',
    'spectral': '光谱数据',
    'multispectral': '多光谱数据',
    'thermal': '热成像数据'
  }

  const dataSubtypeTranslations = {
    // 文件数据子类
    'rgb': 'RGB图像',
    'nir': '近红外图像',
    'red_edge': '红边图像',
    'multispectral': '多光谱图像',
    'thermal': '热成像',
    'video': '视频',
    // 环境数据子类
    'temperature': '温度',
    'humidity': '湿度',
    'pressure': '气压',
    'wind_speed': '风速',
    'co2': 'CO2浓度',
    'light': '光照强度',
    // 土壤数据子类
    'ph': 'pH值',
    'moisture': '土壤湿度',
    'ec': '电导率',
    'temperature_soil': '土壤温度',
    // 旧指标兼容
    'nutrients': '土壤养分',
    'ndvi': 'NDVI',
    'evi': 'EVI',
    'ndre': 'NDRE',
    'blue': '蓝光波段',
    'green': '绿光波段',
    'red': '红光波段',
    'thermal_image': '热成像'
  }

  // 翻译数据子类型标签：页面内映射优先，其次取共享常量
  const translateDataSubtype = (subtype) => {
    return dataSubtypeTranslations[subtype] || DATA_SUBTYPE_LABELS[subtype] || subtype
  }

  // 翻译数据类型标签
  const translateDataType = (type) => {
    return dataTypeTranslations[type] || type
  }

  const getDefaultDataTypes = () => [
    { value: 'environmental', label: translateDataType('environmental') },
    { value: 'soil', label: translateDataType('soil') },
    { value: 'file', label: translateDataType('file') }
  ]

  const getDefaultDataSubtypes = (dataType) => {
    const subtypes = {
      file: ['rgb', 'nir', 'red_edge', 'multispectral', 'thermal', 'video'],
      environmental: ['temperature', 'humidity', 'pressure', 'co2', 'light'],
      soil: ['ph', 'moisture', 'ec', 'temperature_soil']
    }
    
    const subtypeValues = dataType ? (subtypes[dataType] || []) : []
    return subtypeValues.map(value => ({
      value: value,
      label: translateDataSubtype(value)
    }))
  }

  useEffect(() => {
    const fetchSessions = async () => {
      try {
        const sessionsData = await collectionSessionService.getSessions({
          limit: 100
        })
        setSessions(sessionsData || [])
      } catch (err) {
        console.error('获取采集任务列表失败:', err)
      }
    }

    if (user?.id) {
      fetchSessions()
    }
  }, [user?.id])

  // 拉取标签筛选选项；失败时静默，筛选区显示为空而不影响列表
  useEffect(() => {
    const fetchTagOptions = async () => {
      try {
        const { groups } = await rawDataService.getTagOptions()
        setTagGroups(groups || [])
      } catch (err) {
        console.error('获取标签选项失败:', err)
        setTagGroups([])
      }
    }
    fetchTagOptions()
  }, [])

  // 当选择任务时，获取该任务的数据类型选项
  useEffect(() => {
    const fetchSessionDataTypes = async () => {
      if (!filters.sessionId || filters.sessionId === 'all') {
        setAvailableDataTypes(getDefaultDataTypes())
        return
      }

      try {
        const response = await rawDataService.getSessionDataTypes(filters.sessionId)
        // 翻译API返回的数据类型
        const translatedDataTypes = (response.data?.dataTypes || getDefaultDataTypes()).map(item => ({
          value: item.value,
          label: translateDataType(item.value)
        }))
        
        setAvailableDataTypes(translatedDataTypes)
        // 注意：子类型现在由数据类型的useEffect处理
      } catch (err) {
        console.error('获取任务数据类型失败:', err)
        setAvailableDataTypes(getDefaultDataTypes())
      }
    }

    fetchSessionDataTypes()
  }, [filters.sessionId])

  // 当数据类型变化时，重新获取子类型选项
  useEffect(() => {
    // 如果数据类型为"全部"或未选择，清空子类型
    if (!filters.dataType || filters.dataType === 'all') {
      setAvailableDataSubtypes([])
      return
    }

    // 总是先设置默认子类型
    let defaultSubtypes = getDefaultDataSubtypes(filters.dataType)
    
    // 如果选择了具体任务，异步获取任务中的实际子类型并合并
    if (filters.sessionId && filters.sessionId !== 'all') {
      const fetchActualSubtypes = async () => {
        try {
          const response = await rawDataService.getSessionDataTypes(filters.sessionId, filters.dataType)
          const actualSubtypes = (response.data?.dataSubtypes || []).map(item => {
            const value = typeof item === 'string' ? item : (item.value || item)
            return {
              value: value,
              label: translateDataSubtype(value)
            }
          })
          
          // 合并默认和实际子类型，去重
          const allSubtypes = [...defaultSubtypes]
          actualSubtypes.forEach(actual => {
            if (!allSubtypes.some(d => d.value === actual.value)) {
              allSubtypes.push(actual)
            }
          })
          
          setAvailableDataSubtypes(allSubtypes)
        } catch (err) {
          console.error('获取任务子类型失败:', err)
          // 失败时保持默认子类型
          setAvailableDataSubtypes(defaultSubtypes)
        }
      }
      
      fetchActualSubtypes()
    } else {
      // 没有选择任务时，直接显示默认子类型
      setAvailableDataSubtypes(defaultSubtypes)
    }
  }, [filters.dataType, filters.sessionId])

  const fetchData = async (page = currentPage) => {
    if (!user?.id) return

    setLoading(true)
    
    try {
      const params = {
        page,
        page_size: 20,
        session_id: filters.sessionId !== 'all' ? filters.sessionId : undefined,
        data_type: filters.dataType !== 'all' ? filters.dataType : undefined,
        data_subtype: filters.dataSubtype !== 'all' ? filters.dataSubtype : undefined,
        // datetime-local 值是本地时间字符串（无时区），直接传给后端
        // 用 datetime.fromisoformat 解析成 naive datetime，与库内 capture_time 一致
        start_time: filters.startTime || undefined,
        end_time: filters.endTime || undefined,
        // 标签筛选：标签组体系标签走 tag_ids，自由文本标签走 free_tags
        ...splitTagSelection(filters.tagIds || []),
        tag_match: filters.tagIds?.length ? filters.tagMatch : undefined,
        user_id: user.id
      }
      
      const response = await rawDataService.getRawDataList(params)
      
      if (response.code === 200) {
        setData(response.data.items || [])
        setTotal(response.data.pagination?.total_count || response.data.total || 0)
      }
    } catch (err) {
      console.error('获取数据列表失败:', err)
    } finally {
      setLoading(false)
      setQuerying(false)
    }
  }

  useEffect(() => {
    fetchData(1)
  }, [user?.id])

  // 监听filters变化，自动获取数据；首屏由上面的 effect 负责，这里只处理用户主动筛选
  const filtersAppliedRef = useRef(false)

  useEffect(() => {
    if (!user?.id) return

    if (!filtersAppliedRef.current) {
      filtersAppliedRef.current = true
      return
    }

    setQuerying(true)
    fetchData(1)
  }, [filters, user?.id])

  const handleFilterChange = (newFilters) => {
    setCurrentPage(1)
    
    // 使用函数式更新确保基于最新状态计算
    setFilters(prev => {
      let updatedFilters = { ...prev, ...newFilters }
      
      // 如果改变了任务ID，重置数据类型和子类型
      if (newFilters.sessionId && newFilters.sessionId !== prev.sessionId) {
        updatedFilters = {
          ...updatedFilters,
          dataType: 'all',
          dataSubtype: 'all'
        }
      }
      
      // 如果改变了数据类型，重置子类型
      if (newFilters.dataType && newFilters.dataType !== prev.dataType) {
        updatedFilters = {
          ...updatedFilters,
          dataSubtype: 'all'
        }
      }
      
      return updatedFilters
    })
  }

  const handlePageChange = (newPage) => {
    setCurrentPage(newPage)
    fetchData(newPage)
  }

  // 上传完成后回到第一页重新拉取，确保新数据出现在列表里
  const handleUploaded = () => {
    setCurrentPage(1)
    fetchData(1)
  }

  const handleExport = async (format) => {
    if (!user?.id) return

    setExporting(true)
    setShowExportMenu(false)

    try {
      await rawDataService.exportRawData({
        user_id: user.id,
        session_id: filters.sessionId !== 'all' ? filters.sessionId : undefined,
        data_type: filters.dataType !== 'all' ? filters.dataType : undefined,
        data_subtype: filters.dataSubtype !== 'all' ? filters.dataSubtype : undefined,
        start_time: filters.startTime || undefined,
        end_time: filters.endTime || undefined,
        // 导出沿用列表的标签筛选条件
        ...splitTagSelection(filters.tagIds || []),
        tag_match: filters.tagIds?.length ? filters.tagMatch : undefined,
        format
      })
    } catch (err) {
      console.error('导出数据失败:', err)
      alert(`导出失败: ${err.message || '请稍后再试'}`)
    } finally {
      setExporting(false)
    }
  }

  const formatDate = (timestamp) => {
    const date = new Date(timestamp)
    return date.toLocaleString('zh-CN')
  }

  const sessionOptions = [
    { value: 'all', label: '全部任务' },
    ...sessions.map(s => ({ 
      value: s.id, 
      label: s.mission_name || s.mission_type || '未知任务'
    }))
  ]

  const dataTypeOptions = [
    { value: 'all', label: '全部类型' },
    ...availableDataTypes
  ]

  const dataSubtypeOptions = [
    { value: 'all', label: '全部子类型' },
    ...availableDataSubtypes
  ]

  const isFileRecord = (record) =>
    record.data_type === 'image' || record.data_type === 'file' || record.data_type === 'video'

  const columns = [
    {
      title: '采集时间',
      dataIndex: 'capture_time',
      render: (timestamp) => formatDate(timestamp)
    },
    {
      title: '任务名称',
      dataIndex: ['session', 'mission_name'],
      render: (_, record) => record.session?.mission_name || record.session?.mission_type || '未知任务'
    },
    {
      title: '数据类型',
      dataIndex: 'data_type',
      // 数据大类与子类型都显示中文名，未知值回退为原值
      render: (type, record) => {
        const typeLabel = translateDataType(type)
        const subtypeLabel = record.data_subtype ? translateDataSubtype(record.data_subtype) : ''
        return subtypeLabel ? `${typeLabel} / ${subtypeLabel}` : typeLabel
      }
    },
    {
      title: '数据值',
      dataIndex: 'data_value',
      render: (value, record) => {
        // 如果是图像类型或文件类型，显示文字链接
        if (isFileRecord(record)) {
          // 阻止「查看图片」链接的点击冒泡到行，避免同时打开详情抽屉
          return (
            <span onClick={(e) => e.stopPropagation()}>
              <ImageThumbnail 
                record={record}
                userId={user?.id}
              />
            </span>
          )
        }

        // 非图像/文件类型的普通显示；缺失时给出明确文案
        return value || '未记录数值'
      }
    },
    {
      // 标签列：最多展示 3 个彩色徽章，超出折叠为「+N」，悬停可看全部
      title: '标签',
      dataIndex: 'tags',
      render: (tags) => <TagCell tags={tags || []} />
    },
    {
      title: '数据格式',
      dataIndex: 'data_format',
      // 数值型数据统一显示「值」；历史数据未写入 data_format 时同样兜底
      render: (format, record) => (isFileRecord(record) ? format || '未记录格式' : format || '值')
    },
    {
      title: '质量评分',
      dataIndex: 'quality_score',
      render: (score) => score ? `${(score * 100).toFixed(1)}%` : '未评分'
    }
  ]

  return (
    <div className="dashboard-data-view">
      <PageHeader
        icon={Database}
        title="数据管理"
        description="统一管理采集数据：上传、筛选与导出"
        actions={
          <div className="dv-actions">
            <Button
              variant="primary"
              icon={Upload}
              onClick={() => setShowUploadDialog(true)}
            >
              数据上传
            </Button>
            <div className="export-wrapper">
              <Button
                variant="outline"
                icon={Download}
                onClick={() => setShowExportMenu(!showExportMenu)}
                disabled={loading || querying || exporting}
              >
                {exporting ? '导出中...' : '导出数据 ▼'}
              </Button>
              {showExportMenu && (
                <div className="export-menu">
                  <div className="export-menu-item" onClick={() => handleExport('csv')}>
                    <span className="export-icon">📊</span>
                    <div className="export-info">
                      <span className="export-title">CSV 表格</span>
                      <span className="export-desc">适合Excel分析，包含所有数值数据</span>
                    </div>
                  </div>
                  <div className="export-menu-item" onClick={() => handleExport('json')}>
                    <span className="export-icon">📋</span>
                    <div className="export-info">
                      <span className="export-title">JSON 数据</span>
                      <span className="export-desc">完整数据格式，包含元数据</span>
                    </div>
                  </div>
                  <div className="export-menu-item" onClick={() => handleExport('zip')}>
                    <span className="export-icon">📦</span>
                    <div className="export-info">
                      <span className="export-title">ZIP 压缩包</span>
                      <span className="export-desc">图片/视频文件 + CSV元数据</span>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        }
      />

      <FilterPanel onReset={() => handleFilterChange(INITIAL_FILTERS)}>
        <FilterSelect
          label="采集任务"
          name="sessionId"
          value={filters.sessionId}
          onChange={(e) => handleFilterChange({ sessionId: e.target.value })}
          options={sessionOptions}
        />
        <FilterSelect
          label="数据类型"
          name="dataType"
          value={filters.dataType}
          onChange={(e) => handleFilterChange({ dataType: e.target.value })}
          options={dataTypeOptions}
        />
        <FilterSelect
          label="数据子类型"
          name="dataSubtype"
          value={filters.dataSubtype}
          onChange={(e) => handleFilterChange({ dataSubtype: e.target.value })}
          options={dataSubtypeOptions}
          disabled={!filters.dataType || filters.dataType === 'all'}
        />
        <FilterInput
          label="开始时间"
          name="startTime"
          type="datetime-local"
          value={filters.startTime}
          onChange={(e) => handleFilterChange({ startTime: e.target.value })}
        />
        <FilterInput
          label="结束时间"
          name="endTime"
          type="datetime-local"
          value={filters.endTime}
          onChange={(e) => handleFilterChange({ endTime: e.target.value })}
        />
        {/* 标签多选：按标签组分组，每组一个多选控件；自由文本标签组同样可选 */}
        {tagGroups.map(group => {
          const optionValues = (group.tags || []).map(t => t.id)
          return (
            <FilterMultiSelect
              key={group.id}
              label={group.id === FREE_TAG_GROUP_ID ? '标签 · 其他' : `标签 · ${group.name}`}
              value={(filters.tagIds || []).filter(id => optionValues.includes(id))}
              options={(group.tags || []).map(t => ({
                value: t.id,
                label: typeof t.count === 'number' ? `${t.label}（${t.count}）` : t.label
              }))}
              onChange={(next) => {
                // 只替换本组的选中项，保留其他组的选择
                const others = (filters.tagIds || []).filter(id => !optionValues.includes(id))
                handleFilterChange({ tagIds: [...others, ...next] })
              }}
            />
          )
        })}
        <FilterSelect
          label="标签匹配"
          name="tagMatch"
          value={filters.tagMatch}
          onChange={(e) => handleFilterChange({ tagMatch: e.target.value })}
          options={TAG_MATCH_OPTIONS}
          disabled={!filters.tagIds || filters.tagIds.length === 0}
        />
      </FilterPanel>

      <DataTable
        columns={columns}
        data={data}
        loading={loading}
        querying={querying}
        emptyMessage="暂无数据"
        onRowClick={(record) => setDetailId(record.id)}
        pagination={{
          total,
          currentPage,
          pageSize: 20,
          onPageChange: handlePageChange
        }}
      />

      <DataUploadDialog
        isOpen={showUploadDialog}
        onClose={() => setShowUploadDialog(false)}
        onUploaded={handleUploaded}
      />

      {/* 点击表格行打开的详情抽屉：基本信息 + 数据内容 + 全部标签 */}
      <DataDetailDrawer
        isOpen={Boolean(detailId)}
        rawDataId={detailId}
        onClose={() => setDetailId(null)}
      />
    </div>
  )
}

export default DataView
