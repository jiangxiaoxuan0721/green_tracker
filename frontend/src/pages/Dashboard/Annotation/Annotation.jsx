import { useCallback, useEffect, useState } from 'react'
import { Tags, Wand2, Plus } from 'lucide-react'
import { PageHeader, Button, Select, Modal } from '@/components/ui'
import AnnotationWorkbench from './AnnotationWorkbench'
import JobCreator from './JobCreator'
import LabelSchemaManager from './LabelSchemaManager'
import AutoTagPanel from './AutoTagPanel'
import annotationService, { errMsg } from '@/services/annotationService'
import useToast from '@/hooks/useToast'
import './Annotation.css'

/**
 * 数据标注页：主页面始终是三栏标注工作台。
 * 页头放标注工作选择、进度文字与「标签管理 / 算法打标 / 新建标注工作」三个入口按钮，
 * 分别打开标签组管理、算法打标与新建标注工作（数据选择器）三个模态框；右栏只保留打标面板。
 */
const Annotation = () => {
  const { error: showError } = useToast()

  const [tagGroups, setTagGroups] = useState([])
  const [jobs, setJobs] = useState([])
  const [jobId, setJobId] = useState('')
  const [showSchema, setShowSchema] = useState(false)
  const [showAlgo, setShowAlgo] = useState(false)
  const [showCreator, setShowCreator] = useState(false)
  const [jumpToReview, setJumpToReview] = useState(0)

  const loadSchema = useCallback(async () => {
    try {
      setTagGroups(await annotationService.getTagGroups())
    } catch (err) {
      console.error('加载标签组失败:', err)
    }
  }, [])

  const loadJobs = useCallback(async (preferFirst = false) => {
    try {
      const list = await annotationService.getJobs()
      setJobs(list)
      if (preferFirst && list.length > 0) {
        setJobId((prev) => (list.some((j) => j.id === prev) ? prev : list[0].id))
      }
    } catch (err) {
      showError(`加载标注工作失败：${errMsg(err)}`)
    }
  }, [showError])

  useEffect(() => {
    loadSchema()
    loadJobs(true)
  }, [loadSchema, loadJobs])

  const currentJob = jobs.find((j) => j.id === jobId) || null

  const handleJobChange = (nextId) => {
    setJobId(nextId)
  }

  const handleJobProgressDelta = useCallback((id, delta) => {
    setJobs((prev) => prev.map((j) => (
      j.id === id ? { ...j, progress_done: Math.max(0, j.progress_done + delta) } : j
    )))
  }, [])

  const handleCreated = async (created) => {
    setShowCreator(false)
    await loadJobs()
    if (created?.id) setJobId(created.id)
  }

  return (
    <div className="dashboard-annotation">
      <PageHeader
        icon={Tags}
        title="数据标注"
        description="先选数据建工作，再在队列里逐个或批量打标；标签组管理与算法打标都在页头的模态框中"
        actions={
          <div className="annotation-header-actions">
            <Select
              name="job"
              className="annotation-job-select"
              value={jobId}
              onChange={(e) => handleJobChange(e.target.value)}
              options={[
                { value: '', label: jobs.length ? '选择标注工作' : '暂无标注工作' },
                ...jobs.map((j) => ({
                  value: j.id,
                  label: `${j.name}（${j.progress_done}/${j.progress_total}）`
                }))
              ]}
            />
            {currentJob && (
              <span className="annotation-job-progress">
                已标注 {currentJob.progress_done} / {currentJob.progress_total}
              </span>
            )}
            <Button variant="outline" icon={Tags} onClick={() => setShowSchema(true)}>
              标签管理
            </Button>
            <Button variant="outline" icon={Wand2} onClick={() => setShowAlgo(true)}>
              算法打标
            </Button>
            <Button variant="primary" icon={Plus} onClick={() => setShowCreator(true)}>
              新建标注工作
            </Button>
          </div>
        }
      />

      <AnnotationWorkbench
        jobs={jobs}
        jobId={jobId}
        tagGroups={tagGroups}
        active={!showCreator && !showAlgo && !showSchema}
        jumpToReview={jumpToReview}
        onJobChange={handleJobChange}
        onJobsChanged={() => loadJobs()}
        onJobProgressDelta={handleJobProgressDelta}
        onOpenCreator={() => setShowCreator(true)}
        onSchemaChanged={loadSchema}
      />

      <Modal
        isOpen={showSchema}
        onClose={() => setShowSchema(false)}
        title="标签组管理"
        size="large"
        className="annotation-modal--schema"
      >
        <LabelSchemaManager groups={tagGroups} onGroupsChanged={loadSchema} />
      </Modal>

      <Modal
        isOpen={showAlgo}
        onClose={() => setShowAlgo(false)}
        title="算法打标"
        size="medium"
        className="annotation-modal--auto"
      >
        <AutoTagPanel
          jobId={jobId}
          tagGroups={tagGroups}
          onSchemaChanged={loadSchema}
          onGroupCreated={() => {
            loadSchema()
            loadJobs()
          }}
          onJumpToReview={() => {
            setShowAlgo(false)
            setJumpToReview((n) => n + 1)
          }}
        />
      </Modal>

      <Modal
        isOpen={showCreator}
        onClose={() => setShowCreator(false)}
        title="新建标注工作"
        size="large"
        className="annotation-modal--creator"
      >
        <JobCreator
          tagGroups={tagGroups}
          onCancel={() => setShowCreator(false)}
          onCreated={handleCreated}
          onOpenAlgorithm={() => {
            setShowCreator(false)
            setShowAlgo(true)
          }}
        />
      </Modal>
    </div>
  )
}

export default Annotation
