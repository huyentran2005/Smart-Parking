import { useCallback, useEffect, useState } from 'react'
import { apiRequest, formatTime, paymentStatuses, sessionStatuses } from './api.js'
import { useResource } from './useResource.js'
import GateControl from './GateControl.jsx'

const captureStatuses = { pending: 'Đang chờ ảnh', accepted: 'Đã xác nhận', needs_review: 'Cần duyệt', failed: 'Chụp lỗi' }
const formatVnd = new Intl.NumberFormat('vi-VN', { style: 'currency', currency: 'VND' })
const formatOcr = new Intl.NumberFormat('vi-VN', { style: 'percent', maximumFractionDigits: 1 })

function plateKey(value) {
  return (value ?? '').toUpperCase().replace(/[^A-Z0-9]/g, '')
}

function Metadata({ items }) {
  return <dl className="capture-metadata">
    {items.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value || '—'}</dd></div>)}
  </dl>
}

function PaymentQr({ token, sessionId, orderCode, busy, onConfirm }) {
  const [expired, setExpired] = useState(false)
  const [reviewing, setReviewing] = useState(false)
  const load = useCallback(signal => apiRequest(token,
    `/parking/sessions/${sessionId}/payment-qr/${encodeURIComponent(orderCode)}`, { signal }), [token, sessionId, orderCode])
  const { data: qr, error } = useResource(load)

  useEffect(() => {
    if (!qr) return
    const timeout = setTimeout(() => setExpired(true), Math.max(0, qr.expires_in_ms))
    return () => clearTimeout(timeout)
  }, [qr])

  return <div className="payment-qr">
    <h3>Quét VietQR để thanh toán</h3>
    {error ? <p role="alert">{error}</p> : expired || (qr && qr.expires_in_ms <= 0)
      ? <p role="status">Mã QR đã hết hạn.</p>
      : qr ? <>
        <div className="actions">
          <img src={qr.image} alt={`Mã VietQR thanh toán đơn ${qr.order_code}`} width="240" height="240" />
          <Metadata items={[
            ['Số tiền', formatVnd.format(qr.amount_vnd)],
            ['Số tài khoản nhận', qr.account_no],
            ['Mã ngân hàng', qr.bank_bin],
            ['Nội dung chuyển khoản', qr.order_code],
          ]} />
        </div>
        {reviewing ? <>
          <p>Đối chiếu giao dịch báo có trong app ngân hàng với số tiền và nội dung chuyển khoản trên.</p>
          <div className="actions">
            <button type="button" disabled={busy} onClick={onConfirm}>Xác nhận đã nhận tiền</button>
            <button type="button" className="secondary" disabled={busy}
              onClick={() => setReviewing(false)}>Chưa nhận tiền</button>
          </div>
        </> : <button type="button" disabled={busy} onClick={() => setReviewing(true)}>Kiểm tra thanh toán</button>}
      </> : <p role="status">Đang tải mã QR…</p>}
  </div>
}

function CaptureImage({ token, capture, direction }) {
  const [imageUrl, setImageUrl] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    let url
    apiRequest(token, `/captures/${capture.id}/image`, { image: true, signal: controller.signal })
      .then(blob => {
        if (controller.signal.aborted) return
        url = URL.createObjectURL(blob)
        setImageUrl(url)
      })
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message) })
    return () => { controller.abort(); if (url) URL.revokeObjectURL(url) }
  }, [token, capture.id])

  if (error) return <p role="alert">{error}</p>
  if (!imageUrl) return <div className="photo-empty">Đang tải ảnh…</div>
  return <img src={imageUrl} alt={`Ảnh biển số lúc xe ${direction}`} />
}

function CaptureCard({ token, capture, direction, entryPlate, mutate, busy }) {
  const prediction = plateKey(capture.ocr_plate)
  const reference = plateKey(entryPlate)
  const matches = prediction && reference ? prediction === reference : null
  const score = capture.ocr_confidence

  function review(event) {
    event.preventDefault()
    const licensePlate = new FormData(event.currentTarget).get('license_plate').trim()
    void mutate(`/captures/${capture.id}/review`, 'POST', { license_plate: licensePlate })
  }

  return <article className="capture-item">
    {capture.object_key && <div className="capture-image">
      <CaptureImage token={token} capture={capture} direction={direction} />
    </div>}
    <div className="capture-body">
      <div className="capture-topline">
        <time dateTime={capture.captured_at || undefined}>{formatTime(capture.captured_at)}</time>
        <span className="capture-status" data-status={capture.status}>{captureStatuses[capture.status] || capture.status}</span>
      </div>
      <dl className="capture-reading">
        <div>
          <dt>Biển OCR dự đoán</dt>
          <dd className="capture-plate">{capture.ocr_plate || (capture.object_key ? 'Không đọc được' : '—')}</dd>
        </div>
        <div className="capture-confidence">
          <dt>Điểm tin cậy OCR</dt>
          <dd>{score == null ? '—' : formatOcr.format(score)}</dd>
          {score != null && <meter aria-label="Điểm tin cậy OCR" min={0} max={1} value={score} />}
        </div>
      </dl>
      <Metadata items={[
        ['Biển đã xác nhận', capture.confirmed_plate],
        ...(matches == null ? [] : [['So với biển vào', <span className="capture-match" data-match={matches}>
          {matches ? 'Khớp biển vào' : 'Khác biển vào'}
        </span>]]),
      ]} />
      {capture.status === 'needs_review' && <form className="actions capture-review" onSubmit={review}>
        <input name="license_plate" aria-label="Biển số xác nhận" defaultValue={capture.ocr_plate || ''} required />
        <button disabled={busy}>Xác nhận biển</button>
      </form>}
    </div>
  </article>
}

function CaptureColumn({ side, token, session, captures, mutate, busy }) {
  const entry = side === 'entry'
  const direction = entry ? 'vào' : 'ra'
  const sideCaptures = captures.filter(capture => capture.direction === side)
  const passageTime = entry ? session?.entered_at : session?.exited_at
  return <section className="panel capture-column" aria-labelledby={`${side}-title`}>
    <header className="capture-heading">
      <span className="capture-direction" data-side={side} aria-hidden="true">{entry ? '↳' : '↗'}</span>
      <h2 id={`${side}-title`}>Xe {direction}</h2>
      {passageTime && <time dateTime={passageTime}>{formatTime(passageTime)}</time>}
    </header>
    <div className="capture-list" id={`${side}-captures`}>
      {sideCaptures.map(capture => <CaptureCard key={capture.id} token={token} capture={capture}
        direction={direction} entryPlate={entry ? null : session?.license_plate} mutate={mutate} busy={busy} />)}
      {!sideCaptures.length && <div className="photo-empty">Chưa có ảnh xe {direction}</div>}
    </div>
  </section>
}

export default function Photos({ token, selected, onSelect, live, slots }) {
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const loadList = useCallback(signal => apiRequest(token, '/parking/sessions?limit=25', { signal }), [token])
  const listRevision = revision + live.sync + live.sessions
  const { data: rows, error: listError } = useResource(loadList, listRevision)
  const id = selected ?? rows?.[0]?.id
  const loadDetail = useCallback(async signal => {
    const [session, captures] = await Promise.all([
      apiRequest(token, `/parking/sessions/${id}`, { signal }),
      apiRequest(token, `/parking/sessions/${id}/captures`, { signal }),
    ])
    return { session, captures }
  }, [token, id])
  const { data: detail, error: detailError } = useResource(
    id ? loadDetail : null, listRevision + live.captures,
  )
  const current = detail?.session.id === id ? detail : null
  const session = current?.session
  const captures = current?.captures || []

  async function mutate(path, method, body) {
    setMessage('')
    setBusy(true)
    try {
      await apiRequest(token, path, { method, body })
      setRevision(value => value + 1)
    } catch (error) {
      setMessage(error.message)
    } finally {
      setBusy(false)
    }
  }

  function edit(event) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const plate = fields.get('plate').trim()
    const slot = fields.get('slot')
    void mutate(`/parking/sessions/${id}`, 'PATCH', { ...(plate ? { license_plate: plate } : {}), slot_id: slot ? Number(slot) : null })
  }

  return <>
    <GateControl token={token} />
    <div className="panel photo-toolbar">
      <div className="section-title"><h2>Ảnh vào/ra</h2><button type="button" className="secondary" onClick={() => setRevision(value => value + 1)}>Làm mới</button></div>
      <label htmlFor="photo-session">Lượt gửi xe</label>
      <select id="photo-session" value={id ?? ''} disabled={!id} onChange={event => { setMessage(''); onSelect(Number(event.target.value)) }}>
        {!id && <option value="">Chưa có lượt gửi xe</option>}
        {id && !rows?.some(row => row.id === id) && <option value={id}>Lượt gửi #{id}</option>}
        {rows?.map(row => <option key={row.id} value={row.id}>
          #{row.id} · {row.license_plate || row.card_uid} · {sessionStatuses[row.status] || row.status}
        </option>)}
      </select>
      {(message || listError || detailError) && <p id="detail-error" role="alert">{message || listError || detailError}</p>}
    </div>
    {id && !session && !detailError && <p role="status">Đang tải lượt gửi xe…</p>}
    {session && <section className="panel">
      <div className="section-title">
        <h2>Lượt gửi #{id}</h2>
        {/^awaiting_(entry|exit)_(capture|review)$/.test(session.status) && <button type="button" className="secondary" disabled={busy}
          onClick={() => mutate(`/parking/sessions/${id}/captures/retry`, 'POST')}>Chụp lại</button>}
      </div>
      <p id="detail-status" className="muted">{[sessionStatuses[session.status], session.card_uid, session.order_code,
        paymentStatuses[session.payment_status]].filter(Boolean).join(' · ')}</p>
      <Metadata items={[[ 'Biển số lúc vào', session.license_plate ], ['Ô đỗ', session.slot_code]]} />
      {session.payment_confirmed_by && <Metadata items={[
        ['Người xác nhận thanh toán', session.payment_confirmed_by],
        ['Giờ xác nhận', formatTime(session.payment_paid_at)],
      ]} />}
      {session.status === 'awaiting_payment' && session.payment_status === 'pending' && session.order_code &&
        <PaymentQr key={session.order_code} token={token} sessionId={id} orderCode={session.order_code} busy={busy}
          onConfirm={() => mutate(`/parking/sessions/${id}/payments/${encodeURIComponent(session.order_code)}/confirm`,
            'POST', { received: true })} />}
      {['in_parking', 'entry_allowed'].includes(session.status) && <form id="edit" className="actions" onSubmit={edit}
        key={`${id}:${session.license_plate}:${session.slot_id}`}>
        <label>Biển số<input name="plate" defaultValue={session.license_plate || ''} maxLength={16} /></label>
        <label>Ô đỗ<select name="slot" defaultValue={session.slot_id || ''}><option value="">Chưa gán</option>
          {slots.map(slot => <option key={slot.id} value={slot.id}>{slot.code}</option>)}</select></label>
        <button disabled={busy}>Lưu thay đổi</button>
      </form>}
    </section>}
    {(!id || session) && <div className="capture-grid">
      {['entry', 'exit'].map(side => <CaptureColumn key={side} side={side} token={token} session={session} captures={captures} mutate={mutate} busy={busy} />)}
    </div>}
  </>
}
