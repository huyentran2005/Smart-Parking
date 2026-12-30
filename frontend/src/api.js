export async function apiRequest(token, path, { method = 'GET', body, signal, image = false } = {}) {
  const headers = {}
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const response = await fetch(`/api/v1${path}`, {
    method, headers, signal, body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new Error(typeof error.detail === 'string' ? error.detail : `Yêu cầu lỗi (${response.status})`)
  }
  return image ? response.blob() : response.json()
}

export function formatTime(value) {
  return value ? new Date(value).toLocaleString('vi-VN') : '—'
}

export const paymentStatuses = {
  pending: 'Chờ thanh toán', paid: 'Đã thanh toán', expired: 'Hết hạn', failed: 'Thất bại',
}

export const sessionStatuses = {
  awaiting_entry_capture: 'Chờ ảnh vào', awaiting_entry_review: 'Duyệt biển số vào',
  entry_allowed: 'Được vào', in_parking: 'Trong bãi', awaiting_exit_capture: 'Chờ ảnh ra',
  awaiting_exit_review: 'Duyệt biển số ra', awaiting_payment: 'Chờ thanh toán',
  exit_allowed: 'Được ra', closed: 'Đã ra', cancelled: 'Đã hủy',
}
