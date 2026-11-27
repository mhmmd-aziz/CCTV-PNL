import { useRef } from 'react'

const CLASS_PRESETS = [
  { id: 'all', label: 'Semua Objek', classes: null },
  { id: 'person', label: 'Orang Saja', classes: [0] },
  { id: 'person_vehicle', label: 'Orang & Kendaraan', classes: [0, 1, 2, 3, 5, 7] },
]

function getPresetId(classes) {
  if (!classes || classes.length === 0) return 'all'
  if (classes.length === 1 && classes[0] === 0) return 'person'
  return 'person_vehicle'
}

function formatTime(iso) {
  if (!iso) return ''
  return new Date(iso).toLocaleString('id-ID', {
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

export default function LiveTab({
  status,
  recentHistory,
  onUpdateDetection,
  onStreamAction,
  onCaptureSnapshot,
  onOpenWifiTab,
  onOpenHistoryTab,
  onPreviewEvent,
}) {
  const stageRef = useRef(null)
  const stream = status?.stream || {}
  const wifi = status?.wifi || {}
  const cam = wifi?.active_camera || {}

  const yoloOn = Boolean(stream.yolo_enabled)
  const isLive = stream.status === 'live'
  const isPaused = stream.status === 'paused' || stream.paused
  const presetId = getPresetId(stream.classes)

  const handleFullscreen = () => {
    if (!stageRef.current) return
    if (document.fullscreenElement) {
      document.exitFullscreen()
    } else {
      stageRef.current.requestFullscreen?.()
    }
  }

  return (
    <div className="live-grid">
      <div className="card">
        <div className="video-stage" ref={stageRef}>
          <img src="/api/video_feed" alt="Live Stream Xiaomi AW300" />

          <div className="video-hud-top">
            <div className="hud-group">
              <span className="hud-chip">
                <span className={`dot ${isLive ? 'live' : isPaused ? 'warn' : 'err'}`} />
                {isLive ? 'LIVE' : isPaused ? 'PAUSED' : (stream.status || 'CONNECTING').toUpperCase()}
              </span>
              <span className="hud-chip">{stream.fps ?? 0} FPS</span>
              {stream.resolution && <span className="hud-chip">{stream.resolution}</span>}
              <span className="hud-chip">
                {yoloOn ? `YOLOv8n (${stream.gpu_name || stream.device})` : 'YOLO OFF'}
              </span>
            </div>

            <div className="hud-group">
              <button className="hud-btn" onClick={onCaptureSnapshot} title="Ambil Snapshot">
                Snapshot
              </button>
              <button
                className="hud-btn"
                onClick={() => onStreamAction(isPaused ? 'resume' : 'pause')}
                title={isPaused ? 'Lanjutkan Stream' : 'Jeda Stream'}
              >
                {isPaused ? 'Lanjut' : 'Jeda'}
              </button>
              <button
                className="hud-btn"
                onClick={() => onStreamAction('reconnect')}
                title="Sambung Ulang Stream"
              >
                Reconnect
              </button>
              <button className="hud-btn" onClick={handleFullscreen} title="Layar Penuh">
                Layar Penuh
              </button>
            </div>
          </div>
        </div>

        <div className="control-strip">
          <div className="control-box">
            <div className="control-label">
              <span>Mode Deteksi YOLOv8n</span>
              <span className={`badge ${yoloOn ? 'badge-yellow' : 'badge-muted'}`}>
                {yoloOn ? 'AKTIF' : 'NONAKTIF'}
              </span>
            </div>
            <div className="toggle-row">
              <span className="muted">
                {yoloOn ? 'Menampilkan bounding box & deteksi' : 'Stream polos tanpa deteksi'}
              </span>
              <button
                type="button"
                aria-label="Toggle YOLO"
                className={`switch ${yoloOn ? 'on' : ''}`}
                onClick={() => onUpdateDetection({ yolo_enabled: !yoloOn })}
              />
            </div>
          </div>

          <div className="control-box">
            <div className="control-label">
              <span>Filter Target Deteksi</span>
            </div>
            <div className="chip-row">
              {CLASS_PRESETS.map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  className={`filter-chip ${presetId === preset.id ? 'active' : ''}`}
                  onClick={() => onUpdateDetection({ classes: preset.classes })}
                >
                  {preset.label}
                </button>
              ))}
            </div>
          </div>

          <div className="control-box">
            <div className="control-label">
              <span>Confidence Threshold</span>
              <span className="mono">{Number(stream.conf ?? 0.4).toFixed(2)}</span>
            </div>
            <input
              type="range"
              min="0.2"
              max="0.85"
              step="0.05"
              value={stream.conf ?? 0.4}
              onChange={(e) => onUpdateDetection({ conf: parseFloat(e.target.value) })}
            />
            <div className="toggle-row">
              <span className="muted">Auto-simpan riwayat ({stream.cooldown ?? 8}s)</span>
              <button
                type="button"
                aria-label="Toggle Auto Snapshot"
                className={`switch ${stream.auto_snapshot ? 'on' : ''}`}
                onClick={() => onUpdateDetection({ auto_snapshot: !stream.auto_snapshot })}
              />
            </div>
          </div>
        </div>
      </div>

      <div className="sidebar-stack">
        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Deteksi Saat Ini</h3>
            <span className="badge badge-yellow">{stream.det_count ?? 0} objek</span>
          </div>
          {!yoloOn ? (
            <p className="muted" style={{ margin: 0 }}>
              Mode YOLO sedang dimatikan. Nyalakan toggle di bawah video untuk mulai deteksi.
            </p>
          ) : (stream.detections || []).length === 0 ? (
            <p className="muted" style={{ margin: 0 }}>
              Belum ada objek terdeteksi di frame saat ini.
            </p>
          ) : (
            <div className="det-list">
              {stream.detections.map((d, idx) => (
                <span key={`${d.class_id}-${idx}`} className="badge badge-yellow">
                  {d.label} ({Math.round(d.conf * 100)}%)
                </span>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Wi-Fi & Kamera Aktif</h3>
            <button className="btn" style={{ padding: '5px 11px' }} onClick={onOpenWifiTab}>
              Ubah
            </button>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, fontSize: '0.84rem' }}>
            <div className="toggle-row">
              <span className="muted">Wi-Fi Laptop</span>
              <strong>{wifi.ssid || 'Tidak terhubung'}</strong>
            </div>
            <div className="toggle-row">
              <span className="muted">Konfigurasi</span>
              {wifi.match_mode === 'exact' ? (
                <span className="badge badge-green">Profil Wi-Fi Cocok</span>
              ) : (
                <span className="badge badge-yellow">
                  Pakai Bawaan ({wifi.default_wifi_ssid || 'Nanaue'})
                </span>
              )}
            </div>
            <div className="toggle-row">
              <span className="muted">IP Kamera</span>
              <span className="mono">
                {cam.source_mode === 'custom' ? cam.custom_source : cam.ip || '-'}
              </span>
            </div>
            <div className="toggle-row">
              <span className="muted">Sinyal / IP Laptop</span>
              <span className="mono">
                {wifi.signal != null ? `${wifi.signal}%` : '-'} | {wifi.local_ip || '-'}
              </span>
            </div>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Riwayat Terbaru</h3>
            <button className="btn" style={{ padding: '5px 11px' }} onClick={onOpenHistoryTab}>
              Lihat Semua
            </button>
          </div>
          {recentHistory.length === 0 ? (
            <p className="muted" style={{ margin: 0 }}>
              Belum ada riwayat deteksi atau snapshot.
            </p>
          ) : (
            <div className="mini-history-list">
              {recentHistory.slice(0, 4).map((ev) => (
                <div
                  key={ev.id}
                  className="mini-history-item"
                  onClick={() => onPreviewEvent(ev)}
                >
                  <img className="mini-thumb" src={ev.snapshot_url} alt={ev.summary} />
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div
                      style={{
                        fontWeight: 600,
                        fontSize: '0.82rem',
                        whiteSpace: 'nowrap',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                      }}
                    >
                      {ev.summary}
                    </div>
                    <div className="muted" style={{ fontSize: '0.73rem' }}>
                      {formatTime(ev.created_at)} | {ev.wifi_ssid}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
