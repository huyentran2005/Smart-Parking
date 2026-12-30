import { useCallback, useEffect, useRef, useState } from 'react'
import { apiRequest, formatTime } from './api.js'
import { useResource } from './useResource.js'

export default function Accounts({ token }) {
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [confirmAccount, setConfirmAccount] = useState(null)
  const cancelRef = useRef(null)
  const load = useCallback(async signal => {
    const [pending, staff] = await Promise.all([
      apiRequest(token, '/auth/accounts', { signal }),
      apiRequest(token, '/auth/accounts/staff', { signal }),
    ])
    return { pending, staff }
  }, [token])
  const { data, error: loadError } = useResource(load, revision)

  useEffect(() => {
    if (!confirmAccount) return
    cancelRef.current?.focus()
    function closeOnEscape(event) {
      if (event.key === 'Escape' && !busy) setConfirmAccount(null)
    }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [confirmAccount, busy])

  async function approve(id) {
    setBusy(true)
    setError('')
    try {
      await apiRequest(token, `/auth/accounts/${id}/approve`, { method: 'POST' })
      setRevision(value => value + 1)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  async function changeStatus(account, status) {
    if (status === 'disabled') {
      setConfirmAccount(account)
      return
    }
    await saveStatus(account, status)
  }

  async function saveStatus(account, status) {
    setBusy(true)
    setError('')
    try {
      await apiRequest(token, `/auth/accounts/${account.id}/status`, { method: 'PATCH', body: { status } })
      setRevision(value => value + 1)
      setConfirmAccount(null)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return <>
    <div className="section-title"><h2>Nhân sự đang hoạt động</h2>
      <button type="button" className="secondary" onClick={() => setRevision(value => value + 1)}>Làm mới</button>
    </div>
    {(error || loadError) && <p role="alert">{error || loadError}</p>}
    <div className="table-wrap"><table>
      <thead><tr><th>Email</th><th>Vai trò</th><th>Ngày tạo</th><th>Ngày duyệt</th><th>Trạng thái</th><th></th></tr></thead>
      <tbody>{data?.staff.map(account => <tr key={account.id}>
        <td>{account.email}</td><td>{account.role === 'admin' ? 'Quản trị viên' : 'Nhân sự vận hành'}</td>
        <td>{formatTime(account.created_at)}</td><td>{formatTime(account.approved_at)}</td>
        <td>{account.disabled_at ? 'Đã vô hiệu hóa' : 'Đang hoạt động'}</td>
        <td>{account.role === 'operator' && <button type="button" className={account.disabled_at ? '' : 'secondary'} disabled={busy}
          onClick={() => changeStatus(account, account.disabled_at ? 'active' : 'disabled')}>
          {account.disabled_at ? 'Kích hoạt lại' : 'Vô hiệu hóa'}
        </button>}</td>
      </tr>)}
      {!data?.staff.length && <tr><td colSpan={6} className="muted">{data ? 'Chưa có nhân sự.' : 'Đang tải danh sách…'}</td></tr>}</tbody>
    </table></div>

    <div className="section-title account-pending-title"><h2>Tài khoản chờ duyệt</h2></div>
    <div className="account-pending-list">
      {data?.pending.map(account => <div className="account-pending-row" key={account.id}>
        <div><strong>{account.email}</strong><span>Đăng ký {formatTime(account.created_at)}</span></div>
        <button type="button" disabled={busy} onClick={() => approve(account.id)}>Duyệt tài khoản</button>
      </div>)}
      {data?.pending.length === 0 && <p className="muted">Không có tài khoản chờ duyệt.</p>}
    </div>
    {confirmAccount && <div className="modal-backdrop" onMouseDown={event => {
      if (event.target === event.currentTarget && !busy) setConfirmAccount(null)
    }}>
      <section className="confirm-modal" role="alertdialog" aria-modal="true" aria-labelledby="disable-title"
        aria-describedby="disable-description">
        <button type="button" className="modal-close" aria-label="Đóng" disabled={busy}
          onClick={() => setConfirmAccount(null)}>×</button>
        <span className="modal-symbol" aria-hidden="true">!</span>
        <p className="eyebrow">QUẢN LÝ QUYỀN TRUY CẬP</p>
        <h2 id="disable-title">Vô hiệu hóa tài khoản?</h2>
        <p id="disable-description">Tài khoản <strong>{confirmAccount.email}</strong> sẽ mất quyền truy cập. Admin có thể kích hoạt lại sau.</p>
        <div className="modal-actions">
          <button ref={cancelRef} type="button" className="secondary" disabled={busy} onClick={() => setConfirmAccount(null)}>Hủy</button>
          <button type="button" className="danger" disabled={busy}
            onClick={() => saveStatus(confirmAccount, 'disabled')}>
            {busy ? 'Đang cập nhật…' : 'Vô hiệu hóa'}
          </button>
        </div>
      </section>
    </div>}
  </>
}
