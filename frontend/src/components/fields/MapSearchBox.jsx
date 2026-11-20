import { useCallback, useEffect, useRef, useState } from 'react'
import { useAMap } from '@/hooks/fields/useAMap'
// R18：对外输出一律 WGS84（AMap 返回的是 GCJ-02，这里统一转掉）
import { toStorage } from '@/utils/geo'
import './MapSearchBox.css'

const DEBOUNCE_MS = 300

/**
 * 地图地址搜索框（浮层）
 *
 * 纯搜索 UI：输入防抖后调高德 Autocomplete 拉建议，选中后把坐标
 * 转成 WGS84 交给 onLocate（{ lng, lat, name }），定位动作由调用方
 * 通过 canvasRef.locateTo 完成 —— 本组件不持有地图实例。
 */
const MapSearchBox = ({ onLocate }) => {
  const { ready, error } = useAMap()
  const [keyword, setKeyword] = useState('')
  const [tips, setTips] = useState([])
  const [open, setOpen] = useState(false)
  const [searching, setSearching] = useState(false)
  /** 搜索失败时的可读提示；空串 = 无错误 */
  const [errorText, setErrorText] = useState('')
  /**
   * 插件就绪要落 state 而不能只靠 ref：Autocomplete 由 AMap.plugin 异步加载，
   * 用户在就绪前输入时搜索 effect 会因 ref 判空提前返回，且依赖不变不会重跑，
   * 表现为「输入框永远不弹建议」。
   */
  const [autocompleteReady, setAutocompleteReady] = useState(false)
  const autocompleteRef = useRef(null)
  const boxRef = useRef(null)

  /**
   * 初始化搜索插件。JSAPI 2.0 插件异步注册，插件名是 AutoComplete（小写 c），
   * 旧名 Autocomplete 会被 2.0 服务端拒绝下发（空响应体），构造器永远不会出现。
   * 轮询两个名字兼容，AMap.plugin 仅用于主动触发插件加载。
   */
  useEffect(() => {
    if (!ready) return

    let timer = null
    let tries = 0
    const install = () => {
      const AC = window.AMap?.AutoComplete ?? window.AMap?.Autocomplete
      if (!AC) return false
      autocompleteRef.current = new AC({ city: '全国' })
      setAutocompleteReady(true)
      return true
    }

    if (install()) return
    window.AMap.plugin?.('AMap.AutoComplete', () => {})
    timer = setInterval(() => {
      tries += 1
      if (install()) {
        clearInterval(timer)
        return
      }
      if (tries >= 50) {
        clearInterval(timer)
        console.error('[MapSearchBox] AMap.Autocomplete 10s 内未注册，插件加载失败')
      }
    }, 200)
    return () => clearInterval(timer)
  }, [ready])

  const runSearch = useCallback((kw) => {
    const ac = autocompleteRef.current
    if (!ac) {
      setSearching(false)
      setErrorText('搜索插件未就绪，请刷新页面重试')
      setTips([])
      setOpen(true)
      return
    }
    ac.search(kw, (status, result) => {
      setSearching(false)
      // Autocomplete 走高德 Web 服务接口；status='error' 最常见原因是
      // JS Key 未配置安全密钥（VITE_AMAP_SECURITY_CODE）或 Key 无搜索服务权限
      if (status !== 'complete' || !Array.isArray(result?.tips)) {
        setErrorText('搜索服务出错：请检查高德 Key 是否配置了安全密钥（VITE_AMAP_SECURITY_CODE）')
        setTips([])
        setOpen(true)
        return
      }
      setErrorText('')
      // 只接受带有效坐标的建议（区域类 tip 的 location 为空，无法定位）
      const list = result.tips.filter((t) => t.location && typeof t.location.getLng === 'function')
      setTips(list)
      setOpen(true)
    })
  }, [])

  // 输入防抖搜索；插件未就绪 / 无关键词时不发请求
  useEffect(() => {
    if (!autocompleteReady) return
    const kw = keyword.trim()
    if (!kw) {
      setTips([])
      setErrorText('')
      setSearching(false)
      setOpen(false)
      return
    }
    setSearching(true)
    const timer = setTimeout(() => runSearch(kw), DEBOUNCE_MS)
    return () => clearTimeout(timer)
  }, [keyword, autocompleteReady, runSearch])

  // 点击组件外收起下拉
  useEffect(() => {
    const onDocMouseDown = (e) => {
      if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false)
    }
    document.addEventListener('mousedown', onDocMouseDown)
    return () => document.removeEventListener('mousedown', onDocMouseDown)
  }, [])

  const chooseTip = useCallback(
    (tip) => {
      setOpen(false)
      setTips([])
      const [lng, lat] = toStorage([tip.location.getLng(), tip.location.getLat()])
      onLocate?.({ lng, lat, name: tip.name })
    },
    [onLocate]
  )

  if (error) return null // 未配置 Key 时地图区已有错误占位，搜索框一并隐藏

  return (
    <div className="map-search-box" ref={boxRef}>
      <div className="map-search-input-wrap">
        <span className="map-search-icon" aria-hidden="true">
          ⌕
        </span>
        <input
          className="map-search-input"
          type="text"
          placeholder="搜索地址定位…"
          value={keyword}
          disabled={!ready}
          aria-label="搜索地址定位"
          onChange={(e) => setKeyword(e.target.value)}
          onFocus={() => tips.length > 0 && setOpen(true)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault()
              const kw = keyword.trim()
              if (kw) {
                setSearching(true)
                runSearch(kw)
              }
            }
            if (e.key === 'Escape') setOpen(false)
          }}
        />
        {searching && <span className="map-search-spin" aria-hidden="true" />}
        <button
          type="button"
          className="map-search-btn"
          onClick={() => {
            const kw = keyword.trim()
            if (!kw) return
            setSearching(true)
            setOpen(true)
            runSearch(kw)
          }}
          disabled={!ready}
          aria-label="搜索"
        >
          搜索
        </button>
      </div>

      {open && (
        <ul className="map-search-tips" role="listbox">
          {errorText ? (
            <li className="map-search-tip map-search-tip--empty map-search-tip--error">
              {errorText}
            </li>
          ) : tips.length === 0 ? (
            <li className="map-search-tip map-search-tip--empty">未找到匹配的地点</li>
          ) : (
            tips.map((tip, i) => (
              <li key={`${tip.id ?? tip.name}-${i}`} className="map-search-tip">
                <button type="button" onClick={() => chooseTip(tip)}>
                  <span className="map-search-tip-name">{tip.name}</span>
                  {tip.district && (
                    <span className="map-search-tip-district">{tip.district}</span>
                  )}
                </button>
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  )
}

export default MapSearchBox
