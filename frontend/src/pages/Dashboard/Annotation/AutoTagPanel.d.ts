/**
 * 算法打标面板的类型声明（AutoTagPanel.jsx 为 JS 实现，这里补最小类型面，供 .tsx 页面引用）。
 */
import type * as React from 'react'
import type { AnnotationTagGroup } from '@/services/annotationService'

declare const AutoTagPanel: React.FC<{
  /** 当前标注工作 ID；为空时只能查看任务，不能发起打标 */
  jobId: string
  tagGroups: AnnotationTagGroup[]
  /** 标签组 / 标签有增删改时通知父级刷新 */
  onSchemaChanged?: () => void
  /** 按类别自动创建了标签组 */
  onGroupCreated?: (groupId: string) => void
  /** 点击任务里的「待复核」 */
  onJumpToReview?: () => void
}>

export default AutoTagPanel
