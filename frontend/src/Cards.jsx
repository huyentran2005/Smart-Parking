import { useCallback, useState } from 'react'
import { apiRequest, formatTime } from './api.js'
import { useResource } from './useResource.js'

export default function Cards({ active, token, liveRevision }) {
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [success, setSuccess] = useState('')
  const load = useCallback(async signal => {
    const [cards, scans] = await Promise.all([
      apiRequest(token, '/rfid-cards', { signal }),
      apiRequest(token, '/rfid-cards/enrollment-queue', { signal }),
    ])
    return { cards, scans }
  }, [token])
  const { data, error } = useResource(active ? load : null, revision + liveRevision)
  const cards = data?.cards

  async function changeCard(path, method, body, onSuccess) {
    setMessage('')
    setSuccess('')
    setBusy(true)
    try {
      await apiRequest(token, path, { method, body })
      onSuccess?.()
    } catch (failure) {
      setMessage(failure.message)
    } finally {
      setRevision(value => value + 1)
      setBusy(false)
    }
  }

  function register(event) {
    event.preventDefault()
    const form = event.currentTarget
    const uid = new FormData(form).get('uid').trim()
    void changeCard('/rfid-cards', 'POST', { uid }, () => {
      form.reset()
      setSuccess('Đã tạo thẻ RFID.')
    })
  }

  return <>
    <h2>Đăng ký thẻ RFID</h2>
    <p>Quẹt thẻ mới trên đầu đọc. Khi UID hiện bên dưới, bấm <strong>Đăng ký thẻ</strong> để cấp thẻ.</p>
    <h3>Thẻ mới chưa đăng ký</h3>
    <ul aria-label="Thẻ mới chưa đăng ký" aria-live="polite">
      {data?.scans.map(scan => <li key={scan.uid} className="actions">
        <strong>{scan.uid}</strong><span>Quẹt lúc {formatTime(scan.scanned_at)}</span>
        <button type="button" disabled={busy} onClick={() => changeCard('/rfid-cards', 'POST',
          { uid: scan.uid, from_scan: true }, () => setSuccess(`Đã đăng ký thẻ ${scan.uid}.`))}>Đăng ký thẻ</button>
      </li>)}
      {data?.scans.length === 0 && <li>Đang chờ quẹt thẻ mới.</li>}
    </ul>
    <details>
      <summary>Nhập UID thủ công</summary>
      <form id="new-card" className="actions" onSubmit={register}>
        <label>UID thẻ<input id="card-uid" name="uid" placeholder="VD: 04A1B2C3" required /></label>
        <button disabled={busy}>Tạo thẻ</button>
      </form>
    </details>
    {(message || error) && <p role="alert">{message || error}</p>}
    {success && <p role="status">{success}</p>}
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
