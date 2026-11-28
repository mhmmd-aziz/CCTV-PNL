import { useMemo, useState } from 'react'

const OTHER_BRAND_PRESETS = [
  {
    id: 'tapo',
    name: 'TP-Link Tapo',
    subtitle: 'C200 / C310 / C500',
    source_mode: 'rtsp',
    port: '554',
    template: 'rtsp://USER:PASSWORD@192.168.1.50:554/stream1',
    note: 'Aktifkan Camera Account di aplikasi Tapo (Advanced Settings -> Camera Account), lalu gunakan port 554 (/stream1 = HD, /stream2 = SD).',
  },
  {
    id: 'ezviz',
    name: 'EZVIZ',
    subtitle: 'C6N / H8c / C3TN',
    source_mode: 'rtsp',
    port: '554',
    template: 'rtsp://admin:VERIFICATION_CODE@192.168.1.51:554/h264_stream',
    note: 'Password RTSP EZVIZ biasanya adalah Verification Code 6 huruf yang tercetak di stiker bawah kamera. Aktifkan RTSP di LAN Live View app EZVIZ.',
  },
  {
    id: 'hikvision',
    name: 'Hikvision',
    subtitle: 'IP Cam / NVR',
    source_mode: 'rtsp',
    port: '554',
    template: 'rtsp://admin:PASSWORD@192.168.1.64:554/Streaming/Channels/101',
    note: 'Channel 101 untuk Main Stream (HD), Channel 102 untuk Sub Stream (lancar untuk grid multi-kamera).',
  },
  {
    id: 'dahua',
    name: 'Dahua / Imou',
    subtitle: 'IPC / NVR',
    source_mode: 'rtsp',
    port: '554',
    template: 'rtsp://admin:PASSWORD@192.168.1.108:554/cam/realmonitor?channel=1&subtype=0',
    note: 'subtype=0 untuk Main Stream, subtype=1 untuk Sub Stream. Pastikan password sesuai device Safety Code (Imou) atau admin (Dahua).',
  },
  {
    id: 'bardi',
    name: 'Bardi / Tuya',
    subtitle: 'ONVIF / RTSP',
    source_mode: 'rtsp',
    port: '554 / 8554',
    template: 'rtsp://admin:admin@192.168.1.70:8554/Streaming/Channels/101',
    note: 'Hanya tipe Bardi/Tuya yang mendukung ONVIF di menu Settings app Bardi yang bisa ditarik via RTSP lokal.',
  },
  {
    id: 'custom_rtsp',
    name: 'Generic RTSP / ONVIF',
    subtitle: 'Semua Merek Lain',
    source_mode: 'rtsp',
    port: '554',
    template: 'rtsp://user:pass@192.168.1.80:554/live/ch0',
    note: 'Cocok untuk kamera CCTV merek apa pun atau NVR lokal yang menyediakan stream RTSP / HTTP / RTMP.',
  },
  {
    id: 'webcam',
    name: 'Webcam USB / Laptop',
    subtitle: 'Langsung via USB',
    source_mode: 'webcam',
    port: 'USB',
    template: '0',
    note: 'Pakai index 0 untuk kamera bawaan laptop, atau 1 / 2 jika memasang webcam eksternal USB.',
  },
]

export default function CameraSetupTab({
  cameras = [],
  wifiData,
  xiaomiData,
  onFetchXiaomiDevices,
  onXiaomiLogin,
  onAutoSyncXiaomi,
  onBulkAddXiaomi,
  onAddCamera,
  onUpdateCamera,
  onDeleteCamera,
  onPingCamera,
  onOpenLiveGrid,
}) {
  const [subtab, setSubtab] = useState('mihome') // mihome | other | installed
  const [busy, setBusy] = useState(false)
  const [region, setRegion] = useState(wifiData?.active_camera?.region || 'sg')
  const [selectedMiKeys, setSelectedMiKeys] = useState([])
  const [showMiLogin, setShowMiLogin] = useState(false)
  const [miLoginCreds, setMiLoginCreds] = useState({ username: '', password: '', captcha: '', verify: '' })
  const [miChallenge, setMiChallenge] = useState(null)
  const [miError, setMiError] = useState(null)

  const [selectedPreset, setSelectedPreset] = useState(OTHER_BRAND_PRESETS[0])
  const [otherForm, setOtherForm] = useState({
    name: 'Kamera Tapo Teras',
    ip: '192.168.1.50',
    rtsp_url: OTHER_BRAND_PRESETS[0].template,
    webcam_index: '0',
    use_go2rtc: true,
    yolo_enabled: true,
  })
  const [pingRes, setPingRes] = useState(null)

  const miAccounts = xiaomiData?.accounts || []
  const miDevices = xiaomiData?.devices || []

  const registeredDidSet = useMemo(() => {
    return new Set(cameras.filter((c) => c.source_mode === 'xiaomi' && c.did).map((c) => String(c.did)))
  }, [cameras])

  const handleSelectPreset = (preset) => {
    setSelectedPreset(preset)
    setOtherForm((prev) => ({
      ...prev,
      name: preset.source_mode === 'webcam' ? 'Webcam Laptop' : `Kamera ${preset.name}`,
      rtsp_url: preset.template,
      webcam_index: preset.source_mode === 'webcam' ? preset.template : '0',
      use_go2rtc: preset.source_mode === 'rtsp',
    }))
    setPingRes(null)
  }

  const toggleMiSelection = (did) => {
    setSelectedMiKeys((prev) =>
      prev.includes(did) ? prev.filter((x) => x !== did) : [...prev, did],
    )
  }

  const handleAddSingleXiaomi = async (dev) => {
    setBusy(true)
    try {
      await onBulkAddXiaomi([dev])
    } finally {
      setBusy(false)
    }
  }

  const handleAddCheckedXiaomi = async () => {
    const picks = miDevices.filter((d) => selectedMiKeys.includes(d.did))
    if (picks.length === 0) return
    setBusy(true)
    try {
      await onBulkAddXiaomi(picks)
      setSelectedMiKeys([])
    } finally {
      setBusy(false)
    }
  }

  const handleSubmitOther = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      const isWebcam = selectedPreset.source_mode === 'webcam'
      await onAddCamera({
        name: otherForm.name.trim() || selectedPreset.name,
        brand: selectedPreset.id,
        source_mode: selectedPreset.source_mode,
        enabled: true,
        yolo_enabled: otherForm.yolo_enabled,
        ip: isWebcam ? '' : otherForm.ip.trim(),
        rtsp_url: isWebcam ? '' : otherForm.rtsp_url.trim(),
        webcam_index: isWebcam ? (otherForm.webcam_index.trim() || '0') : '0',
        use_go2rtc: isWebcam ? false : otherForm.use_go2rtc,
        audio_supported: !isWebcam && otherForm.use_go2rtc,
        talk_supported: false,
      })
      onOpenLiveGrid?.()
    } finally {
      setBusy(false)
    }
  }

  const handlePingOther = async () => {
    const match = otherForm.rtsp_url.match(/@(\d+\.\d+\.\d+\.\d+)/)
    const ip = otherForm.ip.trim() || (match ? match[1] : '')
    if (!ip) return
    setBusy(true)
    try {
      const res = await onPingCamera(ip)
      setPingRes(res)
    } finally {
      setBusy(false)
    }
  }

  const handleSubmitMiLogin = async (e) => {
    e.preventDefault()
    setBusy(true)
    setMiError(null)
    try {
      const payload = miChallenge
        ? miChallenge.captcha
          ? { captcha: miLoginCreds.captcha }
          : { verify: miLoginCreds.verify }
        : { username: miLoginCreds.username, password: miLoginCreds.password }

      const res = await onXiaomiLogin(payload)
      if (res?.ok) {
        setShowMiLogin(false)
        setMiChallenge(null)
        setMiLoginCreds({ username: '', password: '', captcha: '', verify: '' })
      } else if (res?.status === 'challenge') {
        setMiChallenge(res)
      } else {
        setMiError(res?.message || 'Gagal menghubungkan akun Mi Home')
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      {/* Header + Mode Switcher */}
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="card-header" style={{ flexWrap: 'wrap', marginBottom: 10 }}>
          <div>
            <h2 className="card-title" style={{ fontSize: '1.08rem' }}>
              Persiapan & Penambahan Multi-Kamera
            </h2>
            <div className="muted">
              Kelola banyak CCTV dalam 1 akun Mi Home, multi-akun Mi Home, maupun kamera merek lain (RTSP / ONVIF / Webcam). Grid di Live Monitor otomatis menyesuaikan jumlah kamera aktif.
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <span className="badge badge-yellow">Terpasang: {cameras.length} kamera</span>
            <span className="badge badge-green">
              Aktif di Grid: {cameras.filter((c) => c.enabled !== false).length}
            </span>
          </div>
        </div>

        <div className="subtab-bar" style={{ marginBottom: 0 }}>
          <button
            type="button"
            className={`subtab-btn ${subtab === 'mihome' ? 'active' : ''}`}
            onClick={() => setSubtab('mihome')}
          >
            1. Akun Mi Home (Banyak Kamera)
          </button>
          <button
            type="button"
            className={`subtab-btn ${subtab === 'other' ? 'active' : ''}`}
            onClick={() => setSubtab('other')}
          >
            2. Kamera Merek Lain (Tapo / EZVIZ / Hikvision / Webcam)
          </button>
          <button
            type="button"
            className={`subtab-btn ${subtab === 'installed' ? 'active' : ''}`}
            onClick={() => setSubtab('installed')}
          >
            3. Daftar Kamera & Panduan Setup ({cameras.length})
          </button>
        </div>
      </div>

      {/* SUBTAB 1: 1 Akun Banyak Kamera / Multi Akun Mi Home */}
      {subtab === 'mihome' && (
        <div className="wifi-grid">
          <div className="card">
            <div className="card-header" style={{ flexWrap: 'wrap' }}>
              <div>
                <h3 className="card-title">Kamera Terdeteksi di Akun Mi Home</h3>
                <div className="muted" style={{ fontSize: '0.76rem' }}>
                  Akun terhubung:{' '}
                  <span className="mono">{miAccounts.length > 0 ? miAccounts.join(', ') : 'Belum ada'}</span>
                </div>
              </div>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                <select
                  className="select"
                  style={{ width: 95, padding: '5px 8px' }}
                  value={region}
                  onChange={(e) => setRegion(e.target.value)}
                >
                  <option value="sg">SG</option>
                  <option value="cn">CN</option>
                  <option value="us">US</option>
                  <option value="de">DE</option>
                </select>
                <button
                  type="button"
                  className="btn btn-yellow-soft"
                  disabled={busy}
                  onClick={() => onFetchXiaomiDevices(region)}
                >
                  Scan Semua Akun
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setShowMiLogin(!showMiLogin)
                    setMiChallenge(null)
                    setMiError(null)
                  }}
                >
                  {showMiLogin ? 'Tutup Login' : '+ Login Akun Mi Home'}
                </button>
              </div>
            </div>

            {showMiLogin && (
              <form
                onSubmit={handleSubmitMiLogin}
                style={{
                  padding: 12,
                  borderRadius: 10,
                  background: 'var(--bg-subtle)',
                  border: '1px solid var(--border)',
                  marginBottom: 12,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 8,
                }}
              >
                <div style={{ fontWeight: 700, fontSize: '0.84rem' }}>
                  Tambah / Login Akun Mi Home
                </div>
                {miError && <span className="badge badge-rose">{miError}</span>}
                {!miChallenge ? (
                  <div className="form-grid">
                    <div className="form-field">
                      <label>Email / No. HP / ID Xiaomi</label>
                      <input
                        className="input"
                        required
                        value={miLoginCreds.username}
                        onChange={(e) => setMiLoginCreds({ ...miLoginCreds, username: e.target.value })}
                      />
                    </div>
                    <div className="form-field">
                      <label>Password Mi Home</label>
                      <input
                        type="password"
                        className="input"
                        required
                        value={miLoginCreds.password}
                        onChange={(e) => setMiLoginCreds({ ...miLoginCreds, password: e.target.value })}
                      />
                    </div>
                  </div>
                ) : miChallenge.captcha ? (
                  <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                    <img
                      src={`data:image/jpeg;base64,${miChallenge.captcha}`}
                      alt="Captcha"
                      style={{ height: 40, borderRadius: 6 }}
                    />
                    <input
                      className="input"
                      required
                      value={miLoginCreds.captcha}
                      onChange={(e) => setMiLoginCreds({ ...miLoginCreds, captcha: e.target.value })}
                      placeholder="Kode Captcha"
                    />
                  </div>
                ) : (
                  <div className="form-field">
                    <label>Kode OTP ({miChallenge.verify_email || miChallenge.verify_phone || '2FA'})</label>
                    <input
                      className="input"
                      required
                      value={miLoginCreds.verify}
                      onChange={(e) => setMiLoginCreds({ ...miLoginCreds, verify: e.target.value })}
                    />
                  </div>
                )}
                <button type="submit" className="btn btn-primary" disabled={busy}>
                  Login & Tarik Daftar Kamera
                </button>
              </form>
            )}

            {miDevices.length === 0 ? (
              <p className="muted">Belum ada perangkat Mi Home terbaca. Klik Scan Semua Akun.</p>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {miDevices.map((dev) => {
                  const alreadyInGrid = registeredDidSet.has(String(dev.did))
                  const checked = selectedMiKeys.includes(dev.did)
                  return (
                    <div
                      key={`${dev.account_id}-${dev.did}`}
                      className={`profile-item ${alreadyInGrid ? 'active-profile' : ''}`}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
                        {!alreadyInGrid && (
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleMiSelection(dev.did)}
                          />
                        )}
                        <div style={{ minWidth: 0 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                            <strong>{dev.name}</strong>
                            {alreadyInGrid ? (
                              <span className="badge badge-green">Terpasang di Grid</span>
                            ) : (
                              <span className="badge badge-amber">Siap Ditambahkan</span>
                            )}
                          </div>
                          <div className="muted mono" style={{ fontSize: '0.73rem', marginTop: 2 }}>
                            IP: {dev.ip || '-'} · DID: {dev.did} · Akun: {dev.account_id} ({dev.region})
                          </div>
                        </div>
                      </div>

                      <button
                        type="button"
                        disabled={busy || alreadyInGrid}
                        className={`btn ${alreadyInGrid ? '' : 'btn-primary'}`}
                        style={{ padding: '6px 11px', fontSize: '0.78rem', flexShrink: 0 }}
                        onClick={() => handleAddSingleXiaomi(dev)}
                      >
                        {alreadyInGrid ? 'Sudah Ada' : '+ Tambah ke Grid'}
                      </button>
                    </div>
                  )
                })}

                {selectedMiKeys.length > 0 && (
                  <button
                    type="button"
                    className="btn btn-primary"
                    style={{ marginTop: 6 }}
                    disabled={busy}
                    onClick={handleAddCheckedXiaomi}
                  >
                    Tambahkan {selectedMiKeys.length} Kamera Terpilih ke Grid Sekaligus
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="card">
            <h3 className="card-title" style={{ marginBottom: 10 }}>
              Cara Kerja Penambahan Banyak Kamera Mi Home
            </h3>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10, fontSize: '0.84rem' }}>
              <div className="control-box">
                <strong>Skenario A: 1 Akun Mi Home Berisi Banyak Kamera (Misal +3 CCTV Baru)</strong>
                <span className="muted">
                  1. Pairing semua kamera baru di aplikasi HP Mi Home dalam 1 akun yang sama & pastikan terhubung ke Wi-Fi lokal.<br />
                  2. Di halaman ini klik <strong>Scan Semua Akun</strong> → seluruh kamera di akun tersebut otomatis muncul dengan <code>DID</code> & <code>IP</code> masing-masing.<br />
                  3. Centang kamera 2, 3, 4 lalu klik <strong>Tambahkan ke Grid Sekaligus</strong>. Masing-masing langsung mendapat stream terpisah dan grid Live Monitor berubah otomatis jadi <code>2x2</code>!
                </span>
              </div>
              <div className="control-box">
                <strong>Skenario B: Banyak Akun Mi Home Berbeda</strong>
                <span className="muted">
                  Klik <strong>+ Login Akun Mi Home</strong> untuk menautkan akun Xiaomi tambahan (token otomatis tersimpan aman di <code>go2rtc.yaml</code>). Kamera dari seluruh akun akan tampil digabung dalam satu daftar di samping.
                </span>
              </div>
              <div style={{ display: 'flex', gap: 8 }}>
                <button type="button" className="btn btn-yellow-soft" onClick={() => onAutoSyncXiaomi(region)}>
                  Auto-Sync IP Kamera
                </button>
                <button type="button" className="btn btn-primary" onClick={onOpenLiveGrid}>
                  Lihat Grid Live Monitor
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* SUBTAB 2: Kamera Merek Lain (Tapo, EZVIZ, Hikvision, Dahua, Bardi, Webcam) */}
      {subtab === 'other' && (
        <div className="wifi-grid">
          <div className="card">
            <h3 className="card-title" style={{ marginBottom: 10 }}>
              1. Pilih Merek / Protokol Kamera
            </h3>
            <div className="brand-preset-grid">
              {OTHER_BRAND_PRESETS.map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  className={`preset-card ${selectedPreset.id === preset.id ? 'active' : ''}`}
                  onClick={() => handleSelectPreset(preset)}
                >
                  <div style={{ fontWeight: 700, fontSize: '0.84rem' }}>{preset.name}</div>
                  <div className="muted" style={{ fontSize: '0.72rem' }}>{preset.subtitle}</div>
                </button>
              ))}
            </div>

            <div className="control-box" style={{ marginTop: 12 }}>
              <div style={{ fontWeight: 700, fontSize: '0.82rem' }}>
                Catatan Konfigurasi {selectedPreset.name} (Port: {selectedPreset.port})
              </div>
              <div className="muted" style={{ fontSize: '0.78rem' }}>{selectedPreset.note}</div>
              <div className="mono" style={{ fontSize: '0.74rem', background: '#fff', padding: '6px 8px', borderRadius: 6, border: '1px solid var(--border)' }}>
                Format: {selectedPreset.template}
              </div>
            </div>
          </div>

          <form className="card" onSubmit={handleSubmitOther}>
            <h3 className="card-title" style={{ marginBottom: 12 }}>
              2. Integrasikan {selectedPreset.name} ke Grid
            </h3>
            <div className="form-grid">
              <div className="form-field full">
                <label>Nama Kamera di Dashboard</label>
                <input
                  className="input"
                  required
                  value={otherForm.name}
                  onChange={(e) => setOtherForm({ ...otherForm, name: e.target.value })}
                  placeholder="Contoh: Kamera Parkiran (Tapo C200)"
                />
              </div>

              {selectedPreset.source_mode === 'webcam' ? (
                <div className="form-field full">
                  <label>Index Device USB / Webcam</label>
                  <input
                    className="input mono"
                    required
                    value={otherForm.webcam_index}
                    onChange={(e) => setOtherForm({ ...otherForm, webcam_index: e.target.value })}
                    placeholder="0"
                  />
                </div>
              ) : (
                <>
                  <div className="form-field full">
                    <label>URL Stream RTSP / HTTP / ONVIF</label>
                    <input
                      className="input mono"
                      required
                      value={otherForm.rtsp_url}
                      onChange={(e) => setOtherForm({ ...otherForm, rtsp_url: e.target.value })}
                      placeholder={selectedPreset.template}
                    />
                  </div>

                  <div className="form-field full">
                    <label>IP Kamera (Opsional untuk Test Ping)</label>
                    <div style={{ display: 'flex', gap: 8 }}>
                      <input
                        className="input mono"
                        value={otherForm.ip}
                        onChange={(e) => setOtherForm({ ...otherForm, ip: e.target.value })}
                        placeholder="192.168.1.50"
                      />
                      <button type="button" className="btn" disabled={busy} onClick={handlePingOther}>
                        Test Ping
                      </button>
                    </div>
                  </div>

                  {pingRes && (
                    <div className="form-field full">
                      <span className={`badge ${pingRes.reachable ? 'badge-green' : 'badge-rose'}`}>
                        {pingRes.reachable
                          ? `IP Kamera Terjangkau (${pingRes.latency_ms ?? '?'} ms)`
                          : 'IP Kamera Tidak Merespons Ping'}
                      </span>
                    </div>
                  )}

                  <div className="form-field full">
                    <label className="toggle-row" style={{ cursor: 'pointer' }}>
                      <span>Lewatkan Media Bridge go2rtc (Direkomendasikan + dukung audio)</span>
                      <input
                        type="checkbox"
                        checked={otherForm.use_go2rtc}
                        onChange={(e) => setOtherForm({ ...otherForm, use_go2rtc: e.target.checked })}
                      />
                    </label>
                  </div>
                </>
              )}

              <div className="form-field full">
                <label className="toggle-row" style={{ cursor: 'pointer' }}>
                  <span>Aktifkan Deteksi YOLOv8n pada kamera ini</span>
                  <input
                    type="checkbox"
                    checked={otherForm.yolo_enabled}
                    onChange={(e) => setOtherForm({ ...otherForm, yolo_enabled: e.target.checked })}
                  />
                </label>
              </div>
            </div>

            <div style={{ marginTop: 14, display: 'flex', gap: 8 }}>
              <button type="submit" className="btn btn-primary" disabled={busy}>
                + Tambahkan ke Dashboard & Grid
              </button>
            </div>
          </form>
        </div>
      )}

      {/* SUBTAB 3: Daftar Kamera Terpasang + Panduan Konfigurasi */}
      {subtab === 'installed' && (
        <div className="sidebar-stack">
          <div className="card">
            <div className="card-header">
              <h3 className="card-title">Daftar Kamera Terkonfigurasi ({cameras.length})</h3>
              <button type="button" className="btn btn-primary" onClick={onOpenLiveGrid}>
                Buka Grid Live
              </button>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {cameras.map((cam) => {
                const rt = cam.runtime || {}
                const isEnabled = cam.enabled !== false
                return (
                  <div
                    key={cam.id}
                    className={`profile-item ${isEnabled ? 'active-profile' : ''}`}
                    style={{ flexWrap: 'wrap' }}
                  >
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                        <strong>{cam.name}</strong>
                        <span className="badge badge-muted">{(cam.brand || cam.source_mode).toUpperCase()}</span>
                        {cam.is_primary && <span className="badge badge-yellow">Utama</span>}
                        <span className={`badge ${rt.status === 'live' ? 'badge-green' : isEnabled ? 'badge-amber' : 'badge-muted'}`}>
                          {isEnabled ? (rt.status || 'wait').toUpperCase() : 'NONAKTIF'}
                        </span>
                      </div>
                      <div className="muted mono" style={{ fontSize: '0.73rem', marginTop: 3 }}>
                        ID: {cam.id} ·{' '}
                        {cam.source_mode === 'xiaomi'
                          ? `Xiaomi IP=${cam.ip} DID=${cam.did} Akun=${cam.account_id}`
                          : cam.source_mode === 'webcam'
                            ? `USB Webcam #${cam.webcam_index}`
                            : cam.rtsp_url}
                      </div>
                    </div>

                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
                      <button
                        type="button"
                        className="btn"
                        style={{ padding: '5px 10px', fontSize: '0.76rem' }}
                        onClick={() =>
                          onUpdateCamera(cam.id, { rotation: ((Number(cam.rotation) || 0) + 90) % 360 })
                        }
                      >
                        Putar: {cam.rotation ?? 0}°
                      </button>
                      <button
                        type="button"
                        className="btn"
                        style={{ padding: '5px 10px', fontSize: '0.76rem' }}
                        onClick={() => onUpdateCamera(cam.id, { enabled: !isEnabled })}
                      >
                        {isEnabled ? 'Sembunyikan dari Grid' : 'Tampilkan di Grid'}
                      </button>
                      <button
                        type="button"
                        className="btn btn-yellow-soft"
                        style={{ padding: '5px 10px', fontSize: '0.76rem' }}
                        onClick={() => onUpdateCamera(cam.id, { yolo_enabled: !cam.yolo_enabled })}
                      >
                        YOLO: {cam.yolo_enabled ? 'ON' : 'OFF'}
                      </button>
                      {cameras.length > 1 && (
                        <button
                          type="button"
                          className="btn btn-danger"
                          style={{ padding: '5px 10px', fontSize: '0.76rem' }}
                          onClick={() => onDeleteCamera(cam.id)}
                        >
                          Hapus
                        </button>
                      )}
                    </div>
                  </div>
                )
              })}
            </div>
          </div>

          <div className="card">
            <h3 className="card-title" style={{ marginBottom: 12 }}>
              Arsitektur Multi-Kamera & Skalabilitas Hardware
            </h3>
            <div className="guide-grid">
              <div className="control-box">
                <strong>1. 1 Akun Mi Home Banyak Kamera</strong>
                <span className="muted">
                  Satu token akun di <code>go2rtc.yaml</code> mengembalikan seluruh list device berdasarkan <code>did</code> unik. Tinggal tambah ke grid tanpa login berulang.
                </span>
              </div>
              <div className="control-box">
                <strong>2. Integrasi Kamera Merek Lain</strong>
                <span className="muted">
                  Kamera RTSP/ONVIF (Tapo, EZVIZ, Hikvision, Dahua) atau Webcam USB dipetakan menjadi stream ID terpisah dan di-decode paralel melalui <code>StreamWorker</code>.
                </span>
              </div>
              <div className="control-box">
                <strong>3. Efisiensi Shared GPU YOLOv8n</strong>
                <span className="muted">
                  Model <code>yolov8n.pt</code> dimuat hanya <strong>1 kali</strong> di memori GPU (<code>SharedYOLODetector</code>) dan dipakai bergantian secara thread-safe oleh seluruh kamera di grid.
                </span>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
