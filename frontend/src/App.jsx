import { useCallback, useRef, useState } from 'react'
import { apiRequest } from './api.js'
import { usePolling } from './usePolling.js'
import Cards from './Cards.jsx'
import History from './History.jsx'
import Overview from './Overview.jsx'
import Photos from './Photos.jsx'

const tabs = [['overview', 'Tổng quan'], ['history', 'Lượt gửi xe'], ['rfid', 'Đăng ký thẻ'], ['photos', 'Ảnh vào/ra']]

async function loadParking(token, signal) {
  const [summary, slots] = await Promise.all([
    apiRequest(token, '/parking/summary', { signal }), apiRequest(token, '/parking/slots', { signal }),
  ])
  return { summary, slots }
}

async function loadHealth(signal) {
  const response = await fetch('/healthz', { signal })
  if (!response.ok) throw new Error('Backend chưa sẵn sàng')
  return response.json()
}

export default function App() {
  const [token, setToken] = useState('')
  const [tab, setTab] = useState('overview')
  const [selectedSession, setSelectedSession] = useState(null)
  const [initialParking, setInitialParking] = useState(null)
  const [loginError, setLoginError] = useState('')
  const [signingIn, setSigningIn] = useState(false)
  const tabButtons = useRef({})
  const load = useCallback(signal => loadParking(token, signal), [token])
  const { data: parking, error: parkingError } = usePolling(token && tab === 'overview' ? load : null)
  const { data: health, error: healthError } = usePolling(loadHealth)

  async function signIn(event) {
    event.preventDefault()
    const value = new FormData(event.currentTarget).get('token').trim()
    setSigningIn(true)
    setLoginError('')
    try {
      setInitialParking(await loadParking(value))
      setToken(value)
    } catch (error) {
      setLoginError(error.message)
    } finally {
      setSigningIn(false)
    }
  }

  function navigate(event, index) {
    const positions = { ArrowLeft: (index + tabs.length - 1) % tabs.length,
      ArrowRight: (index + 1) % tabs.length, Home: 0, End: tabs.length - 1 }
    if (!(event.key in positions)) return
    event.preventDefault()
    const [next] = tabs[positions[event.key]]
    setTab(next)
    tabButtons.current[next]?.focus()
  }

  function openDetails(id) {
    setSelectedSession(id)
    setTab('photos')
    tabButtons.current.photos?.focus()
  }

  return <main className="shell">
    <header className="header">
      <div className="brand"><span className="brand-mark" aria-hidden="true">P</span><h1>Smart Parking</h1></div>
      <div className="actions">
        <p id="connection" role="status" className="connection" data-online={Boolean(health?.mqtt_connected)}>
          {healthError || (health ? (health.mqtt_connected ? 'MQTT đã kết nối' : 'MQTT chưa kết nối') : 'Đang kiểm tra kết nối')}
        </p>
        {token && <button type="button" className="secondary" onClick={() => window.location.reload()}>Đăng xuất</button>}
      </div>
    </header>
    {!token ? <section className="panel login-panel">
      <form onSubmit={signIn}><h2>Đăng nhập quản lý</h2><label htmlFor="token">Mã truy cập quản lý</label>
        <div className="actions"><input id="token" name="token" type="password" autoComplete="current-password" required />
          <button disabled={signingIn}>Đăng nhập</button></div>
      </form>
      {loginError && <p id="message" role="alert">{loginError}</p>}
    </section> : <>
      <nav className="tabs" aria-label="Quản lý bãi xe" role="tablist">
        {tabs.map(([id, label], index) => <button type="button" key={id} role="tab" id={`tab-${id}`} aria-controls={id}
          ref={button => { tabButtons.current[id] = button }} aria-selected={tab === id} tabIndex={tab === id ? 0 : -1}
          onClick={() => setTab(id)} onKeyDown={event => navigate(event, index)}>{label}</button>)}
      </nav>
      <section id="overview" role="tabpanel" aria-labelledby="tab-overview" tabIndex={0} hidden={tab !== 'overview'}>
        {parkingError && <p id="message" role="alert">{parkingError}</p>}
        <Overview parking={parking || initialParking} />
      </section>
      <section id="history" className="panel" role="tabpanel" aria-labelledby="tab-history" tabIndex={0} hidden={tab !== 'history'}>
        <History active={tab === 'history'} token={token} onDetail={openDetails} />
      </section>
      <section id="rfid" className="panel" role="tabpanel" aria-labelledby="tab-rfid" tabIndex={0} hidden={tab !== 'rfid'}>
        <Cards active={tab === 'rfid'} token={token} />
      </section>
      <section id="photos" role="tabpanel" aria-labelledby="tab-photos" tabIndex={0} hidden={tab !== 'photos'}>
        {tab === 'photos' && <Photos token={token} selected={selectedSession} onSelect={setSelectedSession} />}
      </section>
    </>}
  </main>
}
