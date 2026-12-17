import { useNavigate, Outlet } from 'react-router-dom'
import { useEffect } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useAuth } from '@/hooks/auth/useAuth'
import { 
  LayoutDashboard, Grid3X3, Radio, ListTodo, Database, BarChart3,
  Cpu, Settings, FileText, LogOut, KeyRound, Tags, Server, Users, Boxes
} from 'lucide-react'
import { motion } from 'framer-motion'
import { DeployTasksFab } from '@/components/deploy/DeployTasksFab'
import './Dashboard.css'
import './AdditionalStyles.css'

const ADMIN_PATHS = [
  '/dashboard/admin-overview',
  '/dashboard/admin-users',
  '/dashboard/admin-usage',
  '/dashboard/admin-algorithms',
  '/dashboard/database-admin'
]

const Dashboard = () => {
  const navigate = useNavigate()
  const location = useLocation()
  const { isAuthenticated, isAdmin, loading, logout } = useAuth()

  // 登录检查 + 按角色限制可访问的 Dashboard 页面
  useEffect(() => {
    if (loading) return

    if (!isAuthenticated) {
      navigate('/login', { replace: true })
      return
    }

    const inDashboard = location.pathname.startsWith('/dashboard')
    const inAdminPage = ADMIN_PATHS.some((path) => location.pathname.startsWith(path))

    if (isAdmin && inDashboard && !inAdminPage) {
      navigate('/dashboard/admin-overview', { replace: true })
      return
    }

    if (!isAdmin && inAdminPage) {
      navigate('/dashboard', { replace: true })
    }
  }, [isAuthenticated, isAdmin, loading, location.pathname, navigate])

  // 如果正在验证身份，显示加载状态
  if (loading) {
    return (
      <div className="dashboard">
        <div className="dashboard-content">
          <div style={{
            display: 'flex',
            justifyContent: 'center',
            alignItems: 'center',
            height: '100vh',
            fontSize: '1.2rem',
            color: '#666'
          }}>
            正在验证身份...
          </div>
        </div>
      </div>
    )
  }
  
  // 管理账号：只显示管理内容
  const adminMenuItems = [
    { id: 'admin-overview', label: '平台概览', path: '/dashboard/admin-overview', icon: LayoutDashboard },
    { id: 'admin-users', label: '用户管理', path: '/dashboard/admin-users', icon: Users },
    { id: 'admin-usage', label: '用量管理', path: '/dashboard/admin-usage', icon: BarChart3 },
    { id: 'admin-algorithms', label: '算法管理', path: '/dashboard/admin-algorithms', icon: Boxes },
    { id: 'database-admin', label: '数据库管理', path: '/dashboard/database-admin', icon: Server }
  ]

  // 普通账号：不显示任何管理入口
  const userMenuItems = [
    { id: 'overview', label: '概览', path: '/dashboard', icon: LayoutDashboard },
    { id: 'fields', label: '地块管理', path: '/dashboard/fields', icon: Grid3X3 },
    { id: 'devices', label: '设备管理', path: '/dashboard/devices', icon: Radio },
    { id: 'sessions', label: '任务管理', path: '/dashboard/sessions', icon: ListTodo },
    { id: 'data-view', label: '数据管理', path: '/dashboard/data-view', icon: Database },
    { id: 'data-analyze', label: '数据分析', path: '/dashboard/data-analyze', icon: BarChart3 },
    { id: 'annotation', label: '数据标注', path: '/dashboard/annotation', icon: Tags },
    { id: 'algorithm-square', label: '算法广场', path: '/dashboard/algorithm-square', icon: Cpu },
    { id: 'api-keys', label: '密钥管理', path: '/dashboard/api-keys', icon: KeyRound },
    { id: 'system', label: '系统设置', path: '/dashboard/system', icon: Settings },
    { id: 'logs', label: '日志查看', path: '/dashboard/logs', icon: FileText }
  ]

  const menuItems = isAdmin ? adminMenuItems : userMenuItems

  const handleLogout = () => {
    logout()
    navigate('/')
  }

  const getActiveTab = () => {
    // 根据当前路径确定激活的菜单项
    const currentPath = location.pathname
    
    if (currentPath === '/dashboard') {
      return 'overview'
    }
    
    // 从路径中提取菜单ID
    const pathSegments = currentPath.split('/')
    if (pathSegments.length > 2) {
      return pathSegments[2] // /dashboard/xxx 中的 xxx
    }
    
    return ''
  }

  return (
    <div className="dashboard">
      <div className="dashboard-sidebar">
        <div className="sidebar-header">
          <div className="sidebar-logo">
            <div className="logo-icon">
              <Cpu size={24} />
            </div>
            <h2>控制面板</h2>
          </div>
          <motion.button 
            className="logout-btn" 
            onClick={handleLogout}
            whileHover={{ scale: 1.02 }}
            whileTap={{ scale: 0.98 }}
          >
            <LogOut size={16} />
            退出
          </motion.button>
        </div>
        <ul className="sidebar-menu">
          {menuItems.map((item, index) => {
            const Icon = item.icon
            const isActive = getActiveTab() === item.id
            return (
              <motion.li 
                key={item.id}
                initial={{ opacity: 0, x: -20 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{ delay: index * 0.05 }}
              >
                <Link 
                  to={item.path}
                  className={`menu-link ${isActive ? 'active' : ''}`}
                >
                  <span className="menu-icon-wrapper">
                    <Icon size={18} className="menu-icon" />
                    {isActive && <span className="active-indicator"></span>}
                  </span>
                  <span className="menu-label">{item.label}</span>
                </Link>
              </motion.li>
            )
          })}
        </ul>
      </div>
      <div className="dashboard-content">
        {/* 构建任务栏：普通用户功能，管理员界面不显示 */}
        {!isAdmin && <DeployTasksFab />}
        <div className="content-section">
          <Outlet />
        </div>
      </div>
    </div>
  )
}

export default Dashboard