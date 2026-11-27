import { useCallback, useEffect, useState } from 'react'
import LiveTab from './components/LiveTab.jsx'
import HistoryTab from './components/HistoryTab.jsx'
import WifiTab from './components/WifiTab.jsx'

async function apiFetch(url, options = {}) {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `HTTP ${res.status}`)
  }
  return res.json()
}

export default function App() {
  const [tab, setTab] = useState('live')
  const [status, setStatus] = useState(null)
  const [history, setHistory] = useState({ total: 0, items: [] })
  const [wifiData, setWifiData] = useState(null)
  const [go2rtcLogs, setGo2rtcLogs] = useState([])
  const [previewEvent, setPreviewEvent] = useState(null)
  const [toast, setToast] = useState(null)

  const notify = useCallback((msg) => {
    setToast(msg)
    window.clearTimeout(window.__cctvToastTimer)
    window.__cctvToastTimer = window.setTimeout(() => setToast(null), 3200)
  }, [])

  const fetchStatus = useCallback(async () => {
    try {
      const data = await apiFetch('/api/status')
      setStatus(data)
    } catch {
      // Ignore transient poll failures while backend restarts
    }
  }, [])

  const fetchHistory = useCallback(async (params = {}) => {
    try {
      const qs = new URLSearchParams({ limit: '60' })
      if (params.label && params.label !== 'all') qs.set('label', params.label)
      if (params.search) qs.set('search', params.search)
      const data = await apiFetch(`/api/history?${qs.toString()}`)
      setHistory(data)
    } catch {
      // Ignore transient fetch error
    }
  }, [])

  const fetchWifi = useCallback(async (scan = false) => {
    try {
      const data = await apiFetch(`/api/wifi?scan=${scan ? 'true' : 'false'}`)
      setWifiData(data)
    } catch {
      // Ignore transient fetch error
    }
  }, [])

  const fetchLogs = useCallback(async () => {
    try {
      const data = await apiFetch('/api/go2rtc/logs')
      setGo2rtcLogs(data.logs || [])
    } catch {
      // Ignore
    }
  }, [])

  useEffect(() => {
    fetchStatus()
    fetchHistory()
    fetchWifi(false)
    const statusTimer = setInterval(fetchStatus, 1500)
    const historyTimer = setInterval(() => fetchHistory(), 6000)
    return () => {
      clearInterval(statusTimer)
      clearInterval(historyTimer)
    }
  }, [fetchStatus, fetchHistory, fetchWifi])

  useEffect(() => {
    if (tab === 'wifi') {
      fetchWifi(false)
      fetchLogs()
    } else if (tab === 'history') {
      fetchHistory()
    }
  }, [tab, fetchWifi, fetchLogs, fetchHistory])

  const handleUpdateDetection = async (updates) => {
    try {
      await apiFetch('/api/detection/settings', {
        method: 'POST',
        body: JSON.stringify(updates),
      })
      fetchStatus()
    } catch (err) {
      notify(`Gagal mengubah setting YOLO: ${err.message}`)
    }
  }

  const handleStreamAction = async (action) => {
    try {
      await apiFetch('/api/stream/action', {
        method: 'POST',
        body: JSON.stringify({ action }),
      })
      notify(
        action === 'pause'
          ? 'Stream dijeda'
          : action === 'resume'
            ? 'Stream dilanjutkan'
            : action === 'restart_go2rtc'
              ? 'go2rtc direstart'
              : 'Menyambung ulang stream...',
      )
      fetchStatus()
    } catch (err) {
      notify(`Gagal: ${err.message}`)
    }
  }

  const handleCaptureSnapshot = async () => {
    try {
      const res = await apiFetch('/api/snapshots/capture', { method: 'POST' })
      notify(`Snapshot tersimpan: ${res.event.summary}`)
      fetchHistory()
      fetchStatus()
    } catch (err) {
      notify(err.message)
    }
  }

  const handleDeleteEvent = async (id) => {
    try {
      await apiFetch(`/api/history/${id}`, { method: 'DELETE' })
      fetchHistory()
      fetchStatus()
      notify('Riwayat dihapus')
    } catch (err) {
      notify(err.message)
    }
  }

  const handleClearHistory = async () => {
    try {
      await apiFetch('/api/history', { method: 'DELETE' })
      fetchHistory()
      fetchStatus()
      notify('Semua riwayat dibersihkan')
    } catch (err) {
      notify(err.message)
    }
  }

  const handleConnectWifi = async (ssid) => {
    try {
      notify(`Menyambungkan Wi-Fi ke ${ssid}...`)
      const res = await apiFetch('/api/wifi/connect', {
        method: 'POST',
        body: JSON.stringify({ ssid }),
      })
      notify(res.ok ? `Terhubung ke ${ssid}` : `Gagal pindah Wi-Fi: ${res.message}`)
      fetchWifi(false)
      fetchStatus()
    } catch (err) {
      notify(err.message)
    }
  }

  const handleSaveProfile = async (profile) => {
    try {
      await apiFetch('/api/wifi/profile', {
        method: 'POST',
        body: JSON.stringify(profile),
      })
      notify(`Profil Wi-Fi "${profile.ssid}" disimpan dan diterapkan`)
      fetchWifi(false)
      fetchStatus()
    } catch (err) {
      notify(`Gagal menyimpan profil: ${err.message}`)
    }
  }

  const handleDeleteProfile = async (ssid) => {
    try {
      await apiFetch(`/api/wifi/profile/${encodeURIComponent(ssid)}`, { method: 'DELETE' })
      notify(`Profil "${ssid}" dihapus`)
      fetchWifi(false)
    } catch (err) {
      notify(err.message)
    }
  }

  const handleToggleAutoSwitch = async (enabled) => {
    try {
      await apiFetch('/api/wifi/auto-switch', {
        method: 'POST',
        body: JSON.stringify({ enabled }),
      })
      fetchWifi(false)
      fetchStatus()
    } catch (err) {
      notify(err.message)
    }
  }

  const handleDiscoverCamera = async (payload) => {
    try {
      const res = await apiFetch('/api/wifi/discover-camera', {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      notify(res.found ? `IP Kamera ditemukan: ${res.ip}` : 'IP Kamera belum ditemukan')
      return res
    } catch (err) {
      notify(err.message)
      return { found: false, method: 'error' }
    }
  }

  const handlePingCamera = async (ip) => {
    try {
      return await apiFetch('/api/wifi/ping', {
        method: 'POST',
        body: JSON.stringify({ ip }),
      })
    } catch (err) {
      return { reachable: false, output: err.message }
    }
  }

  const stream = status?.stream || {}
  const wifi = status?.wifi || {}
  const yoloOn = Boolean(stream.yolo_enabled)

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-group">
          <img
            src="/logo.png"
            alt="Logo CCTV AI TIK Citra Digital"
            className="brand-logo"
          />
          <div>
            <h1 className="brand-title">CCTV AI TIK Citra Digital</h1>
            <div className="brand-sub">
              <span className={`dot ${stream.status === 'live' ? 'live' : 'warn'}`} />
              <span>{stream.status === 'live' ? 'Stream Aktif' : stream.status || 'Menghubungkan...'}</span>
              <span>/</span>
              <span>{stream.gpu_name || 'YOLOv8n'}</span>
            </div>
          </div>
        </div>

        <nav className="nav-tabs" aria-label="Navigasi Dashboard">
          <button
            className={`nav-tab ${tab === 'live' ? 'active' : ''}`}
            onClick={() => setTab('live')}
          >
            Live Monitor
          </button>
          <button
            className={`nav-tab ${tab === 'history' ? 'active' : ''}`}
            onClick={() => setTab('history')}
          >
            Riwayat ({status?.history?.total_events ?? history.total ?? 0})
          </button>
          <button
            className={`nav-tab ${tab === 'wifi' ? 'active' : ''}`}
            onClick={() => setTab('wifi')}
          >
            Wi-Fi & Pengaturan
          </button>
        </nav>

        <div className="topbar-right">
          <button
            type="button"
            className="wifi-pill"
            onClick={() => setTab('wifi')}
            title="Klik untuk lihat atau ubah Wi-Fi dan setting kamera"
          >
            <span className={`dot ${wifi.connected ? 'live' : 'err'}`} />
            <span>Wi-Fi:</span>
            <span className="wifi-ssid">{wifi.ssid || 'Offline'}</span>
          </button>

          <button
            type="button"
            className={`pill-btn ${yoloOn ? 'yolo-on' : 'yolo-off'}`}
            onClick={() => handleUpdateDetection({ yolo_enabled: !yoloOn })}
          >
            {yoloOn ? 'YOLO: ON' : 'YOLO: OFF'}
          </button>
        </div>
      </header>

      {tab === 'live' && (
        <LiveTab
          status={status}
          recentHistory={history.items || []}
          onUpdateDetection={handleUpdateDetection}
          onStreamAction={handleStreamAction}
          onCaptureSnapshot={handleCaptureSnapshot}
          onOpenWifiTab={() => setTab('wifi')}
          onOpenHistoryTab={() => setTab('history')}
          onPreviewEvent={setPreviewEvent}
        />
      )}

      {tab === 'history' && (
        <HistoryTab
          history={history}
          stats={status?.history}
          onRefresh={fetchHistory}
          onDeleteEvent={handleDeleteEvent}
          onClearAll={handleClearHistory}
          onPreviewEvent={setPreviewEvent}
        />
      )}

      {tab === 'wifi' && (
        <WifiTab
          wifiData={wifiData}
          go2rtcInfo={status?.go2rtc}
          go2rtcLogs={go2rtcLogs}
          onRefreshWifi={fetchWifi}
          onConnectWifi={handleConnectWifi}
          onSaveProfile={handleSaveProfile}
          onDeleteProfile={handleDeleteProfile}
          onToggleAutoSwitch={handleToggleAutoSwitch}
          onDiscoverCamera={handleDiscoverCamera}
          onPingCamera={handlePingCamera}
          onRestartGo2rtc={() => handleStreamAction('restart_go2rtc')}
          onFetchLogs={fetchLogs}
        />
      )}

      {previewEvent && (
        <div className="modal-backdrop" onClick={() => setPreviewEvent(null)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <img src={previewEvent.snapshot_url} alt={previewEvent.summary} />
            <div style={{ padding: '14px 16px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
              <div>
                <div style={{ fontWeight: 700 }}>{previewEvent.summary}</div>
                <div className="muted">
                  {new Date(previewEvent.created_at).toLocaleString('id-ID')} | Wi-Fi: {previewEvent.wifi_ssid}
                </div>
              </div>
              <button className="btn" onClick={() => setPreviewEvent(null)}>
                Tutup
              </button>
            </div>
          </div>
        </div>
      )}

      {toast && <div className="toast">{toast}</div>}
    </div>
  )
}
