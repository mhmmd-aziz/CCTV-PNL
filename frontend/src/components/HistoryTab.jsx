import { useState } from 'react'

function formatFullTime(iso) {
  if (!iso) return ''
  return new Date(iso).toLocaleString('id-ID', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

export default function HistoryTab({
  history,
  stats,
  onRefresh,
  onDeleteEvent,
  onClearAll,
  onPreviewEvent,
}) {
  const [search, setSearch] = useState('')
  const [labelFilter, setLabelFilter] = useState('all')

  const applyFilter = (nextSearch = search, nextLabel = labelFilter) => {
    onRefresh({ search: nextSearch, label: nextLabel })
  }

  return (
    <div>
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="toolbar">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <h2 className="card-title" style={{ fontSize: '1.05rem' }}>
              Riwayat Deteksi & Snapshot
            </h2>
            <span className="badge badge-yellow">Total: {stats?.total_events ?? history.total ?? 0}</span>
            <span className="badge badge-muted">Hari ini: {stats?.today_events ?? 0}</span>
          </div>

          <div className="toolbar-filters" style={{ maxWidth: 620 }}>
            <div style={{ position: 'relative', flex: 1, minWidth: 180 }}>
              <input
                className="input"
                placeholder="Cari objek, Wi-Fi, atau tanggal..."
                value={search}
                onChange={(e) => {
                  const val = e.target.value
                  setSearch(val)
                  applyFilter(val, labelFilter)
                }}
              />
            </div>

            <select
              className="select"
              style={{ width: 175 }}
              value={labelFilter}
              onChange={(e) => {
                const val = e.target.value
                setLabelFilter(val)
                applyFilter(search, val)
              }}
            >
              <option value="all">Semua Objek</option>
              <option value="person">Orang (person)</option>
              <option value="car">Mobil (car)</option>
              <option value="motorcycle">Motor (motorcycle)</option>
              <option value="cat">Kucing (cat)</option>
              <option value="dog">Anjing (dog)</option>
            </select>

            <button className="btn" onClick={() => applyFilter()}>
              Refresh
            </button>

            {(history.items || []).length > 0 && (
              <button
                className="btn btn-danger"
                onClick={() => {
                  if (window.confirm('Hapus semua riwayat deteksi dan snapshot?')) {
                    onClearAll()
                  }
                }}
              >
                Bersihkan
              </button>
            )}
          </div>
        </div>
      </div>

      {(history.items || []).length === 0 ? (
        <div className="card" style={{ textAlign: 'center', padding: 40 }}>
          <p style={{ margin: '0 0 6px', fontWeight: 700 }}>Belum ada riwayat deteksi</p>
          <p className="muted" style={{ margin: 0 }}>
            Aktifkan mode YOLO dan Auto-snapshot, atau klik tombol Snapshot di Live Monitor.
          </p>
        </div>
      ) : (
        <div className="history-grid">
          {history.items.map((ev) => (
            <div key={ev.id} className="history-card">
              <img
                className="history-thumb"
                src={ev.snapshot_url}
                alt={ev.summary}
                onClick={() => onPreviewEvent(ev)}
              />
              <div className="history-body">
                <div className="toggle-row">
                  <strong style={{ fontSize: '0.88rem' }}>{ev.summary}</strong>
                  <span className={`badge ${ev.manual ? 'badge-muted' : 'badge-yellow'}`}>
                    {ev.manual ? 'Manual' : 'Auto YOLO'}
                  </span>
                </div>
                <div className="muted" style={{ fontSize: '0.76rem' }}>
                  {formatFullTime(ev.created_at)}
                </div>
                <div className="toggle-row" style={{ marginTop: 4 }}>
                  <span className="badge badge-muted">Wi-Fi: {ev.wifi_ssid}</span>
                  <button
                    className="btn btn-danger"
                    style={{ padding: '4px 10px', fontSize: '0.75rem' }}
                    onClick={() => onDeleteEvent(ev.id)}
                  >
                    Hapus
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
