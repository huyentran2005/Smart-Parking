import { useCallback, useState } from 'react'
import { apiRequest, formatTime, paymentStatuses, sessionStatuses } from './api.js'
import { useResource } from './useResource.js'

const pageSize = 25

export default function History({ active, token, onDetail, liveRevision }) {
  const [offset, setOffset] = useState(0)
  const [filter, setFilter] = useState({ plate: '', uid: '' })
  const [revision, setRevision] = useState(0)
  const load = useCallback(signal => {
    const query = new URLSearchParams({ limit: pageSize, offset })
    if (filter.plate) query.set('plate', filter.plate)
    if (filter.uid) query.set('uid', filter.uid)
    return apiRequest(token, `/parking/sessions?${query}`, { signal })
  }, [token, offset, filter])
  const { data: rows, error } = useResource(active ? load : null, revision + liveRevision)

  function applyFilter(event) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    setOffset(0)
    setFilter({ plate: fields.get('plate').trim(), uid: fields.get('uid').trim() })
  }

  return <>
    <div className="section-title"><h2>Lượt gửi xe</h2><button type="button" className="secondary" onClick={() => setRevision(value => value + 1)}>Làm mới</button></div>
    <form className="actions" onSubmit={applyFilter}>
      <input name="plate" aria-label="Biển số" placeholder="Biển số" />
      <input name="uid" aria-label="UID" placeholder="UID thẻ" /><button>Lọc</button>
    </form>
    {error && <p role="alert">{error}</p>}
    <div className="table-wrap"><table>
      <thead><tr><th>Biển số</th><th>UID</th><th>Ô</th><th>Giờ vào</th><th>Giờ ra</th><th>Trạng thái</th><th>Thanh toán</th><th></th></tr></thead>
      <tbody id="sessions">
        {rows?.map(row => <tr key={row.id}>
          <td>{row.license_plate || '—'}</td><td>{row.card_uid || '—'}</td><td>{row.slot_code || '—'}</td>
          <td>{formatTime(row.entered_at)}</td><td>{formatTime(row.exited_at)}</td><td>{sessionStatuses[row.status] || row.status}</td>
          <td>{paymentStatuses[row.payment_status] || '—'}</td>
          <td><button type="button" onClick={() => onDetail(row.id)}>
            {row.status === 'awaiting_payment' && row.payment_status === 'pending' ? 'Xem QR' : 'Chi tiết'}
          </button></td>
        </tr>)}
        {!rows?.length && <tr><td colSpan={8} className="muted">{rows ? 'Không có lượt gửi xe ở trang này.' : 'Đang tải lượt gửi xe…'}</td></tr>}
      </tbody>
    </table></div>
    <div className="actions">
      <button id="previous" type="button" disabled={!offset} onClick={() => setOffset(current => Math.max(0, current - pageSize))}>Trang trước</button>
      <button id="next" type="button" disabled={!rows || rows.length < pageSize} onClick={() => setOffset(current => current + pageSize)}>Trang sau</button>
    </div>
  </>
}
