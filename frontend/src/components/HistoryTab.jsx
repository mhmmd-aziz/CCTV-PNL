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

function formatBytes(bytes) {
  if (!bytes) return '0 B'
  const mb = bytes / (1024 * 1024)
  if (mb >= 1) return `${mb.toFixed(1)} MB`
  return `${Math.round(bytes / 1024)} KB`
}

export default function HistoryTab({
  history,
  recordings = { total: 0, items: [] },
  cameras = [],
  stats,
  onRefresh,
  onRefreshRecordings,
  onDeleteEvent,
  onClearAll,
  onDeleteRecording,
  onClearRecordings,
  onPreviewEvent,
  onPreviewRecording,
}) {
  const [subtab, setSubtab] = useState('snapshots') // snapshots | recordings
  const [search, setSearch] = useState('')
  const [labelFilter, setLabelFilter] = useState('all')
  const [cameraFilter, setCameraFilter] = useState('all')

  const applyFilter = (nextSearch = search, nextLabel = labelFilter, nextCam = cameraFilter) => {
    onRefresh({ search: nextSearch, label: nextLabel, camera_id: nextCam })
    onRefreshRecordings?.({ camera_id: nextCam })
  }

  return (
    <div>
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="toolbar" style={{ marginBottom: 12 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <h2 className="card-title" style={{ fontSize: '1.05rem' }}>
              Riwayat Deteksi, Screenshot & Video Rekaman
            </h2>
            <span className="badge badge-yellow">Snapshot: {stats?.total_events ?? history.total ?? 0}</span>
            <span className="badge badge-rose">Rekaman MP4: {stats?.total_recordings ?? recordings.total ?? 0}</span>
            <span className="badge badge-muted">Hari ini: {stats?.today_events ?? 0}</span>
          </div>

          <div className="subtab-bar" style={{ marginBottom: 0 }}>
            <button
              type="button"
              className={`subtab-btn ${subtab === 'snapshots' ? 'active' : ''}`}
              onClick={() => setSubtab('snapshots')}
            >
              Snapshot & Screenshot ({history.total ?? 0})
            </button>
            <button
              type="button"
              className={`subtab-btn ${subtab === 'recordings' ? 'active' : ''}`}
              onClick={() => setSubtab('recordings')}
            >
              Video Rekaman ({recordings.total ?? 0})
            </button>
          </div>
        </div>

        <div className="toolbar-filters">
          {subtab === 'snapshots' && (
            <>
              <div style={{ position: 'relative', flex: 1, minWidth: 180 }}>
                <input
                  className="input"
                  placeholder="Cari objek, kamera, Wi-Fi, atau tanggal..."
                  value={search}
                  onChange={(e) => {
                    const val = e.target.value
                    setSearch(val)
                    applyFilter(val, labelFilter, cameraFilter)
                  }}
                />
              </div>

              <select
                className="select"
                style={{ width: 170 }}
                value={labelFilter}
                onChange={(e) => {
                  const val = e.target.value
                  setLabelFilter(val)
                  applyFilter(search, val, cameraFilter)
                }}
              >
                <option value="all">Semua Objek</option>
                <option value="person">Orang (person)</option>
                <option value="car">Mobil (car)</option>
                <option value="motorcycle">Motor (motorcycle)</option>
                <option value="cat">Kucing (cat)</option>
                <option value="dog">Anjing (dog)</option>
              </select>
            </>
          )}

          <select
            className="select"
            style={{ width: 200 }}
            value={cameraFilter}
            onChange={(e) => {
              const val = e.target.value
              setCameraFilter(val)
              applyFilter(search, labelFilter, val)
            }}
          >
            <option value="all">Semua Kamera</option>
            {cameras.map((cam) => (
              <option key={cam.id} value={cam.id}>
                {cam.name}
              </option>
            ))}
          </select>

          <button className="btn" onClick={() => applyFilter()}>
            Refresh
          </button>

          {subtab === 'snapshots' && (history.items || []).length > 0 && (
            <button
              className="btn btn-danger"
              onClick={() => {
                if (window.confirm('Hapus semua riwayat deteksi dan snapshot?')) {
                  onClearAll()
                }
              }}
            >
              Bersihkan Snapshot
            </button>
          )}

          {subtab === 'recordings' && (recordings.items || []).length > 0 && (
            <button
              className="btn btn-danger"
              onClick={() => {
                if (window.confirm('Hapus semua klip video rekaman?')) {
                  onClearRecordings?.()
                }
              }}
            >
              Bersihkan Rekaman
            </button>
          )}
        </div>
      </div>

      {/* Snapshot Grid */}
      {subtab === 'snapshots' && (
        (history.items || []).length === 0 ? (
          <div className="card" style={{ textAlign: 'center', padding: 40 }}>
            <p style={{ margin: '0 0 6px', fontWeight: 700 }}>Belum ada riwayat snapshot</p>
            <p className="muted" style={{ margin: 0 }}>
              Klik tombol Screenshot di Remote Kamera atau aktifkan Auto-snapshot YOLO.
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
                      {ev.manual ? 'Screenshot' : 'Auto YOLO'}
                    </span>
                  </div>
                  <div className="muted" style={{ fontSize: '0.76rem' }}>
                    {ev.camera_name || ev.camera_id || 'Kamera'} · {formatFullTime(ev.created_at)}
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
        )
      )}

      {/* Recordings MP4 Grid */}
      {subtab === 'recordings' && (
        (recordings.items || []).length === 0 ? (
          <div className="card" style={{ textAlign: 'center', padding: 40 }}>
            <p style={{ margin: '0 0 6px', fontWeight: 700 }}>Belum ada video rekaman tersimpan</p>
            <p className="muted" style={{ margin: 0 }}>
              Buka Live Monitor lalu klik tombol Video Record pada Remote Kontrol Kamera untuk merekam klip MP4.
            </p>
          </div>
        ) : (
          <div className="history-grid">
            {recordings.items.map((rec) => (
              <div key={rec.id} className="history-card">
                <video
                  className="history-thumb"
                  src={rec.video_url}
                  controls
                  preload="metadata"
                  style={{ cursor: 'default' }}
                />
                <div className="history-body">
                  <div className="toggle-row">
                    <strong style={{ fontSize: '0.88rem' }}>{rec.camera_name}</strong>
                    <span className="badge badge-rose">{rec.duration_sec}s · MP4</span>
                  </div>
                  <div className="muted" style={{ fontSize: '0.76rem' }}>
                    {formatFullTime(rec.created_at)} · {rec.resolution} · {formatBytes(rec.file_size)}
                  </div>
                  <div className="toggle-row" style={{ marginTop: 4 }}>
                    <div style={{ display: 'flex', gap: 6 }}>
                      <button
                        type="button"
                        className="btn btn-yellow-soft"
                        style={{ padding: '4px 10px', fontSize: '0.75rem' }}
                        onClick={() => onPreviewRecording?.(rec)}
                      >
                        Perbesar
                      </button>
                      <a
                        className="btn"
                        style={{ padding: '4px 10px', fontSize: '0.75rem', textDecoration: 'none' }}
                        href={rec.video_url}
                        download={rec.filename}
                      >
                        Unduh
                      </a>
                    </div>
                    <button
                      type="button"
                      className="btn btn-danger"
                      style={{ padding: '4px 10px', fontSize: '0.75rem' }}
                      onClick={() => onDeleteRecording?.(rec.id)}
                    >
                      Hapus
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )
      )}
    </div>
  )
}
