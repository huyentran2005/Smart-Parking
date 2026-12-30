import { useCallback, useEffect, useRef, useState } from 'react'
import { apiRequest } from './api.js'
import { useResource } from './useResource.js'
import { useLiveParking } from './useLiveParking.js'
import Cards from './Cards.jsx'
import History from './History.jsx'
import Overview from './Overview.jsx'
import Photos from './Photos.jsx'
import Settings from './Settings.jsx'
import AccountAccess from './AccountAccess.jsx'
import Accounts from './Accounts.jsx'

const operationalTabs = [['overview', 'Tổng quan'], ['history', 'Lượt gửi xe'], ['rfid', 'Đăng ký thẻ'],
  ['photos', 'Ảnh vào/ra']]
const adminTabs = [...operationalTabs, ['settings', 'Cài đặt'], ['accounts', 'Tài khoản']]

function loadParking(token, signal) {
  return apiRequest(token, '/parking/state', { signal })
}

async function loadHealth(signal) {
  const response = await fetch('/healthz', { signal })
  if (!response.ok) throw new Error('Backend chưa sẵn sàng')
  return response.json()
}

export default function App() {
  const [session, setSession] = useState(null)
  const [notice, setNotice] = useState('')

  useEffect(() => {
    if (!session) return
    const timeout = setTimeout(() => {
      setSession(null)
      setNotice('Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.')
    }, session.expires_in * 1000)
    return () => clearTimeout(timeout)
  }, [session])

  if (session) return <Dashboard session={session} onLogout={() => { setNotice(''); setSession(null) }} />
  return <main className="shell">
    <header className="header"><Brand /></header>
    <AccountAccess onLogin={setSession} notice={notice} />
  </main>
}

function Brand() {
  return <div className="brand"><span className="brand-mark" aria-hidden="true"><svg viewBox="0 0 32 32" fill="none"><path d="M7 24V8h10a6 6 0 0 1 0 12h-4" stroke="currentColor" strokeWidth="3" strokeLinecap="round"/><path d="M20 22h5m-2.5-2.5v5" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"/></svg></span><div><h1>Smart Parking</h1><small>CONTROL CENTER</small></div></div>
}

function Dashboard({ session, onLogout }) {
  const token = session.access_token
  const navigation = session.role === 'admin' ? adminTabs : operationalTabs
  const [tab, setTab] = useState('overview')
  const [selectedSession, setSelectedSession] = useState(null)
  const tabButtons = useRef({})
  const live = useLiveParking(token)
  const load = useCallback(async signal => ({ state: await loadParking(token, signal), sync: live.sync }), [token, live.sync])
  const { data: baseline, error: parkingError } = useResource(token ? load : null)
  const parking = live.parking && live.parkingSync >= (baseline?.sync ?? 0)
    ? live.parking
    : baseline?.state
  const { data: health, error: healthError } = useResource(loadHealth, 0, 5000)

  function navigate(event, index) {
    const positions = { ArrowLeft: (index + navigation.length - 1) % navigation.length,
      ArrowRight: (index + 1) % navigation.length, Home: 0, End: navigation.length - 1 }
    if (!(event.key in positions)) return
    event.preventDefault()
    const [next] = navigation[positions[event.key]]
    setTab(next)
    tabButtons.current[next]?.focus()
  }

  function openDetails(id) {
    setSelectedSession(id)
    setTab('photos')
    tabButtons.current.photos?.focus()
  }

  return <main className="shell dashboard-shell">
    <header className="header">
      <Brand />
      <div className="actions">
        <p id="connection" role="status" className="connection" data-online={Boolean(health?.mqtt_connected)}>
          {healthError || (health ? (health.mqtt_connected ? 'MQTT đã kết nối' : 'MQTT chưa kết nối') : 'Đang kiểm tra kết nối')}
        </p>
        <span className="user-chip"><span className="avatar">{session.email?.[0]?.toUpperCase()}</span><span className="user-email">{session.email}</span></span>
        <button type="button" className="secondary" onClick={onLogout}>Đăng xuất</button>
      </div>
    </header>
      <nav className="tabs" aria-label="Quản lý bãi xe" role="tablist">
        {navigation.map(([id, label], index) => <button type="button" key={id} role="tab" id={`tab-${id}`} aria-controls={id}
          ref={button => { tabButtons.current[id] = button }} aria-selected={tab === id} tabIndex={tab === id ? 0 : -1}
          onClick={() => setTab(id)} onKeyDown={event => navigate(event, index)}>{label}</button>)}
      </nav>
      <div className="page-intro"><div><p className="eyebrow">KHÔNG GIAN QUẢN LÝ</p><h2>{navigation.find(([id]) => id === tab)?.[1]}</h2><p className="muted">Xin chào, {session.email}. Đây là tình hình bãi xe của bạn.</p></div><div className="today-chip"><span>◷</span> Hôm nay</div></div>
      {!live.connected && <p className="connection-banner" role="status"><span className="live-dot" /> Đang kết nối để nhận cập nhật trực tiếp.</p>}
      <section id="overview" role="tabpanel" aria-labelledby="tab-overview" tabIndex={0} hidden={tab !== 'overview'}>
        {parkingError && <p id="message" role="alert">{parkingError}</p>}
        <Overview parking={parking} />
      </section>
      <section id="history" className="panel" role="tabpanel" aria-labelledby="tab-history" tabIndex={0} hidden={tab !== 'history'}>
        <History active={tab === 'history'} token={token} onDetail={openDetails}
          liveRevision={live.sync + live.sessions} />
      </section>
      <section id="rfid" className="panel" role="tabpanel" aria-labelledby="tab-rfid" tabIndex={0} hidden={tab !== 'rfid'}>
        <Cards active={tab === 'rfid'} token={token} liveRevision={live.sync + live.cards} />
      </section>
      <section id="photos" role="tabpanel" aria-labelledby="tab-photos" tabIndex={0} hidden={tab !== 'photos'}>
        {tab === 'photos' && <Photos token={token} selected={selectedSession} onSelect={setSelectedSession}
          live={live} slots={parking?.slots ?? []} />}
      </section>
      <section id="settings" className="panel" role="tabpanel" aria-labelledby="tab-settings" tabIndex={0} hidden={tab !== 'settings'}>
        {tab === 'settings' && <Settings token={token} />}
      </section>
      {session.role === 'admin' && <section id="accounts" className="panel" role="tabpanel"
        aria-labelledby="tab-accounts" tabIndex={0} hidden={tab !== 'accounts'}>
        {tab === 'accounts' && <Accounts token={token} />}
      </section>}
  </main>
}
