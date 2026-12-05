/**
 * 数据类型/子类型共享常量。
 * 与 DataView 的翻译映射保持一致；新的子类型加入后两处同步。
 */
export const DATA_SUBTYPE_GROUPS = [
  {
    type: 'file',
    label: '文件数据',
    subtypes: [
      { value: 'rgb', label: 'RGB图像' },
      { value: 'nir', label: '近红外图像' },
      { value: 'red_edge', label: '红边图像' },
      { value: 'multispectral', label: '多光谱图像' },
      { value: 'thermal', label: '热成像' },
      { value: 'video', label: '视频' }
    ]
  },
  {
    type: 'environmental',
    label: '环境数据',
    subtypes: [
      { value: 'temperature', label: '温度' },
      { value: 'humidity', label: '湿度' },
      { value: 'pressure', label: '气压' },
      { value: 'wind_speed', label: '风速' },
      { value: 'co2', label: 'CO2浓度' },
      { value: 'light', label: '光照强度' }
    ]
  },
  {
    type: 'soil',
    label: '土壤数据',
    subtypes: [
      { value: 'ph', label: 'pH值' },
      { value: 'moisture', label: '土壤湿度' },
      { value: 'ec', label: '电导率' },
      { value: 'temperature_soil', label: '土壤温度' }
    ]
  }
]

/** 所有子类型的中文标签映射 */
export const DATA_SUBTYPE_LABELS = Object.fromEntries(
  DATA_SUBTYPE_GROUPS.flatMap((g) => g.subtypes.map((s) => [s.value, s.label]))
)
