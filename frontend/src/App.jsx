import { Routes, Route, useLocation } from 'react-router-dom'
import { DeployTasksFab } from '@/components/deploy/DeployTasksFab'
import { useEffect } from 'react'
import { AuthProvider } from './hooks/auth/useAuth'
import { Home, About, Contact, Login, Register, ForgotPassword, Dashboard, Feedback, NotFound, Overview, Fields, Devices, Sessions, DataView, DataAnalyze, Annotation, System, Logs, AlgorithmSquare, AlgorithmUse, KeyManagement, AdminOverview, UserManagement, UsageManagement, AlgorithmManagement, DatabaseAdmin, RemoteControl } from './pages'
import { ToastContainer } from './components/ui'
import './App.css'

function AppContent() {
  const location = useLocation()
  
  useEffect(() => {
    // 在Dashboard及其子页面应用主题
    if (location.pathname.startsWith('/dashboard')) {
      const savedTheme = localStorage.getItem('theme') || 'default'
      if (savedTheme === 'default') {
        document.documentElement.removeAttribute('data-theme')
      } else {
        document.documentElement.setAttribute('data-theme', savedTheme)
      }
    } else {
      // 非Dashboard页面移除主题属性
      document.documentElement.removeAttribute('data-theme')
    }
  }, [location.pathname]) // 路径变化时重新检查登录状态和主题
  
  console.log('App组件已加载')
  
  return (
    <div className="App">
      <main>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/index" element={<Home />} />
          <Route path="/about" element={<About />} />
          <Route path="/contact" element={<Contact />} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/feedback" element={<Feedback />} />
          
          {/* Dashboard 路由及其子路由 */}
          <Route path="/dashboard" element={<Dashboard />}>
            <Route index element={<Overview />} />
            <Route path="fields" element={<Fields />} />
            <Route path="devices" element={<Devices />} />
            <Route path="sessions" element={<Sessions />} />
            <Route path="data-view" element={<DataView />} />
            <Route path="data-analyze" element={<DataAnalyze />} />
            <Route path="annotation" element={<Annotation />} />
            <Route path="system" element={<System />} />
            <Route path="logs" element={<Logs />} />
            <Route path="algorithm-square" element={<AlgorithmSquare />} />
            <Route path="algorithm-use/:algorithmId" element={<AlgorithmUse />} />
            <Route path="api-keys" element={<KeyManagement />} />
            <Route path="admin-overview" element={<AdminOverview />} />
            <Route path="admin-users" element={<UserManagement />} />
            <Route path="admin-usage" element={<UsageManagement />} />
            <Route path="admin-algorithms" element={<AlgorithmManagement />} />
            <Route path="database-admin" element={<DatabaseAdmin />} />
          </Route>

          {/* 独立全屏远程控制台（不套用控制面板侧边栏） */}
          <Route path="/remote_control/:deviceId" element={<RemoteControl />} />

          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
      <ToastContainer />
    </div>
  )
}

function App() {
  return (
    <AuthProvider>
      <AppContent />
    </AuthProvider>
  )
}

export default App