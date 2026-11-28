import { useCallback, useEffect, useState } from 'react'
import LiveTab from './components/LiveTab.jsx'
import CameraSetupTab from './components/CameraSetupTab.jsx'
import HistoryTab from './components/HistoryTab.jsx'
import WifiTab from './components/WifiTab.jsx'
import {
  IconCameraPlus,
  IconGrid,
  IconHistory,
  IconSidebarToggle,
  IconWifi,
} from './components/Icons.jsx'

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
  const [tab, setTab] = useState('live') // live | cameras | history | wifi
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const [status, setStatus] = useState(null)
  const [selectedCamId, setSelectedCamId] = useState('aw300')
  const [history, setHistory] = useState({ total: 0, items: [] })
  const [recordings, setRecordings] = useState({ total: 0, items: [] })
  const [wifiData, setWifiData] = useState(null)
  const [xiaomiData, setXiaomiData] = useState({ accounts: [], devices: [], errors: {} })
  const [go2rtcLogs, setGo2rtcLogs] = useState([])
  const [previewEvent, setPreviewEvent] = useState(null)
  const [previewRecording, setPreviewRecording] = useState(null)
  const [toast, setToast] = useState(null)

  const notify = useCallback((msg) => {
    setToast(msg)
    window.clearTimeout(window.__cctvToastTimer)
    window.__cctvToastTimer = window.setTimeout(() => setToast(null), 3400)
  }, [])

  const fetchStatus = useCallback(async () => {
    try {
      const data = await apiFetch('/api/status')
      setStatus(data)
    } catch {
      // Ignore transient poll error while backend restarts
    }
  }, [])

  const fetchHistory = useCallback(async (params = {}) => {
    try {
      const qs = new URLSearchParams({ limit: '60' })
      if (params.label && params.label !== 'all') qs.set('label', params.label)
      if (params.camera_id && params.camera_id !== 'all') qs.set('camera_id', params.camera_id)
      if (params.search) qs.set('search', params.search)
      const data = await apiFetch(`/api/history?${qs.toString()}`)
      setHistory(data)
    } catch {
      // Ignore transient fetch error
    }
  }, [])

  const fetchRecordings = useCallback(async (params = {}) => {
    try {
      const qs = new URLSearchParams({ limit: '50' })
      if (params.camera_id && params.camera_id !== 'all') qs.set('camera_id', params.camera_id)
      const data = await apiFetch(`/api/recordings?${qs.toString()}`)
      setRecordings(data)
    } catch {
      // Ignore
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

  const fetchXiaomiDevices = useCallback(async (region) => {
    try {
      const qs = region ? `?region=${encodeURIComponent(region)}` : ''
      const data = await apiFetch(`/api/xiaomi/devices${qs}`)
      setXiaomiData(data)
      return data
    } catch (err) {
      notify(`Gagal membaca daftar perangkat Mi Home: ${err.message}`)
      return null
    }
  }, [notify])

  useEffect(() => {
    fetchStatus()
    fetchHistory()
    fetchRecordings()
    fetchWifi(false)
    const statusTimer = setInterval(fetchStatus, 1500)
    const historyTimer = setInterval(() => {
      fetchHistory()
      fetchRecordings()
    }, 6000)
    return () => {
      clearInterval(statusTimer)
      clearInterval(historyTimer)
    }
  }, [fetchStatus, fetchHistory, fetchRecordings, fetchWifi])

  useEffect(() => {
    if (tab === 'wifi') {
      fetchWifi(false)
      fetchLogs()
      fetchXiaomiDevices()
    } else if (tab === 'cameras') {
      fetchWifi(false)
      fetchXiaomiDevices()
    } else if (tab === 'history') {
      fetchHistory()
      fetchRecordings()
    }
  }, [tab, fetchWifi, fetchLogs, fetchHistory, fetchRecordings, fetchXiaomiDevices])

  const cameras = status?.cameras || []

  useEffect(() => {
    const enabled = cameras.filter((c) => c.enabled !== false)
    if (enabled.length > 0 && !enabled.some((c) => c.id === selectedCamId)) {
      setSelectedCamId(enabled[0].id)
    }
  }, [cameras, selectedCamId])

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

  const handleCameraAction = async (camId, action) => {
    try {
      const res = await apiFetch(`/api/cameras/${encodeURIComponent(camId)}/action`, {
        method: 'POST',
        body: JSON.stringify({ action }),
      })
      if (action === 'snapshot') {
        notify(`Screenshot tersimpan: ${res.event?.summary || 'OK'}`)
        fetchHistory()
      } else if (action === 'record_start') {
        notify('Perekaman video MP4 dimulai...')
      } else if (action === 'record_stop') {
        notify(
          res.recording
            ? `Video tersimpan (${res.recording.duration_sec}s) di Riwayat & Rekaman`
            : 'Perekaman dihentikan',
        )
        fetchRecordings()
      } else if (action === 'pause') {
        notify('Kamera dijeda')
      } else if (action === 'resume') {
        notify('Kamera dinyalakan kembali')
      } else if (action === 'reconnect') {
        notify('Menyambung ulang kamera...')
      } else if (action === 'restart_go2rtc') {
        notify('go2rtc direstart')
      } else if (action === 'siren_on' || action === 'siren_miot_on') {
        notify('Sirine berbunyi langsung di speaker CCTV (hening di laptop)!')
      } else if (action === 'siren_off' || action === 'siren_miot_off') {
        notify('Sirine CCTV dimatikan')
      } else if (action === 'light_on') {
        notify('Lampu sorot CCTV dinyalakan')
      } else if (action === 'light_off') {
        notify('Lampu sorot CCTV dimatikan')
      } else if (action.startsWith('quality_')) {
        const qLabel =
          res.subtype === '0' || res.subtype === '2'
            ? 'HD 2K (2304×1296)'
            : res.subtype === 'auto' || res.subtype === '3'
              ? 'Auto (2K)'
              : 'SD (360p Lancar)'
        notify(`Kualitas stream diubah ke ${qLabel}`)
      } else if (action === 'rotate_cw' || action === 'rotate_ccw' || action === 'flip_180') {
        notify(`Orientasi kamera diatur ke ${res.rotation ?? 0}°`)
      } else if (action === 'flip_h') {
        notify(`Mirror horizontal ${res.flip_h ? 'aktif' : 'nonaktif'}`)
      } else if (action === 'rollover_hw') {
        notify(`Orientasi sensor AW300 dibalik ke ${res.rollover ?? 0}°`)
      }
      fetchStatus()
    } catch (err) {
      notify(`Gagal: ${err.message}`)
    }
  }

  const handleAddCamera = async (payload) => {
    try {
      const res = await apiFetch('/api/cameras', {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      notify(`Kamera "${res.camera?.name}" ditambahkan ke Grid`)
      if (res.camera?.id) setSelectedCamId(res.camera.id)
      fetchStatus()
    } catch (err) {
      notify(`Gagal menambah kamera: ${err.message}`)
    }
  }

  const handleBulkAddXiaomi = async (devices) => {
    try {
      const res = await apiFetch('/api/cameras/bulk-xiaomi', {
        method: 'POST',
        body: JSON.stringify({ devices }),
      })
      notify(`${res.added?.length || 0} kamera Mi Home ditambahkan ke Grid`)
      fetchStatus()
    } catch (err) {
      notify(`Gagal menambah kamera Mi Home: ${err.message}`)
    }
  }

  const handleUpdateCamera = async (camId, updates) => {
    try {
      await apiFetch(`/api/cameras/${encodeURIComponent(camId)}`, {
        method: 'PUT',
        body: JSON.stringify(updates),
      })
      fetchStatus()
    } catch (err) {
      notify(`Gagal memperbarui kamera: ${err.message}`)
    }
  }

  const handleDeleteCamera = async (camId) => {
    try {
      await apiFetch(`/api/cameras/${encodeURIComponent(camId)}`, { method: 'DELETE' })
      notify('Kamera dihapus dari dashboard')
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
      notify('Snapshot dihapus')
    } catch (err) {
      notify(err.message)
    }
  }

  const handleClearHistory = async () => {
    try {
      await apiFetch('/api/history', { method: 'DELETE' })
      fetchHistory()
      fetchStatus()
      notify('Semua snapshot dibersihkan')
    } catch (err) {
      notify(err.message)
    }
  }

  const handleDeleteRecording = async (id) => {
    try {
      await apiFetch(`/api/recordings/${id}`, { method: 'DELETE' })
      fetchRecordings()
      fetchStatus()
      notify('Rekaman dihapus')
    } catch (err) {
      notify(err.message)
    }
  }

  const handleClearRecordings = async () => {
    try {
      await apiFetch('/api/recordings', { method: 'DELETE' })
      fetchRecordings()
      fetchStatus()
      notify('Semua rekaman dibersihkan')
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

  const handleAutoSyncXiaomi = async (region) => {
    try {
      notify('Mencari & menyinkronkan perangkat Mi Home...')
      const qs = region ? `?region=${encodeURIComponent(region)}` : ''
      const res = await apiFetch(`/api/xiaomi/auto-sync${qs}`, { method: 'POST' })
      notify(res.message || (res.ok ? 'Perangkat Mi Home tersinkronisasi' : 'Perangkat belum ditemukan'))
      fetchWifi(false)
      fetchStatus()
      fetchXiaomiDevices(region)
      return res
    } catch (err) {
      notify(`Gagal sync Mi Home: ${err.message}`)
      return { ok: false, message: err.message }
    }
  }

  const handleSelectXiaomiDevice = async (device) => {
    try {
      notify(`Mengganti kamera ke ${device.name || device.ip}...`)
      await apiFetch('/api/xiaomi/select-device', {
        method: 'POST',
        body: JSON.stringify({
          account_id: device.account_id,
          region: device.region || 'sg',
          ip: device.ip,
          did: device.did,
          model: device.model || 'mxiang.camera.mod13',
          mac: device.mac || null,
          name: device.name || null,
        }),
      })
      notify(`Kamera aktif diganti ke ${device.name || 'AW300'} (${device.ip})`)
      fetchWifi(false)
      fetchStatus()
      fetchXiaomiDevices()
    } catch (err) {
      notify(`Gagal mengganti perangkat: ${err.message}`)
    }
  }

  const handleToggleAutoXiaomiSync = async (enabled) => {
    try {
      await apiFetch('/api/xiaomi/auto-sync-toggle', {
        method: 'POST',
        body: JSON.stringify({ enabled }),
      })
      fetchWifi(false)
      fetchStatus()
    } catch (err) {
      notify(err.message)
    }
  }

  const handleXiaomiLogin = async (payload) => {
    try {
      const res = await apiFetch('/api/xiaomi/login', {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      if (res.ok) {
        notify(res.sync?.message || 'Akun Mi Home berhasil terhubung!')
        fetchWifi(false)
        fetchStatus()
        fetchXiaomiDevices()
      }
      return res
    } catch (err) {
      notify(`Gagal login Mi Home: ${err.message}`)
      return { ok: false, status: 'error', message: err.message }
    }
  }

  const stream = status?.stream || {}
  const wifi = status?.wifi || {}
  const yoloOn = Boolean(stream.yolo_enabled)
  const activeGridCount = cameras.filter((c) => c.enabled !== false).length || 1

  const navItems = [
    { id: 'live', label: 'Live & Grid Monitor', badge: `${activeGridCount}`, icon: <IconGrid /> },
    { id: 'cameras', label: 'Tambah & Kelola Kamera', badge: `${cameras.length}`, icon: <IconCameraPlus /> },
    {
      id: 'history',
      label: 'Riwayat & Rekaman',
      badge: `${(status?.history?.total_events ?? history.total ?? 0) + (status?.history?.total_recordings ?? recordings.total ?? 0)}`,
      icon: <IconHistory />,
    },
    { id: 'wifi', label: 'Wi-Fi & Diagnostik', badge: wifi.connected ? 'ON' : 'OFF', icon: <IconWifi /> },
  ]

  const switchTab = (next) => {
    setTab(next)
    setMobileMenuOpen(false)
  }

  return (
    <div className="shell-frame">
      {mobileMenuOpen && <div className="sidebar-overlay" onClick={() => setMobileMenuOpen(false)} />}

      <aside className={`app-sidebar ${sidebarCollapsed ? 'collapsed' : ''} ${mobileMenuOpen ? 'mobile-open' : ''}`}>
        <div className="sidebar-top">
          <div className="sidebar-brand-row">
            <div className="brand-group">
              <img src="/logo.png" alt="Logo" className="brand-logo" />
              {!sidebarCollapsed && (
                <div style={{ minWidth: 0 }}>
                  <h1 className="brand-title">CCTV AI Studio</h1>
                  <div className="brand-sub">
                    <span className={`dot ${stream.status === 'live' ? 'live' : 'warn'}`} />
                    <span>{stream.status === 'live' ? 'Online' : stream.status || 'Wait'}</span>
                  </div>
                </div>
              )}
            </div>
            <button
              type="button"
              className="sidebar-collapse-btn"
              title={sidebarCollapsed ? 'Perluas Sidebar' : 'Ciutkan Sidebar'}
              onClick={() => setSidebarCollapsed((v) => !v)}
            >
              <IconSidebarToggle size={16} collapsed={sidebarCollapsed} />
            </button>
          </div>

          <nav className="sidebar-nav" aria-label="Menu Utama">
            {navItems.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`sidebar-item ${tab === item.id ? 'active' : ''}`}
                title={sidebarCollapsed ? item.label : undefined}
                onClick={() => switchTab(item.id)}
              >
                {item.icon}
                {!sidebarCollapsed && <span className="sidebar-item-label">{item.label}</span>}
                {!sidebarCollapsed && <span className="sidebar-badge">{item.badge}</span>}
              </button>
            ))}
          </nav>
        </div>

        <div className="sidebar-bottom">
          {!sidebarCollapsed && (
            <div className="sidebar-info-card">
              <div className="toggle-row">
                <span className="muted">AI Engine</span>
                <strong>{stream.gpu_name ? 'CUDA GPU' : 'CPU'}</strong>
              </div>
              <div className="muted" style={{ fontSize: '0.71rem', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                {stream.gpu_name || 'YOLOv8n Ready'}
              </div>
              <button
                type="button"
                className="btn btn-yellow-soft"
                style={{ padding: '5px 8px', fontSize: '0.75rem', marginTop: 2 }}
                onClick={() => handleAutoSyncXiaomi()}
              >
                Auto-Sync Mi Home
              </button>
            </div>
          )}
        </div>
      </aside>

      <div className="main-workspace">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="btn mobile-menu-btn"
              onClick={() => setMobileMenuOpen(true)}
            >
              Menu
            </button>
            <div>
              <div style={{ fontWeight: 700, fontSize: '0.96rem' }}>
                {navItems.find((x) => x.id === tab)?.label || 'Dashboard CCTV AI'}
              </div>
              <div className="muted" style={{ fontSize: '0.74rem' }}>
                Multi-Camera Grid · Audio 2-Arah WebRTC · YOLOv8n Real-Time
              </div>
            </div>
          </div>

          <div className="topbar-right">
            <button
              type="button"
              className="wifi-pill"
              onClick={() => switchTab('wifi')}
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

        <main className="workspace-content">
          {tab === 'live' && (
            <LiveTab
              status={status}
              cameras={cameras}
              selectedCamId={selectedCamId}
              onSelectCamId={setSelectedCamId}
              recentHistory={history.items || []}
              recentRecordings={recordings.items || []}
              onUpdateDetection={handleUpdateDetection}
              onCameraAction={handleCameraAction}
              onAutoSyncXiaomi={() => handleAutoSyncXiaomi()}
              onOpenCamerasTab={() => switchTab('cameras')}
              onOpenWifiTab={() => switchTab('wifi')}
              onOpenHistoryTab={() => switchTab('history')}
              onPreviewEvent={setPreviewEvent}
              onPreviewRecording={setPreviewRecording}
              notify={notify}
            />
          )}

          {tab === 'cameras' && (
            <CameraSetupTab
              cameras={cameras}
              wifiData={wifiData}
              xiaomiData={xiaomiData}
              onFetchXiaomiDevices={fetchXiaomiDevices}
              onXiaomiLogin={handleXiaomiLogin}
              onAutoSyncXiaomi={handleAutoSyncXiaomi}
              onBulkAddXiaomi={handleBulkAddXiaomi}
              onAddCamera={handleAddCamera}
              onUpdateCamera={handleUpdateCamera}
              onDeleteCamera={handleDeleteCamera}
              onPingCamera={handlePingCamera}
              onOpenLiveGrid={() => switchTab('live')}
            />
          )}

          {tab === 'history' && (
            <HistoryTab
              history={history}
              recordings={recordings}
              cameras={cameras}
              stats={status?.history}
              onRefresh={fetchHistory}
              onRefreshRecordings={fetchRecordings}
              onDeleteEvent={handleDeleteEvent}
              onClearAll={handleClearHistory}
              onDeleteRecording={handleDeleteRecording}
              onClearRecordings={handleClearRecordings}
              onPreviewEvent={setPreviewEvent}
              onPreviewRecording={setPreviewRecording}
            />
          )}

          {tab === 'wifi' && (
            <WifiTab
              wifiData={wifiData}
              xiaomiData={xiaomiData}
              go2rtcInfo={status?.go2rtc}
              go2rtcLogs={go2rtcLogs}
              onRefreshWifi={fetchWifi}
              onConnectWifi={handleConnectWifi}
              onSaveProfile={handleSaveProfile}
              onDeleteProfile={handleDeleteProfile}
              onToggleAutoSwitch={handleToggleAutoSwitch}
              onDiscoverCamera={handleDiscoverCamera}
              onPingCamera={handlePingCamera}
              onRestartGo2rtc={() => handleCameraAction(selectedCamId || 'aw300', 'restart_go2rtc')}
              onFetchLogs={fetchLogs}
              onFetchXiaomiDevices={fetchXiaomiDevices}
              onAutoSyncXiaomi={handleAutoSyncXiaomi}
              onSelectXiaomiDevice={handleSelectXiaomiDevice}
              onToggleAutoXiaomiSync={handleToggleAutoXiaomiSync}
              onXiaomiLogin={handleXiaomiLogin}
            />
          )}
        </main>
      </div>

      {previewEvent && (
        <div className="modal-backdrop" onClick={() => setPreviewEvent(null)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <img src={previewEvent.snapshot_url} alt={previewEvent.summary} />
            <div style={{ padding: '14px 16px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
              <div>
                <div style={{ fontWeight: 700 }}>{previewEvent.summary}</div>
                <div className="muted">
                  {previewEvent.camera_name || 'Kamera'} | {new Date(previewEvent.created_at).toLocaleString('id-ID')} | Wi-Fi: {previewEvent.wifi_ssid}
                </div>
              </div>
              <button className="btn" onClick={() => setPreviewEvent(null)}>
                Tutup
              </button>
            </div>
          </div>
        </div>
      )}

      {previewRecording && (
        <div className="modal-backdrop" onClick={() => setPreviewRecording(null)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <video src={previewRecording.video_url} controls autoPlay />
            <div style={{ padding: '14px 16px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
              <div>
                <div style={{ fontWeight: 700 }}>{previewRecording.camera_name} — {previewRecording.duration_sec} detik</div>
                <div className="muted">
                  {new Date(previewRecording.created_at).toLocaleString('id-ID')} · {previewRecording.resolution}
                </div>
              </div>
              <div style={{ display: 'flex', gap: 8 }}>
                <a className="btn btn-primary" href={previewRecording.video_url} download={previewRecording.filename}>
                  Unduh MP4
                </a>
                <button className="btn" onClick={() => setPreviewRecording(null)}>
                  Tutup
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {toast && <div className="toast">{toast}</div>}
    </div>
  )
}
