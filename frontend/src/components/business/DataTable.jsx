import { Table, Button } from '@/components/ui'
import './DataTable.css'

const DataTable = ({
  columns,
  data,
  loading = false,
  querying = false,
  loadingText,
  emptyMessage = '暂无数据',
  pagination = null,
  onRowClick,
  onRefresh,
  rowKey = 'id',
  className = ''
}) => {
  // querying 为「筛选条件已变更、结果尚未返回」的中间态，用于和真正的空数据区分
  const isLoading = loading || querying
  const totalPages = pagination
    ? Math.max(1, Math.ceil(pagination.total / pagination.pageSize))
    : 1

  return (
    <div className={`data-table ${querying ? 'is-querying' : ''} ${className}`.trim()}>
      {onRefresh && (
        <div className="data-table-header">
          <Button size="small" variant="outline" onClick={onRefresh}>
            刷新
          </Button>
        </div>
      )}
      <Table
        columns={columns}
        data={data}
        loading={isLoading}
        querying={querying}
        loadingText={loadingText}
        emptyMessage={emptyMessage}
        onRowClick={onRowClick}
        rowKey={rowKey}
      />
      {pagination && (
        <div className="data-table-footer">
          <div className="data-table-pagination">
            <div className="pagination-controls">
              <Button
                size="small"
                variant="ghost"
                onClick={() => pagination.onPageChange(pagination.currentPage - 1)}
                disabled={pagination.currentPage <= 1}
              >
                上一页
              </Button>
              <span className="pagination-info">
                第 {pagination.currentPage} / {totalPages} 页
              </span>
              <Button
                size="small"
                variant="ghost"
                onClick={() => pagination.onPageChange(pagination.currentPage + 1)}
                disabled={pagination.currentPage >= totalPages}
              >
                下一页
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default DataTable
