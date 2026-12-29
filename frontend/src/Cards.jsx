import { useCallback, useState } from 'react'
import { apiRequest } from './api.js'
import { usePolling } from './usePolling.js'

export default function Cards({ active, token }) {
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const load = useCallback(signal => apiRequest(token, '/rfid-cards', { signal }), [token])
  const { data: cards, error } = usePolling(active ? load : null, revision)

  async function changeCard(path, method, body, onSuccess) {
    setMessage('')
    setBusy(true)
    try {
      await apiRequest(token, path, { method, body })
      onSuccess?.()
      setRevision(value => value + 1)
    } catch (failure) {
      setMessage(failure.message)
    } finally {
      setBusy(false)
    }
  }

  function register(event) {
    event.preventDefault()
    const form = event.currentTarget
    const uid = new FormData(form).get('uid').trim()
    void changeCard('/rfid-cards', 'POST', { uid }, () => form.reset())
  }

  return <>
    <h2>Đăng ký thẻ RFID</h2>
    <form id="new-card" className="actions" onSubmit={register}>
      <label>UID thẻ<input id="card-uid" name="uid" placeholder="VD: 04A1B2C3" required /></label>
      <button disabled={busy}>Tạo thẻ</button>
    </form>
    {(message || error) && <p role="alert">{message || error}</p>}
    <h3>Thẻ đã đăng ký</h3>
    <ul id="cards">
      {cards?.map(card => {
        const enabled = card.status === 'active'
        return <li key={card.id}>
          <strong>{card.uid}</strong><span>{enabled ? 'Đang hoạt động' : 'Đã khóa'}</span>
          <button type="button" disabled={busy} onClick={() => changeCard(`/rfid-cards/${card.id}`, 'PATCH', { status: enabled ? 'blocked' : 'active' })}>
            {enabled ? 'Khóa' : 'Mở khóa'}
          </button>
        </li>
      })}
      {!cards?.length && <li>{cards ? 'Chưa có thẻ RFID.' : 'Đang tải thẻ…'}</li>}
    </ul>
  </>
}
