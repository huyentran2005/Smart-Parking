import { useEffect, useState } from 'react'
import { apiRequest } from './api.js'

export default function Settings({ token }) {
  const [values, setValues] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const [revision, setRevision] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    apiRequest(token, '/parking/settings', { signal: controller.signal }).then(setValues).catch(failure => {
      if (!controller.signal.aborted) setError(failure.message)
    })
    return () => controller.abort()
  }, [token, revision])

  function edit(event) {
    const { name, value } = event.target
    setValues(current => ({ ...current, [name]: value }))
    setSaved(false)
    setError('')
  }

  async function save(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setSaved(false)
    try {
      const body = { fee_vnd: Number(values.fee_vnd), ir_sensor_count: Number(values.ir_sensor_count) }
      setValues(await apiRequest(token, '/parking/settings', { method: 'PUT', body }))
      setSaved(true)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return <>
    <h2>Cài đặt bãi xe</h2>
    {values ? <form className="actions" onSubmit={save}>
      <label>Phí gửi xe (đồng)
        <input name="fee_vnd" type="number" min="1" max="2147483647" step="1" required
          value={values.fee_vnd} onChange={edit} disabled={busy} />
      </label>
      <label>Số ô dùng cảm biến IR
        <input name="ir_sensor_count" type="number" min="1" max="4" step="1" required
          value={values.ir_sensor_count} onChange={edit} disabled={busy} />
      </label>
      <button disabled={busy}>{busy ? 'Đang lưu…' : 'Lưu cài đặt'}</button>
    </form> : error ? <button type="button" onClick={() => { setError(''); setRevision(value => value + 1) }}>
      Tải lại
    </button> : <p role="status">Đang tải cài đặt…</p>}
    {values && <p>Phí áp dụng khi tạo đơn thanh toán mới. Các ô được tính lần lượt từ A1.</p>}
    {saved && <p role="status">Đã lưu cài đặt.</p>}
    {error && <p role="alert">{error}</p>}
  </>
}
