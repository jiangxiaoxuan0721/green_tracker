import { useState, useEffect } from 'react'
import { Tags, Layers, LayoutGrid } from 'lucide-react'
import { PageHeader, Button } from '@/components/ui'
import AnnotationWorkbench from './AnnotationWorkbench'
import LabelSchemaManager from './LabelSchemaManager'
import './Annotation.css'

/**
 * 数据标注页：工作台（对数据包打标签）+ 标签组管理（标注模式配置）。
 * 两个子页面通过 PageHeader 右侧的主按钮切换（相当于其他模块的「上传」按钮）。
 * 标签组变化后需要刷新工作台的启用组面板，通过 schemaVersion 重载。
 */
const Annotation = () => {
  const [activeTab, setActiveTab] = useState('workbench')
  const [tagGroups, setTagGroups] = useState([])
  const [schemaVersion, setSchemaVersion] = useState(0)

  const loadSchema = async () => {
    try {
      const { default: annotationService } = await import('@/services/annotationService')
      setTagGroups(await annotationService.getTagGroups())
    } catch (err) {
      console.error('加载标签组失败:', err)
    }
  }

  useEffect(() => {
    loadSchema()
  }, [schemaVersion])

  return (
    <div className="dashboard-annotation">
      <PageHeader
        icon={Tags}
        title="数据标注"
        description="面向多模态数据包的标注工作台：标签组模式 + 快速切换 + AI 预处理"
        actions={
          <div className="annotation-view-switch">
            <Button
              variant={activeTab === 'workbench' ? 'primary' : 'outline'}
              icon={LayoutGrid}
              onClick={() => setActiveTab('workbench')}
            >
              标注工作台
            </Button>
            <Button
              variant={activeTab === 'schema' ? 'primary' : 'outline'}
              icon={Layers}
              onClick={() => setActiveTab('schema')}
            >
              标签组管理
            </Button>
          </div>
        }
      />

      {activeTab === 'workbench' ? (
        <AnnotationWorkbench key={schemaVersion} tagGroups={tagGroups} />
      ) : (
        <LabelSchemaManager onGroupsChanged={() => setSchemaVersion((v) => v + 1)} />
      )}
    </div>
  )
}

export default Annotation
