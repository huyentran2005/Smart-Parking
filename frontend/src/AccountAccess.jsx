import { useEffect, useState } from 'react'
import { apiRequest } from './api.js'

export default function AccountAccess({ onLogin, notice }) {
  const [verification] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get('verify'))
  const [mode, setMode] = useState(verification ? 'verify' : 'login')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState(notice)

  useEffect(() => {
    if (verification) window.history.replaceState(null, '', window.location.pathname + window.location.search)
  }, [verification])

  function changeMode(next) {
    setMode(next)
    setError('')
    setMessage('')
  }

  async function submit(event) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const email = fields.get('email')?.trim()
    const password = fields.get('password')
    if (mode === 'verify' && password !== fields.get('confirm')) {
      setError('Mật khẩu nhập lại chưa khớp.')
      return
    }
    const body = mode === 'verify' ? { token: verification, password }
      : mode === 'register' ? { email } : { email, password }
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const result = await apiRequest(null, `/auth/${mode}`, { method: 'POST', body })
      if (mode === 'login') {
        onLogin(result)
      } else {
        if (mode === 'verify') setMode('login')
        setMessage(result.message)
      }
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  const verifying = mode === 'verify'
  const registering = mode === 'register'
  return <section className="login-layout">
    <div className="login-story">
      <div className="eyebrow"><span className="live-dot" /> HỆ THỐNG QUẢN LÝ BÃI XE</div>
      <h2>{verifying ? <>Hoàn tất<br />xác minh.</> : registering ? <>Bắt đầu<br />quản lý.</> : <>Mọi thứ<br />trong tầm tay.</>}</h2>
      <p>Theo dõi chỗ đỗ, lượt xe và hoạt động bãi xe theo thời gian thực — tất cả trên một màn hình.</p>
      <div className="story-stats"><div><strong>24/7</strong><span>Giám sát liên tục</span></div><i /><div><strong>Live</strong><span>Cập nhật tức thì</span></div></div>
      <div className="story-orbit orbit-one" /><div className="story-orbit orbit-two" />
    </div>
    <div className="panel login-panel">
      <div className="login-heading"><span className="login-icon" aria-hidden="true">↗</span><div><p className="eyebrow">CỔNG QUẢN TRỊ</p><h2>{verifying ? 'Xác minh email' : registering ? 'Tạo tài khoản' : 'Chào mừng trở lại'}</h2></div></div>
      <p className="login-subtitle">{verifying ? 'Đặt mật khẩu để hoàn tất đăng ký.' : registering ? 'Nhập email để nhận liên kết xác minh.' : 'Đăng nhập để tiếp tục đến bảng điều khiển.'}</p>
      <form key={mode} onSubmit={submit}>
      <div className="actions">
        {!verifying && <label>Email<input name="email" type="email" autoComplete="username" maxLength={254} required /></label>}
        {!registering && <label>Mật khẩu<input name="password" type="password"
          autoComplete={verifying ? 'new-password' : 'current-password'} minLength={verifying ? 12 : undefined}
          maxLength={128} required /></label>}
        {verifying && <label>Nhập lại mật khẩu<input name="confirm" type="password" autoComplete="new-password"
          minLength={12} maxLength={128} required /></label>}
        <button disabled={busy}>{verifying ? 'Xác minh và lưu' : registering ? 'Gửi email xác minh' : 'Đăng nhập'}</button>
      </div>
      <button type="button" className="secondary login-switch" disabled={busy} onClick={() => changeMode(mode === 'login' ? 'register' : 'login')}>
        {mode === 'login' ? 'Đăng ký bằng email' : 'Về đăng nhập'}
      </button>
    </form>
    {error && <p role="alert">{error}</p>}
    {message && <p role="status">{message}</p>}
    </div>
  </section>
}
