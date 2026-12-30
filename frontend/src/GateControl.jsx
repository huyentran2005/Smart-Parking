import { useCallback, useState } from 'react'
import { apiRequest } from './api.js'
import { useResource } from './useResource.js'

const resultLabels = {
  opened: 'ESP32 đã mở barie.',
  closed: 'ESP32 đã đóng barie.',
  already_closed: 'Barie đã đóng sẵn.',
  auto_closed: 'Xe đã qua; cảm biến tự đóng barie.',
  blocked_obstruction: 'Cảm biến thấy vật cản. Barie vẫn mở.',
  sensor_unavailable: 'Cảm biến không đọc được. Barie vẫn mở.',
  rejected_busy: 'Cổng đang bận, ESP32 đã bỏ qua lệnh.',
  no_device_ack: 'Chưa nhận phản hồi từ ESP32.',
}

export default function GateControl({ token }) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const load = useCallback(signal => apiRequest(token, '/gate/control', { signal }), [token])
  const { data, error: loadError } = useResource(load, revision, 1200)
  const pending = data?.pending
  const gateState = data?.gate_state ?? 'unknown'
  const passageCanClose = ['entry_allowed', 'exit_allowed'].includes(data?.passage_status)

  async function send(action) {
    setBusy(true)
    setMessage('')
    setError('')
    try {
      const result = await apiRequest(token, '/gate/control', { method: 'POST', body: { action } })
      setMessage(result.status === 'already_closed' ? 'Barie đã đóng sẵn.' : 'Đã gửi lệnh; đang chờ ESP32 xác nhận.')
      setRevision(value => value + 1)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  const statusText = pending
    ? pending.status === 'published' ? 'ESP32 đã nhận lệnh; đang chờ kết quả.' : 'Đang gửi lệnh tới ESP32…'
    : gateState === 'open' ? 'Barie đang mở.'
      : passageCanClose ? 'Đang có lượt xe qua cổng; có thể gửi lệnh đóng nếu cần.'
      : gateState === 'closed' ? 'Barie đang đóng.' : 'Chưa có trạng thái barie từ ESP32.'
  const recentResult = data?.recent?.result

  return <section className="panel gate-control" aria-labelledby="gate-control-title">
    <div className="gate-control-heading">
      <span className="gate-control-icon" aria-hidden="true">↕</span>
      <div><p className="eyebrow">ĐIỀU KHIỂN CỔNG</p><h2 id="gate-control-title">Barie</h2></div>
    </div>
    <div className="gate-control-actions">
      <button type="button" disabled={busy || Boolean(pending) || gateState === 'open' || data?.passage_active}
        onClick={() => send('open')}>Mở barie</button>
      <button type="button" className="secondary" disabled={busy || Boolean(pending) || (gateState === 'closed' && !passageCanClose)}
        onClick={() => send('close')}>Đóng barie</button>
    </div>
    <p className="gate-control-help">{statusText}</p>
    {recentResult && !pending && <p className="gate-control-result" role="status">{resultLabels[recentResult] || recentResult}</p>}
    {message && <p className="gate-control-message" role="status">{message}</p>}
    {(error || loadError) && <p className="gate-control-error" role="alert">{error || loadError}</p>}
    <p className="gate-control-hint">Lệnh mở để cảm biến tự đóng sau khi xe qua. Lệnh đóng bị chặn khi cảm biến thấy vật cản hoặc mất tín hiệu.</p>
  </section>
}
