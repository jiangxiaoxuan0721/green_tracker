import { useState, useEffect, useMemo, useCallback } from 'react'
import { Link } from 'react-router-dom'
import {
  BarChart3, RefreshCw, Database, ListChecks, Layers, Cpu, Tags
} from 'lucide-react'
import { useAuth } from '@/hooks/auth/useAuth'
import { rawDataService } from '@/services/rawDataService'
import { deviceService } from '@/services/deviceService'
import { collectionSessionService } from '@/services/collectionSessionService'
import { Button, PageHeader } from '@/components/ui'
import {
  FilterPanel, FilterSelect, FilterMultiSelect, StatsBar, DataTable, ChartCard
} from '@/components/business'
import {
  LineChart, Line, BarChart, Bar, Cell, AreaChart, Area, PieChart, Pie,
  XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend, LabelList
} from 'recharts'
import ChartDetailModal from './ChartDetailModal'
import '../Dashboard.css'
import '../AdditionalStyles.css'
import './DataAnalyze.css'

// ── 监测指标配置 ──────────────────────────────────
const METRIC_CONFIG = {
  temperature:       { label: '温度', unit: '°C', color: '#e74c3c' },
  humidity:          { label: '湿度', unit: '%', color: '#3498db' },
  co2:               { label: 'CO₂', unit: 'ppm', color: '#2ecc71' },
  light:             { label: '光照', unit: 'lux', color: '#f1c40f' },
  pressure:          { label: '气压', unit: 'hPa', color: '#6366f1' },
  wind_speed:        { label: '风速', unit: 'm/s', color: '#64748b' },
  temperature_soil:  { label: '土壤温度', unit: '°C', color: '#c0392b' },
  moisture:          { label: '土壤湿度', unit: '%', color: '#8b5cf6' },
  ph:                { label: '土壤pH', unit: '', color: '#14b8a6' },
  ec:                { label: '电导率', unit: 'μS/cm', color: '#f97316' },
}

// ── 数据大类（决定可选的监测指标）───────────────────
const CATEGORY_CONFIG = {
  all:           { label: '全部类型', subtypes: Object.keys(METRIC_CONFIG) },
  environmental: { label: '环境数据', subtypes: ['temperature', 'humidity', 'co2', 'light', 'pressure', 'wind_speed'] },
  soil:          { label: '土壤数据', subtypes: ['temperature_soil', 'moisture', 'ph', 'ec'] },
  file:          { label: '文件数据', subtypes: [] }
}

const CATEGORY_OPTIONS = [
  { value: 'all', label: '全部类型' },
  { value: 'environmental', label: '环境数据' },
  { value: 'soil', label: '土壤数据' },
  { value: 'file', label: '文件数据' }
]

// ── 时间范围 ──────────────────────────────────────
const TIME_RANGE_CONFIG = {
  day:     { label: '最近 24 小时', hours: 24 },
  week:    { label: '最近一周', days: 7 },
  month:   { label: '最近一月', months: 1 },
  quarter: { label: '最近一季', months: 3 },
  year:    { label: '最近一年', years: 1 },
  all:     { label: '全部时间' }
}

const TIME_RANGE_OPTIONS = Object.entries(TIME_RANGE_CONFIG).map(([value, cfg]) => ({
  value,
  label: cfg.label
}))

// ── 标签筛选配置 ──────────────────────────────────
// 多个标签之间的匹配方式（与后端 tag_match 参数一致）
const TAG_MATCH_OPTIONS = [
  { value: 'any', label: '满足任一' },
  { value: 'all', label: '全部满足' }
]

// 标签 / 标签组没有配置颜色时使用的中性色
const NEUTRAL_TAG_COLOR = '#94a3b8'

// 标签趋势：无颜色的标签（自由文本标签）按此调色板依次取色
const TAG_TREND_PALETTE = ['#38bdf8', '#f472b6', '#fbbf24', '#4ade80', '#a78bfa', '#fb923c']

// 标签分布最多展示的条数
const TAG_DIST_MAX_ROWS = 10

// 标签来源：人工 / AI / 已复核
const TAG_SOURCE_META = [
  { key: 'manual', label: '人工', color: '#3b82f6' },
  { key: 'ai', label: 'AI', color: '#8b5cf6' },
  { key: 'reviewed', label: '已复核', color: '#4caf50' }
]

// 标签趋势 / 分布中的序列 key：标签组体系用 tag_id，自由文本标签用「类别:值」
const tagKeyOf = (row) => row?.tag_id || `${row?.tag_category}:${row?.tag_value}`

const EMPTY_STATISTICS = {
  total_records: 0,
  data_types: {},
  average_values: {},
  min_values: {},
  max_values: {},
  session_count: 0
}

const EMPTY_TAG_STATS = {
  total_records: 0,
  tagged_records: 0,
  untagged_records: 0,
  by_tag: [],
  by_group: [],
  by_source: {},
  cross_subtype: [],
  trend: []
}

const resolveRange = (range) => {
  const end = new Date()
  if (range === 'all') return { start: null, end }

  const cfg = TIME_RANGE_CONFIG[range] || TIME_RANGE_CONFIG.month
  const start = new Date()
  if (cfg.hours) start.setHours(start.getHours() - cfg.hours)
  if (cfg.days) start.setDate(start.getDate() - cfg.days)
  if (cfg.months) start.setMonth(start.getMonth() - cfg.months)
  if (cfg.years) start.setFullYear(start.getFullYear() - cfg.years)
  return { start, end }
}

const formatDay = (date) => date
  ? date.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' })
  : '—'

// ── 图表通用 Tooltip ──────────────────────────────
const ChartTooltip = ({ active, payload, label, formatLabel, formatValue }) => {
  if (!active || !payload || payload.length === 0) return null
  return (
    <div className="chart-tooltip">
      <p className="chart-tooltip-time">{formatLabel ? formatLabel(label, payload) : label}</p>
      {payload.map((entry, index) => (
        <p key={index} className="chart-tooltip-value" style={{ color: entry.color }}>
          {entry.name}: {formatValue ? formatValue(entry.value) : entry.value}
        </p>
      ))}
    </div>
  )
}

// 整数格式化（标签数量）
const formatCount = (value) => (typeof value === 'number' ? value : Number(value) || 0)

// ── 折线图卡片组件 ─────────────────────────────────
const LineChartCard = ({ title, data, dataKey, color, unit, span = 1, loading = false, onExpand }) => {
  // 格式化时间轴标签
  const formatTime = (timeStr) => {
    if (!timeStr) return ''
    try {
      const d = new Date(timeStr)
      return `${String(d.getMonth() + 1).padStart(2, '0')}/${String(d.getDate()).padStart(2, '0')} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
    } catch { return timeStr }
  }

  const formatValue = (value) => (typeof value === 'number' ? `${value.toFixed(2)} ${unit}` : `${value} ${unit}`)

  return (
    <ChartCard
      span={span}
      title={title}
      unit={unit || '-'}
      loading={loading}
      onExpand={onExpand}
    >
      <ResponsiveContainer width="100%" height={150}>
        <LineChart data={data} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--border-light, #e5e7eb)" />
          <XAxis
            dataKey="time"
            tickFormatter={formatTime}
            tick={{ fontSize: 10, fill: 'var(--text-muted, #9ca3af)' }}
            axisLine={{ stroke: 'var(--border-light, #e5e7eb)' }}
            tickLine={false}
            minTickGap={24}
          />
          <YAxis
            tick={{ fontSize: 10, fill: 'var(--text-muted, #9ca3af)' }}
            axisLine={false}
            tickLine={false}
            width={38}
          />
          <Tooltip content={<ChartTooltip formatLabel={formatTime} formatValue={formatValue} />} />
          <Line
            type="monotone"
            dataKey={dataKey}
            stroke={color}
            strokeWidth={2}
            dot={false}
            activeDot={{ r: 3, strokeWidth: 0 }}
            name={title}
          />
        </LineChart>
      </ResponsiveContainer>
    </ChartCard>
  )
}

// ── 标签分布：横向条形图，点击条形把该标签加入筛选 ──
const TagDistributionChart = ({ rows, onSelectTag }) => {
  const height = Math.max(120, rows.length * 24 + 16)
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart
        data={rows}
        layout="vertical"
        margin={{ top: 4, right: 36, left: 0, bottom: 0 }}
        barCategoryGap={4}
      >
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border-light, #e5e7eb)" horizontal={false} />
        <XAxis type="number" hide />
        <YAxis
          type="category"
          dataKey="label"
          width={88}
          tick={{ fontSize: 11, fill: 'var(--text-muted, #9ca3af)' }}
          axisLine={false}
          tickLine={false}
        />
        <Tooltip
          cursor={{ fill: 'rgba(255,255,255,0.05)' }}
          content={<ChartTooltip formatLabel={(_, payload) => {
            const row = payload?.[0]?.payload
            return row ? `${row.group} · ${row.label}` : ''
          }} formatValue={formatCount} />}
        />        <Bar
          dataKey="count"
          name="数据条数"
          radius={[0, 4, 4, 0]}
          maxBarSize={14}
          className="tag-dist-bar"
          onClick={(entry) => {
            if (entry?.payload) onSelectTag(entry.payload.key)
          }}
        >
          {rows.map(row => (
            <Cell key={row.key} fill={row.color || NEUTRAL_TAG_COLOR} />
          ))}
          <LabelList dataKey="count" position="right" fontSize={11} fill="var(--text-muted, #9ca3af)" />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}

// ── 标签趋势：按日期的堆叠面积图 ───────────────────
const TagTrendChart = ({ data, series }) => {
  const formatDate = (value) => (typeof value === 'string' ? value.slice(5) : value)

  return (
    <ResponsiveContainer width="100%" height={220}>
      <AreaChart data={data} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border-light, #e5e7eb)" />
        <XAxis
          dataKey="date"
          tickFormatter={formatDate}
          tick={{ fontSize: 10, fill: 'var(--text-muted, #9ca3af)' }}
          axisLine={{ stroke: 'var(--border-light, #e5e7eb)' }}
          tickLine={false}
          minTickGap={24}
        />
        <YAxis
          tick={{ fontSize: 10, fill: 'var(--text-muted, #9ca3af)' }}
          axisLine={false}
          tickLine={false}
          width={36}
          allowDecimals={false}
        />
        <Tooltip content={<ChartTooltip formatLabel={(v) => formatDate(v)} formatValue={formatCount} />} />
        <Legend wrapperStyle={{ fontSize: 11 }} itemSorter={null} />
        {series.map(item => (
          <Area
            key={item.key}
            type="monotone"
            dataKey={item.key}
            name={item.label}
            stackId="tag"
            stroke={item.color}
            fill={item.color}
            fillOpacity={0.35}
            strokeWidth={1.5}
            dot={false}
            activeDot={{ r: 3, strokeWidth: 0 }}
          />
        ))}
      </AreaChart>
    </ResponsiveContainer>
  )
}

// ── 标签来源构成：环形图 + 数量 / 占比 ──────────────
const TagSourceChart = ({ bySource = {} }) => {
  const rows = TAG_SOURCE_META.map(meta => ({ ...meta, value: formatCount(bySource[meta.key]) }))
  const total = rows.reduce((sum, row) => sum + row.value, 0)
  const slices = rows.filter(row => row.value > 0)

  return (
    <div className="tag-source-layout">
      <div className="tag-source-donut">
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie
              data={slices}
              dataKey="value"
              nameKey="label"
              innerRadius="68%"
              outerRadius="100%"
              paddingAngle={2}
              stroke="none"
              startAngle={90}
              endAngle={-270}
            >
              {slices.map(slice => (
                <Cell key={slice.key} fill={slice.color} />
              ))}
            </Pie>
            <text x="50%" y="50%" textAnchor="middle" dominantBaseline="middle" className="tag-source-center">
              {total}
            </text>
            <text x="50%" y="50%" dy={16} textAnchor="middle" className="tag-source-center-label">
              标签数
            </text>
          </PieChart>
        </ResponsiveContainer>
      </div>
      <div className="tag-source-legend">
        {rows.map(row => {
          const pct = total > 0 ? Math.round((row.value / total) * 100) : 0
          return (
            <div key={row.key} className="tag-source-row">
              <span className="tag-source-dot" style={{ backgroundColor: row.color }}></span>
              <span className="tag-source-name">{row.label}</span>
              <span className="tag-source-count">{row.value}</span>
              <span className="tag-source-pct">{pct}%</span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

// ── 主组件 ────────────────────────────────────────
const DataAnalyze = () => {
  const { user } = useAuth()

  const [metaLoading, setMetaLoading] = useState(true)
  const [tagOptionsLoading, setTagOptionsLoading] = useState(false)
  const [querying, setQuerying] = useState(false)
  const [error, setError] = useState(null)

  const [devices, setDevices] = useState([])
  const [sessions, setSessions] = useState([])
  // 标签筛选项：按标签组分组返回
  const [tagGroups, setTagGroups] = useState([])

  // 筛选条件：时间范围 / 数据大类 / 监测指标 / 设备 / 采集会话 / 标签
  const [timeRange, setTimeRange] = useState('month')
  const [category, setCategory] = useState('all')
  const [metric, setMetric] = useState('all')
  const [selectedDeviceIds, setSelectedDeviceIds] = useState([])
  const [selectedSessionIds, setSelectedSessionIds] = useState([])
  const [selectedTagIds, setSelectedTagIds] = useState([])
  const [tagMatch, setTagMatch] = useState('any')

  const [statistics, setStatistics] = useState(EMPTY_STATISTICS)
  const [timeseries, setTimeseries] = useState({})
  const [rangeLabel, setRangeLabel] = useState('')

  // 标签分析：统计结果 / 标签组筛选
  const [tagStats, setTagStats] = useState(null)
  const [tagStatsLoading, setTagStatsLoading] = useState(false)
  const [tagGroupFilter, setTagGroupFilter] = useState('all')

  // 放大查看的图表（null 表示未打开）
  const [expandedChart, setExpandedChart] = useState(null)

  // ── 加载筛选项（设备 / 采集会话）──
  const loadMeta = useCallback(async () => {
    if (!user?.id) return
    setMetaLoading(true)
    try {
      const [devicesRes, sessionsData] = await Promise.all([
        deviceService.getDevices(),
        collectionSessionService.getSessions({ limit: 100 })
      ])
      setDevices(Array.isArray(devicesRes) ? devicesRes : (devicesRes?.data || []))
      setSessions(sessionsData || [])
    } catch (err) {
      console.error('获取分析筛选项失败:', err)
      setError('获取设备/任务列表失败，请稍后再试')
    } finally {
      setMetaLoading(false)
    }
  }, [user?.id])

  // ── 加载标签筛选项（独立于设备 / 任务，失败不影响其它筛选项）──
  const loadTagOptions = useCallback(async () => {
    if (!user?.id) return
    setTagOptionsLoading(true)
    try {
      // getTagOptions 直接返回 { groups }
      const res = await rawDataService.getTagOptions()
      setTagGroups(res?.groups || [])
    } catch (err) {
      console.error('获取标签筛选项失败:', err)
      setTagGroups([])
    } finally {
      setTagOptionsLoading(false)
    }
  }, [user?.id])

  useEffect(() => { loadMeta() }, [loadMeta])
  useEffect(() => { loadTagOptions() }, [loadTagOptions])

  // ── 选择逻辑 ──
  // 空选 = 不限；设备与会话是「与」关系，最终落到 session_ids 上
  // （后端按 session 聚合，设备通过 session.device_id 间接过滤）
  const effectiveSessionIds = useMemo(() => {
    const deviceFilterActive =
      selectedDeviceIds.length > 0 && selectedDeviceIds.length < devices.length
    const sessionFilterActive =
      selectedSessionIds.length > 0 && selectedSessionIds.length < sessions.length

    if (!deviceFilterActive && !sessionFilterActive) return null // null = 不限制

    return sessions
      .filter(s => !deviceFilterActive || selectedDeviceIds.includes(s.device_id))
      .filter(s => !sessionFilterActive || selectedSessionIds.includes(s.id))
      .map(s => s.id)
  }, [sessions, devices, selectedDeviceIds, selectedSessionIds])

  // 当前筛选命中的会话（用于「涉及设备」统计）
  const scopedSessions = useMemo(() => {
    if (!effectiveSessionIds) return sessions
    const idSet = new Set(effectiveSessionIds)
    return sessions.filter(s => idSet.has(s.id))
  }, [sessions, effectiveSessionIds])

  const deviceOptions = useMemo(() => devices.map(d => ({
    value: d.id,
    label: d.name || d.model || d.device_type || `设备 ${String(d.id).slice(0, 8)}`
  })), [devices])

  const sessionOptions = useMemo(() => sessions.map(s => ({
    value: s.id,
    label: [s.mission_name || s.mission_type, s.field_name].filter(Boolean).join(' · ')
      || `任务 ${String(s.id).slice(0, 8)}`
  })), [sessions])

  const metricOptions = useMemo(() => {
    const subtypes = (CATEGORY_CONFIG[category] || CATEGORY_CONFIG.all).subtypes
    return [
      { value: 'all', label: '全部指标' },
      ...subtypes.map(k => ({ value: k, label: METRIC_CONFIG[k]?.label || k }))
    ]
  }, [category])

  // 标签多选项：平铺所有标签组下的标签，标签名前带上所属标签组名以便区分
  const tagFilterOptions = useMemo(() => tagGroups.flatMap(group => (
    (group.tags || [])
      .filter(tag => tag.enabled !== false)
      .map(tag => ({
        value: String(tag.id),
        label: [group.name, tag.label].filter(Boolean).join(' · ')
      }))
  )), [tagGroups])

  // ── 标签筛选参数 ──
  // 未选标签时不传参；选中的标签按 tag_ids（标签组体系）/ free_tags（自由文本）拆分
  const tagParams = useMemo(() => {
    if (selectedTagIds.length === 0) return {}
    const { tag_ids, free_tags } = rawDataService.splitTagSelection(selectedTagIds)
    return { tag_ids, free_tags, tag_match: tagMatch }
  }, [selectedTagIds, tagMatch])

  // ── 公共请求参数 ──
  const buildQueryParams = useCallback(() => {
    const { start, end } = resolveRange(timeRange)
    const base = { user_id: user.id }
    if (start) base.start_time = start.toISOString()
    base.end_time = end.toISOString()
    if (effectiveSessionIds) base.session_ids = effectiveSessionIds.join(',')

    const statsParams = { ...base }
    if (category !== 'all') statsParams.data_type = category
    if (metric !== 'all') statsParams.data_subtype = metric

    return { start, end, base, statsParams }
  }, [user, timeRange, category, metric, effectiveSessionIds])

  // ── 加载统计数据 + 时序数据 ──
  const loadAnalysis = useCallback(async () => {
    if (!user?.id || sessions.length === 0) return

    // 筛选后没有任何命中的任务，直接给出空结果（否则空 session_ids 会被后端当成「不限制」）
    if (effectiveSessionIds && effectiveSessionIds.length === 0) {
      setStatistics(EMPTY_STATISTICS)
      setTimeseries({})
      setError(null)
      return
    }

    setQuerying(true)
    setError(null)

    try {
      const { start, end, base, statsParams } = buildQueryParams()

      const wantedSubtypes = metric !== 'all'
        ? [metric]
        : ((CATEGORY_CONFIG[category] || CATEGORY_CONFIG.all).subtypes)

      const seriesParams = { ...base, limit: 200 }
      if (wantedSubtypes.length > 0) seriesParams.data_subtypes = wantedSubtypes.join(',')

      // 标签筛选作用于页面全部统计与图表
      const [statsRes, seriesRes] = await Promise.all([
        rawDataService.getRawDataStatistics({ ...statsParams, ...tagParams }),
        rawDataService.getTimeseriesData({ ...seriesParams, ...tagParams })
      ])

      setStatistics(statsRes?.code === 200 ? (statsRes.data || EMPTY_STATISTICS) : EMPTY_STATISTICS)
      if (statsRes?.code !== 200) setError(statsRes?.message || '获取分析数据失败')

      setTimeseries(seriesRes?.code === 200 && seriesRes.data?.series ? seriesRes.data.series : {})
      setRangeLabel(`${formatDay(start)} ~ ${formatDay(end)}`)
    } catch (err) {
      console.error('获取分析数据失败:', err)
      setError('获取分析数据失败，请稍后再试')
    } finally {
      setQuerying(false)
    }
  }, [user, sessions.length, effectiveSessionIds, category, metric, buildQueryParams, tagParams])

  useEffect(() => { loadAnalysis() }, [loadAnalysis])

  // ── 加载标签分析（参数与统计请求一致，另加可选的标签组）──
  const loadTagStats = useCallback(async () => {
    if (!user?.id || sessions.length === 0) return

    if (effectiveSessionIds && effectiveSessionIds.length === 0) {
      setTagStats(EMPTY_TAG_STATS)
      return
    }

    setTagStatsLoading(true)
    try {
      const { statsParams } = buildQueryParams()
      const params = { ...statsParams, ...tagParams }
      if (tagGroupFilter !== 'all') params.group_id = tagGroupFilter

      const res = await rawDataService.getTagStats(params)
      // 兼容返回体带 / 不带 code 包装两种情况
      const data = res?.code === 200 ? res.data : (res?.by_tag ? res : null)
      if (data) {
        setTagStats({ ...EMPTY_TAG_STATS, ...data })
      } else {
        setTagStats(EMPTY_TAG_STATS)
        setError(res?.message || '获取标签统计失败')
      }
    } catch (err) {
      console.error('获取标签统计失败:', err)
      setTagStats(EMPTY_TAG_STATS)
      setError('获取标签统计失败，请稍后再试')
    } finally {
      setTagStatsLoading(false)
    }
  }, [user, sessions.length, effectiveSessionIds, tagParams, tagGroupFilter, buildQueryParams])

  useEffect(() => { loadTagStats() }, [loadTagStats])

  // ── 筛选事件处理 ──
  const handleCategoryChange = (e) => {
    setCategory(e.target.value)
    setMetric('all') // 大类变化后原指标可能已不在候选内
  }

  // 点击标签分布中的条形：把该标签加入上方筛选（已存在则不重复）
  const handleSelectTag = (key) => {
    setSelectedTagIds(prev => (prev.includes(key) ? prev : [...prev, key]))
  }

  const handleReset = () => {
    setTimeRange('month')
    setCategory('all')
    setMetric('all')
    setSelectedDeviceIds([])
    setSelectedSessionIds([])
    setSelectedTagIds([])
    setTagMatch('any')
    setTagGroupFilter('all')
  }

  const handleRefresh = () => {
    loadMeta()
    loadTagOptions()
    loadAnalysis()
    loadTagStats()
  }

  // ── 顶部统计栏数据 ──
  const barItems = useMemo(() => {
    const involvedDevices = new Set(scopedSessions.map(s => s.device_id).filter(Boolean)).size
    const tagged = tagStats ? tagStats.tagged_records : null
    return [
      {
        key: 'records',
        icon: Database,
        label: '数据记录',
        value: statistics.total_records,
        tone: 'primary'
      },
      {
        key: 'tagged',
        icon: Tags,
        label: '已标注数据',
        // 明确显示「0 条」；统计未取到时给出具体说明，不留「-」
        value: tagged === null ? '暂未获取' : `${tagged} 条`,
        suffix: tagStats ? `共 ${tagStats.total_records} 条，未标注 ${tagStats.untagged_records} 条` : '标签统计暂不可用，请刷新重试',
        tone: 'success'
      },
      {
        key: 'sessions',
        icon: ListChecks,
        label: '涉及任务',
        value: statistics.session_count,
        tone: 'success'
      },
      {
        key: 'metrics',
        icon: Layers,
        label: '覆盖指标',
        value: Object.keys(statistics.data_types || {}).length,
        tone: 'info'
      },
      {
        key: 'devices',
        icon: Cpu,
        label: '涉及设备',
        value: involvedDevices,
        tone: 'warning'
      }
    ]
  }, [statistics, scopedSessions, tagStats])

  // ── 时序图：只渲染真正有数据的指标 ──
  const visibleSeries = useMemo(() => {
    const order = Object.keys(METRIC_CONFIG)
    return Object.keys(timeseries)
      .filter(k => Array.isArray(timeseries[k]) && timeseries[k].length > 0)
      .sort((a, b) => {
        const ia = order.indexOf(a)
        const ib = order.indexOf(b)
        return (ia === -1 ? 999 : ia) - (ib === -1 ? 999 : ib)
      })
  }, [timeseries])

  // ── 数据分布（同时供小图与放大视图使用）──
  const distributionRows = useMemo(() => (
    Object.entries(statistics.data_types || {})
      .map(([key, value]) => {
        const cfg = METRIC_CONFIG[key] || { label: key, color: '#95a5a6' }
        return { key, label: cfg.label, color: cfg.color, value }
      })
      .sort((a, b) => b.value - a.value)
  ), [statistics])

  const renderBarChart = (rows) => {
    if (!rows || rows.length === 0) {
      return <p className="no-data">暂无数据</p>
    }
    const maxValue = Math.max(...rows.map(r => r.value))
    return (
      <div className="simple-chart">
        {rows.map(({ key, label, value, color }) => (
          <div key={key} className="chart-bar-wrapper">
            <div className="chart-bar-label">{label}</div>
            <div className="chart-bar-container">
              <div className="chart-bar" style={{ width: `${(value / maxValue) * 100}%`, backgroundColor: color }} />
              <span className="chart-bar-value">{value}</span>
            </div>
          </div>
        ))}
      </div>
    )
  }

  // ── 标签分析派生数据 ──
  const hasTagData = (tagStats?.by_tag?.length || 0) > 0

  // 标签组下拉：来自标签选项，补充统计结果中出现但选项里没有的组
  const tagGroupOptions = useMemo(() => {
    const map = new Map()
    tagGroups.forEach(group => map.set(String(group.id), { value: String(group.id), label: group.name || `标签组 ${group.id}` }))
    ;(tagStats?.by_group || []).forEach(group => {
      const id = String(group.group_id || '')
      if (id && !map.has(id)) map.set(id, { value: id, label: group.tag_category || id })
    })
    return [{ value: 'all', label: '全部标签组' }, ...map.values()]
  }, [tagGroups, tagStats])

  // 标签分布行：按用量降序，只展示前若干条
  const tagDistRows = useMemo(() => (
    (tagStats?.by_tag || []).slice(0, TAG_DIST_MAX_ROWS).map(row => ({
      key: tagKeyOf(row),
      label: row.tag_value,
      group: row.tag_category,
      color: row.color || NEUTRAL_TAG_COLOR,
      count: formatCount(row.count)
    }))
  ), [tagStats])

  const tagDistTruncated = (tagStats?.by_tag?.length || 0) > TAG_DIST_MAX_ROWS

  // 标签来源合计
  const tagSourceTotal = TAG_SOURCE_META.reduce(
    (sum, meta) => sum + formatCount(tagStats?.by_source?.[meta.key]),
    0
  )

  // 标签趋势：序列按 by_tag 用量顺序排列，缺失日期补 0 以便堆叠
  const tagTrend = useMemo(() => {
    const trend = tagStats?.trend || []
    const present = new Set()
    trend.forEach(item => Object.keys(item.counts || {}).forEach(key => present.add(key)))

    const series = []
    let fallbackIndex = 0
    ;(tagStats?.by_tag || []).forEach(row => {
      const key = tagKeyOf(row)
      if (!present.has(key)) return
      const color = row.color || TAG_TREND_PALETTE[fallbackIndex % TAG_TREND_PALETTE.length]
      if (!row.color) fallbackIndex += 1
      series.push({ key, label: row.tag_value, color })
    })

    const data = trend.map(item => {
      const point = { date: item.date }
      series.forEach(s => { point[s.key] = formatCount(item.counts?.[s.key]) })
      return point
    })
    return { series, data }
  }, [tagStats])

  // ── 统计明细表 ──
  const formatMetricValue = (value, unit) => {
    if (value === undefined || value === null || value === '') return '-'
    const raw = String(value).trim()
    if (raw.includes(' ')) return raw // 后端已带单位
    const num = parseFloat(raw)
    if (isNaN(num)) return raw
    return unit ? `${num.toFixed(2)} ${unit}` : num.toFixed(2)
  }

  const statsColumns = [
    {
      title: '监测指标',
      dataIndex: 'label',
      render: (label, row) => (
        <>
          <span className="type-indicator" style={{ backgroundColor: row.color }}></span>
          {label}
        </>
      )
    },
    { title: '记录数', dataIndex: 'count' },
    { title: '平均值', dataIndex: 'avg', render: (v, row) => formatMetricValue(v, row.unit) },
    { title: '最小值', dataIndex: 'min', render: (v, row) => formatMetricValue(v, row.unit) },
    { title: '最大值', dataIndex: 'max', render: (v, row) => formatMetricValue(v, row.unit) }
  ]

  const statsRows = useMemo(() => (
    Object.entries(statistics.data_types || {})
      .map(([key, count]) => {
        const cfg = METRIC_CONFIG[key] || { label: key, unit: '', color: '#95a5a6' }
        return {
          key,
          label: cfg.label,
          color: cfg.color,
          unit: cfg.unit,
          count,
          avg: statistics.average_values?.[key],
          min: statistics.min_values?.[key],
          max: statistics.max_values?.[key]
        }
      })
      .sort((a, b) => b.count - a.count)
  ), [statistics])

  const hasScope = !(effectiveSessionIds && effectiveSessionIds.length === 0)

  return (
    <div className="dashboard-data-analyze">
      <PageHeader
        icon={BarChart3}
        title="数据分析"
        description="按时间、设备、任务、指标与标签多维度分析采集数据"
        actions={
          <Button
            variant="outline"
            size="small"
            icon={RefreshCw}
            onClick={handleRefresh}
            disabled={metaLoading || querying}
          >
            刷新
          </Button>
        }
      />

      <FilterPanel onReset={handleReset}>
        <FilterSelect
          label="时间范围"
          name="timeRange"
          value={timeRange}
          onChange={(e) => setTimeRange(e.target.value)}
          options={TIME_RANGE_OPTIONS}
        />
        <FilterSelect
          label="数据大类"
          name="category"
          value={category}
          onChange={handleCategoryChange}
          options={CATEGORY_OPTIONS}
        />
        <FilterSelect
          label="监测指标"
          name="metric"
          value={metric}
          onChange={(e) => setMetric(e.target.value)}
          options={metricOptions}
          disabled={metricOptions.length <= 1}
        />
        <FilterMultiSelect
          label="采集设备"
          value={selectedDeviceIds}
          options={deviceOptions}
          onChange={setSelectedDeviceIds}
          disabled={metaLoading}
        />
        <FilterMultiSelect
          label="采集任务"
          value={selectedSessionIds}
          options={sessionOptions}
          onChange={setSelectedSessionIds}
          disabled={metaLoading}
        />
        <FilterMultiSelect
          label="标签"
          value={selectedTagIds}
          options={tagFilterOptions}
          onChange={setSelectedTagIds}
          disabled={metaLoading || tagOptionsLoading}
        />
        <FilterSelect
          label="标签匹配"
          name="tagMatch"
          value={tagMatch}
          onChange={(e) => setTagMatch(e.target.value)}
          options={TAG_MATCH_OPTIONS}
          disabled={selectedTagIds.length === 0}
        />
      </FilterPanel>

      <StatsBar
        items={barItems}
        loading={querying || metaLoading || tagStatsLoading}
        extra={rangeLabel ? `统计区间 ${rangeLabel}` : null}
      />

      {error && <div className="error-message">{error}</div>}

      {metaLoading ? (
        <div className="loading-state"><div className="spinner"></div><p>加载筛选项中...</p></div>
      ) : (
        <>
          {!hasScope && (
            <div className="analyze-hint">
              当前设备 / 任务筛选没有匹配到任何采集任务，请调整筛选条件。
            </div>
          )}

          {/* ── 时序折线图 ── */}
          <div className="chart-section">
            <h2>时序趋势<span className="chart-section-hint">点击图表可放大查看</span></h2>
            {visibleSeries.length === 0 ? (
              querying ? (
                <div className="loading-state"><div className="spinner"></div><p>正在查询...</p></div>
              ) : (
                <p className="no-data">当前筛选条件下暂无时序数据</p>
              )
            ) : (
              <div className="charts-grid">
                {visibleSeries.map((key, index) => {
                  const cfg = METRIC_CONFIG[key] || { label: key, unit: '', color: '#95a5a6' }
                  const span = visibleSeries.length === 1 ? 4 : (index === 0 ? 2 : 1)
                  return (
                    <LineChartCard
                      key={key}
                      title={cfg.label}
                      data={timeseries[key]}
                      dataKey="value"
                      color={cfg.color}
                      unit={cfg.unit}
                      span={span}
                      loading={querying}
                      onExpand={() => setExpandedChart({
                        type: 'line',
                        title: cfg.label,
                        unit: cfg.unit,
                        color: cfg.color,
                        data: timeseries[key]
                      })}
                    />
                  )
                })}
              </div>
            )}
          </div>

          {/* ── 数据分布 + 统计明细（同一行）── */}
          <div className="analyze-duo">
            <div className="chart-section">
              <h2>数据分布</h2>
              <ChartCard
                title="各指标记录数"
                unit="条"
                loading={querying}
                empty={distributionRows.length === 0}
                emptyText="当前筛选条件下暂无数据"
                onExpand={() => setExpandedChart({
                  type: 'bar',
                  title: '数据分布',
                  unit: '条',
                  color: '#22c55e',
                  data: distributionRows
                })}
              >
                {renderBarChart(distributionRows)}
              </ChartCard>
            </div>

            <div className="chart-section">
              <h2>统计明细</h2>
              <div className="stats-table-wrap">
                <DataTable
                  columns={statsColumns}
                  data={statsRows}
                  loading={false}
                  querying={querying}
                  rowKey="key"
                  emptyMessage="暂无统计数据"
                />
              </div>
            </div>
          </div>

          {/* ── 标签分析 ── */}
          <div className="chart-section">
            <h2>
              标签分析
              <span className="chart-section-hint">点击「标签分布」中的条形可把该标签加入上方筛选</span>
            </h2>
            {!hasTagData ? (
              tagStatsLoading && !tagStats ? (
                <div className="loading-state"><div className="spinner"></div><p>正在统计标签...</p></div>
              ) : (
                <p className="analyze-tag-empty">
                  当前筛选范围内还没有数据带有标签，可在
                  <Link className="analyze-tag-link" to="/dashboard/annotation">数据标注页</Link>
                  为数据打标
                </p>
              )
            ) : (
              <div className="charts-grid">
                <ChartCard
                  span={2}
                  title="标签分布"
                  unit="条"
                  description={tagDistTruncated
                    ? `按用量降序，仅显示前 ${TAG_DIST_MAX_ROWS} 个标签`
                    : '按用量降序，条形颜色为所属标签组颜色'}
                  loading={tagStatsLoading}
                  empty={tagDistRows.length === 0}
                  emptyText="当前标签组下暂无标签数据"
                  extra={(
                    <select
                      className="chart-card-select"
                      aria-label="按标签组筛选"
                      value={tagGroupFilter}
                      onChange={(e) => setTagGroupFilter(e.target.value)}
                    >
                      {tagGroupOptions.map(option => (
                        <option key={option.value} value={option.value}>{option.label}</option>
                      ))}
                    </select>
                  )}
                >
                  <TagDistributionChart rows={tagDistRows} onSelectTag={handleSelectTag} />
                </ChartCard>

                <ChartCard
                  span={2}
                  title="来源构成"
                  unit="个标签"
                  description="人工 / AI / 已复核 三类来源的标签数量与占比"
                  loading={tagStatsLoading}
                  empty={tagSourceTotal === 0}
                  emptyText="暂无来源数据"
                >
                  <TagSourceChart bySource={tagStats?.by_source} />
                </ChartCard>

                <ChartCard
                  span={4}
                  title="标签趋势"
                  unit="个标签"
                  description="按日期统计用量前 12 的标签，每个标签一条序列"
                  loading={tagStatsLoading}
                  empty={tagTrend.series.length === 0}
                  emptyText="当前筛选范围内暂无标签趋势数据"
                >
                  <TagTrendChart data={tagTrend.data} series={tagTrend.series} />
                </ChartCard>
              </div>
            )}
          </div>
        </>
      )}

      <ChartDetailModal
        chart={expandedChart}
        onClose={() => setExpandedChart(null)}
      />
    </div>
  )
}

export default DataAnalyze
