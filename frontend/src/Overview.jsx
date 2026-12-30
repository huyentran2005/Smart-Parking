import { useState } from 'react'

function slotState(occupied) {
  return occupied === null ? 'unknown' : occupied ? 'occupied' : 'free'
}

const stateLabels = { free: 'Trống', occupied: 'Có xe', unknown: 'Chưa có tín hiệu' }
const carSides = ['base', 'left', 'right', 'front', 'rear', 'roof']

export default function Overview({ parking }) {
  const [topView, setTopView] = useState(false)
  const { summary = {}, slots = [] } = parking || {}
  const metrics = [['Tổng số', summary.total], ['Còn trống', summary.available],
    ['Đang có xe', summary.occupied], ['Chưa nhận tín hiệu', summary.unknown]]

  return <>
    <div className="grid" id="summary">
      {metrics.map(([label, value]) => <div key={label} className="metric"><strong>{value ?? '—'}</strong><span>{label}</span></div>)}
    </div>
    <section className="parking-model" aria-labelledby="model-title">
      <div className="section-title">
        <h2 id="model-title">Mô hình bãi đỗ xe</h2>
        <button id="model-view" type="button" aria-pressed={topView} onClick={() => setTopView(!topView)}>
          {topView ? 'Góc nhìn 3D' : 'Góc nhìn từ trên'}
        </button>
      </div>
      <div id="parking-scene" className={`parking-scene${topView ? ' top-view' : ''}`} aria-hidden="true">
        <div className="parking-deck">
          <div className="parking-curb" />
          <div id="model-slots" className="model-slots" style={{ gridTemplateColumns: `repeat(${Math.max(1, slots.length)}, minmax(0, 1fr))` }}>
            {slots.map(slot => <div key={slot.id} className="model-bay" data-state={slotState(slot.occupied)}>
              <span className="bay-number">{slot.code}</span>
              {slot.occupied && <div className="model-car">{carSides.map(side => <i key={side} className={`car-${side}`} />)}</div>}
            </div>)}
          </div>
          <div className="parking-lane"><span>Lối xe</span><span className="lane-arrow">→</span></div>
        </div>
      </div>
      <div className="model-legend">{Object.entries(stateLabels).map(([status, label]) => <span key={status} data-state={status}>{label}</span>)}</div>
    </section>
    <div id="slots" className="grid slots" aria-label="Trạng thái từng ô đỗ">
      {slots.map(slot => <div key={slot.id} className="slot" data-state={slotState(slot.occupied)}>
        {slot.code}<small>{stateLabels[slotState(slot.occupied)]}</small>
      </div>)}
    </div>
  </>
}
