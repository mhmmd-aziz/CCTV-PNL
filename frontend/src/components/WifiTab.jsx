import { useEffect, useState } from 'react'

const EMPTY_FORM = {
  ssid: '',
  label: '',
  account_id: '6904798120',
  region: 'sg',
  ip: '10.113.19.241',
  did: '1107689604',
  model: 'mxiang.camera.mod13',
  subtype: '1',
  mac: '98:a8:29:61:49:de',
  source_mode: 'go2rtc',
  custom_source: '',
  set_as_default: false,
}

export default function WifiTab({
  wifiData,
  xiaomiData,
  go2rtcInfo,
  go2rtcLogs,
  onRefreshWifi,
  onConnectWifi,
  onSaveProfile,
  onDeleteProfile,
  onToggleAutoSwitch,
  onDiscoverCamera,
  onPingCamera,
  onRestartGo2rtc,
  onFetchLogs,
  onFetchXiaomiDevices,
  onAutoSyncXiaomi,
  onSelectXiaomiDevice,
  onToggleAutoXiaomiSync,
  onXiaomiLogin,
}) {
  const current = wifiData?.current || {}
  const activeCam = wifiData?.active_camera || {}
  const profiles = wifiData?.profiles || []
  const savedSsids = wifiData?.windows_saved_ssids || []
  const nearby = wifiData?.nearby_networks || []
  const miAccounts = xiaomiData?.accounts || []
  const miDevices = xiaomiData?.devices || []

  const [form, setForm] = useState(EMPTY_FORM)
  const [busy, setBusy] = useState(false)
  const [scanResult, setScanResult] = useState(null)
  const [pingResult, setPingResult] = useState(null)
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [showLogs, setShowLogs] = useState(false)
  const [showMiLogin, setShowMiLogin] = useState(false)
  const [miLoginCreds, setMiLoginCreds] = useState({ username: '', password: '', captcha: '', verify: '' })
  const [miChallenge, setMiChallenge] = useState(null)
  const [miError, setMiError] = useState(null)

  useEffect(() => {
    if (activeCam && activeCam.ip) {
      setForm((prev) => ({
        ...prev,
        ssid: current.ssid || activeCam.ssid || prev.ssid || 'Nanaue',
        label: activeCam.label || current.ssid || 'Profil Wi-Fi',
        account_id: activeCam.account_id || '6904798120',
        region: activeCam.region || 'sg',
        ip: activeCam.ip || '10.113.19.241',
        did: activeCam.did || '1107689604',
        model: activeCam.model || 'mxiang.camera.mod13',
        subtype: String(activeCam.subtype || '1'),
        mac: activeCam.mac || '98:a8:29:61:49:de',
        source_mode: activeCam.source_mode || 'go2rtc',
        custom_source: activeCam.custom_source || '',
      }))
    }
  }, [current.ssid, activeCam.ip, activeCam.did, activeCam.account_id, activeCam.ssid])

  const loadProfileIntoForm = (profile) => {
    setForm({
      ...EMPTY_FORM,
      ...profile,
      subtype: String(profile.subtype || '1'),
      set_as_default: profile.ssid === wifiData?.default_wifi_ssid,
    })
    setScanResult(null)
    setPingResult(null)
  }

  const handleUseCurrentWifi = () => {
    setForm((prev) => ({
      ...prev,
      ssid: current.ssid || prev.ssid,
      label: current.ssid ? `Wi-Fi ${current.ssid}` : prev.label,
    }))
  }

  const handleDiscover = async () => {
    setBusy(true)
    setScanResult(null)
    try {
      const res = await onDiscoverCamera({
        mac: form.mac,
        account_id: form.account_id,
        region: form.region,
        did: form.did,
      })
      setScanResult(res)
      if (res?.found && res?.ip) {
        setForm((prev) => ({ ...prev, ip: res.ip }))
      }
    } finally {
      setBusy(false)
    }
  }

  const handlePing = async () => {
    setBusy(true)
    setPingResult(null)
    try {
      const res = await onPingCamera(form.ip)
      setPingResult(res)
    } finally {
      setBusy(false)
    }
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      await onSaveProfile(form)
    } finally {
      setBusy(false)
    }
  }

  const handleScanMiDevices = async () => {
    setBusy(true)
    try {
      await onFetchXiaomiDevices(form.region || 'sg')
    } finally {
      setBusy(false)
    }
  }

  const handleAutoSyncNow = async () => {
    setBusy(true)
    try {
      await onAutoSyncXiaomi(form.region || 'sg')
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
    <div className="wifi-grid">
      <div className="sidebar-stack">
        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Wi-Fi Aktif Saat Ini</h3>
            <button className="btn" style={{ padding: '5px 11px' }} onClick={() => onRefreshWifi(true)}>
              Scan Wi-Fi
            </button>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div
              style={{
                padding: 12,
                borderRadius: 10,
                background: 'var(--bg-subtle)',
                border: '1px solid var(--border)',
              }}
            >
              <div className="toggle-row">
                <div>
                  <div className="muted">Nama Wi-Fi Terhubung</div>
                  <div style={{ fontSize: '1.15rem', fontWeight: 700, color: 'var(--text)' }}>
                    {current.ssid || 'Tidak terhubung'}
                  </div>
                </div>
                {wifiData?.match_mode === 'exact' ? (
                  <span className="badge badge-green">Terkonfigurasi</span>
                ) : (
                  <span className="badge badge-yellow">
                    Pakai Bawaan ({wifiData?.default_wifi_ssid || 'Nanaue'})
                  </span>
                )}
              </div>
              <div className="muted" style={{ marginTop: 6 }}>
                IP Laptop: <span className="mono">{current.local_ip || '-'}</span> | Sinyal:{' '}
                <span className="mono">{current.signal != null ? `${current.signal}%` : '-'}</span>
              </div>
            </div>

            <div className="toggle-row" style={{ padding: '4px 2px' }}>
              <div>
                <div style={{ fontSize: '0.84rem', fontWeight: 600 }}>
                  Otomatis Ganti Konfigurasi Saat Pindah Wi-Fi
                </div>
                <div className="muted" style={{ fontSize: '0.75rem' }}>
                  Jika Wi-Fi dikenali, setting kamera otomatis diterapkan
                </div>
              </div>
              <button
                type="button"
                className={`switch ${wifiData?.auto_wifi_switch ? 'on' : ''}`}
                onClick={() => onToggleAutoSwitch(!wifiData?.auto_wifi_switch)}
              />
            </div>
          </div>

          <div style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
            <div className="muted" style={{ marginBottom: 8, fontWeight: 600 }}>
              Pindah Jaringan Wi-Fi Laptop (Klik untuk sambungkan):
            </div>
            {savedSsids.length === 0 ? (
              <p className="muted" style={{ margin: 0 }}>
                Daftar Wi-Fi tersimpan tidak terbaca.
              </p>
            ) : (
              <div className="chip-row">
                {savedSsids.map((ssid) => {
                  const isActive = current.ssid === ssid
                  return (
                    <button
                      key={ssid}
                      type="button"
                      className={`filter-chip ${isActive ? 'active' : ''}`}
                      onClick={() => !isActive && onConnectWifi(ssid)}
                    >
                      {ssid} {isActive ? '(Aktif)' : ''}
                    </button>
                  )
                })}
              </div>
            )}

            {nearby.length > 0 && (
              <div style={{ marginTop: 12 }}>
                <div className="muted" style={{ marginBottom: 6, fontWeight: 600 }}>
                  Wi-Fi Terdeteksi di Sekitar:
                </div>
                <div className="chip-row">
                  {nearby.slice(0, 8).map((net) => (
                    <button
                      key={net.ssid}
                      type="button"
                      className={`filter-chip ${current.ssid === net.ssid ? 'active' : ''}`}
                      onClick={() => onConnectWifi(net.ssid)}
                    >
                      {net.ssid} ({net.signal ?? '?'}%)
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Profil Kamera per Wi-Fi</h3>
            <button
              className="btn btn-yellow-soft"
              style={{ padding: '5px 11px' }}
              onClick={handleUseCurrentWifi}
            >
              Pakai Wi-Fi Aktif
            </button>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {profiles.map((p) => {
              const isCurrent = current.ssid === p.ssid
              const isDefault = wifiData?.default_wifi_ssid === p.ssid
              return (
                <div
                  key={p.ssid}
                  className={`profile-item ${isCurrent ? 'active-profile' : ''}`}
                >
                  <div style={{ minWidth: 0 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                      <strong>{p.ssid}</strong>
                      {isCurrent && <span className="badge badge-green">Wi-Fi Aktif</span>}
                      {isDefault && <span className="badge badge-yellow">Bawaan</span>}
                    </div>
                    <div className="muted mono" style={{ fontSize: '0.75rem', marginTop: 2 }}>
                      {p.source_mode === 'custom'
                        ? `Custom: ${p.custom_source}`
                        : `${p.ip} | subtype=${p.subtype || 1} | did=${p.did}`}
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <button
                      className="btn"
                      style={{ padding: '5px 10px', fontSize: '0.76rem' }}
                      onClick={() => loadProfileIntoForm(p)}
                    >
                      Edit
                    </button>
                    {profiles.length > 1 && (
                      <button
                        className="btn btn-danger"
                        style={{ padding: '5px 9px', fontSize: '0.76rem' }}
                        onClick={() => onDeleteProfile(p.ssid)}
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
      </div>

      <div className="sidebar-stack">
        {/* Kartu Ganti Perangkat Mi Home Otomatis & 1-Klik */}
        <div className="card">
          <div className="card-header" style={{ flexWrap: 'wrap' }}>
            <div>
              <h3 className="card-title">Perangkat Mi Home (Otomatis & 1-Klik)</h3>
              <div className="muted" style={{ fontSize: '0.75rem', marginTop: 2 }}>
                Akun terhubung:{' '}
                <span className="mono">
                  {miAccounts.length > 0 ? miAccounts.join(', ') : 'Belum ada'}
                </span>
              </div>
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              <button
                type="button"
                className="btn btn-primary"
                style={{ padding: '6px 12px', fontSize: '0.8rem' }}
                disabled={busy}
                onClick={handleAutoSyncNow}
              >
                Auto-Sync Sekarang
              </button>
              <button
                type="button"
                className="btn btn-yellow-soft"
                style={{ padding: '6px 11px', fontSize: '0.8rem' }}
                disabled={busy}
                onClick={handleScanMiDevices}
              >
                Scan Mi Home
              </button>
              <button
                type="button"
                className="btn"
                style={{ padding: '6px 11px', fontSize: '0.8rem' }}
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

          <div className="toggle-row" style={{ padding: '4px 2px 10px', borderBottom: '1px solid var(--border)', marginBottom: 10 }}>
            <div>
              <div style={{ fontSize: '0.82rem', fontWeight: 600 }}>
                Otomatis Sesuaikan Perangkat / IP Saat Startup & Putus
              </div>
              <div className="muted" style={{ fontSize: '0.74rem' }}>
                Jika ganti perangkat atau IP berubah di Mi Home, dashboard otomatis mendeteksi & menyambung
              </div>
            </div>
            <button
              type="button"
              className={`switch ${wifiData?.auto_xiaomi_sync !== false ? 'on' : ''}`}
              onClick={() => onToggleAutoXiaomiSync(!(wifiData?.auto_xiaomi_sync !== false))}
            />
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
              <div style={{ fontWeight: 700, fontSize: '0.83rem' }}>
                Hubungkan Akun Mi Home (Xiaomi)
              </div>
              {miError && (
                <span className="badge badge-rose" style={{ alignSelf: 'flex-start' }}>
                  {miError}
                </span>
              )}
              {!miChallenge ? (
                <div className="form-grid">
                  <div className="form-field">
                    <label>Email / No. HP / ID Xiaomi</label>
                    <input
                      className="input"
                      required
                      value={miLoginCreds.username}
                      onChange={(e) => setMiLoginCreds({ ...miLoginCreds, username: e.target.value })}
                      placeholder="email atau id xiaomi"
                    />
                  </div>
                  <div className="form-field">
                    <label>Kata Sandi Mi Home</label>
                    <input
                      type="password"
                      className="input"
                      required
                      value={miLoginCreds.password}
                      onChange={(e) => setMiLoginCreds({ ...miLoginCreds, password: e.target.value })}
                      placeholder="password"
                    />
                  </div>
                </div>
              ) : miChallenge.captcha ? (
                <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
                  <img
                    src={`data:image/jpeg;base64,${miChallenge.captcha}`}
                    alt="Captcha Xiaomi"
                    style={{ height: 42, borderRadius: 6, border: '1px solid var(--border)' }}
                  />
                  <input
                    className="input"
                    style={{ maxWidth: 160 }}
                    required
                    value={miLoginCreds.captcha}
                    onChange={(e) => setMiLoginCreds({ ...miLoginCreds, captcha: e.target.value })}
                    placeholder="Kode Captcha"
                  />
                </div>
              ) : (
                <div className="form-field">
                  <label>
                    Kode Verifikasi ({miChallenge.verify_email || miChallenge.verify_phone || '2FA'})
                  </label>
                  <input
                    className="input"
                    required
                    value={miLoginCreds.verify}
                    onChange={(e) => setMiLoginCreds({ ...miLoginCreds, verify: e.target.value })}
                    placeholder="Masukkan kode OTP dari Xiaomi"
                  />
                </div>
              )}
              <div style={{ display: 'flex', gap: 8 }}>
                <button type="submit" className="btn btn-primary" style={{ padding: '6px 14px' }} disabled={busy}>
                  {miChallenge ? 'Kirim Verifikasi' : 'Login & Sinkronkan'}
                </button>
              </div>
            </form>
          )}

          {miDevices.length === 0 ? (
            <div className="muted" style={{ fontSize: '0.8rem', padding: '6px 2px' }}>
              Belum ada kamera terdeteksi. Klik <strong>Scan Mi Home</strong> atau login akun Mi Home baru di atas.
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {miDevices.map((dev) => {
                const isSelected =
                  activeCam?.did === dev.did &&
                  activeCam?.account_id === dev.account_id &&
                  activeCam?.ip === dev.ip
                return (
                  <div
                    key={`${dev.account_id}-${dev.did}`}
                    className={`profile-item ${isSelected ? 'active-profile' : ''}`}
                  >
                    <div style={{ minWidth: 0 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                        <strong>{dev.name}</strong>
                        {isSelected && <span className="badge badge-green">Dipakai Sekarang</span>}
                        {!dev.is_camera && <span className="badge badge-muted">Non-Kamera</span>}
                      </div>
                      <div className="muted mono" style={{ fontSize: '0.74rem', marginTop: 2 }}>
                        IP: {dev.ip || '-'} | DID: {dev.did} | Akun: {dev.account_id} ({dev.region})
                      </div>
                    </div>
                    <button
                      type="button"
                      className={`btn ${isSelected ? '' : 'btn-yellow-soft'}`}
                      style={{ padding: '6px 12px', fontSize: '0.78rem', flexShrink: 0 }}
                      disabled={busy || isSelected}
                      onClick={() => onSelectXiaomiDevice(dev)}
                    >
                      {isSelected ? 'Aktif' : 'Pakai Perangkat Ini'}
                    </button>
                  </div>
                )
              })}
            </div>
          )}
        </div>

        <form className="card" onSubmit={handleSubmit}>
          <div className="card-header">
            <h3 className="card-title">Atur Kamera untuk Wi-Fi</h3>
            {current.ssid && form.ssid !== current.ssid && (
              <button
                type="button"
                className="btn btn-yellow-soft"
                style={{ padding: '5px 10px', fontSize: '0.76rem' }}
                onClick={handleUseCurrentWifi}
              >
                Isi "{current.ssid}"
              </button>
            )}
          </div>

          <div className="form-grid">
            <div className="form-field">
              <label>Nama Wi-Fi (SSID)</label>
              <input
                className="input"
                required
                value={form.ssid}
                onChange={(e) => setForm({ ...form, ssid: e.target.value })}
                placeholder="Contoh: Nanaue"
              />
            </div>

            <div className="form-field">
              <label>Sumber Video</label>
              <select
                className="select"
                value={form.source_mode}
                onChange={(e) => setForm({ ...form, source_mode: e.target.value })}
              >
                <option value="go2rtc">Xiaomi AW300 (go2rtc)</option>
                <option value="custom">Webcam / URL RTSP Custom</option>
              </select>
            </div>

            {form.source_mode === 'custom' ? (
              <div className="form-field full">
                <label>Source (0 = Webcam laptop, atau URL RTSP / path video)</label>
                <input
                  className="input mono"
                  value={form.custom_source}
                  onChange={(e) => setForm({ ...form, custom_source: e.target.value })}
                  placeholder="0 atau rtsp://..."
                />
              </div>
            ) : (
              <>
                <div className="form-field full">
                  <label>IP Kamera AW300 di Wi-Fi ini</label>
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                    <input
                      className="input mono"
                      style={{ flex: 1, minWidth: 160 }}
                      value={form.ip}
                      onChange={(e) => setForm({ ...form, ip: e.target.value })}
                      placeholder="10.113.19.241"
                    />
                    <button
                      type="button"
                      className="btn btn-yellow-soft"
                      disabled={busy}
                      onClick={handleDiscover}
                    >
                      Cari Otomatis
                    </button>
                    <button
                      type="button"
                      className="btn"
                      disabled={busy}
                      onClick={handlePing}
                    >
                      Test Ping
                    </button>
                  </div>
                </div>

                {scanResult && (
                  <div className="form-field full">
                    <span className={`badge ${scanResult.found ? 'badge-green' : 'badge-amber'}`}>
                      {scanResult.found
                        ? `Ketemu IP ${scanResult.ip} (${scanResult.method})`
                        : `Belum ketemu di jaringan (${scanResult.method})`}
                    </span>
                  </div>
                )}

                {pingResult && (
                  <div className="form-field full">
                    <span className={`badge ${pingResult.reachable ? 'badge-green' : 'badge-rose'}`}>
                      {pingResult.reachable
                        ? `Kamera Terjangkau (${pingResult.latency_ms ?? '?'} ms)`
                        : 'Kamera Tidak Merespons Ping'}
                    </span>
                  </div>
                )}

                <div className="form-field">
                  <label>Kualitas Stream</label>
                  <select
                    className="select"
                    value={form.subtype}
                    onChange={(e) => setForm({ ...form, subtype: e.target.value })}
                  >
                    <option value="1">Subtype 1 (Stabil / Disarankan)</option>
                    <option value="2">Subtype 2 (HD)</option>
                    <option value="auto">Auto</option>
                  </select>
                </div>

                <div className="form-field">
                  <label>Server Region Mi Home</label>
                  <select
                    className="select"
                    value={form.region}
                    onChange={(e) => setForm({ ...form, region: e.target.value })}
                  >
                    <option value="sg">Singapore (sg / Indonesia)</option>
                    <option value="cn">China (cn)</option>
                    <option value="de">Europe (de)</option>
                    <option value="us">US (us)</option>
                  </select>
                </div>
              </>
            )}

            <div className="form-field full">
              <button
                type="button"
                className="btn"
                style={{ justifyContent: 'space-between' }}
                onClick={() => setShowAdvanced(!showAdvanced)}
              >
                <span>Detail Akun & Perangkat Xiaomi (Opsional)</span>
                <span className="muted">{showAdvanced ? 'Tutup' : 'Buka'}</span>
              </button>
            </div>

            {showAdvanced && (
              <>
                <div className="form-field">
                  <label>ID Akun Xiaomi</label>
                  <input
                    className="input mono"
                    value={form.account_id}
                    onChange={(e) => setForm({ ...form, account_id: e.target.value })}
                  />
                </div>
                <div className="form-field">
                  <label>Device ID (did)</label>
                  <input
                    className="input mono"
                    value={form.did}
                    onChange={(e) => setForm({ ...form, did: e.target.value })}
                  />
                </div>
                <div className="form-field">
                  <label>Model</label>
                  <input
                    className="input mono"
                    value={form.model}
                    onChange={(e) => setForm({ ...form, model: e.target.value })}
                  />
                </div>
                <div className="form-field">
                  <label>MAC Address Kamera</label>
                  <input
                    className="input mono"
                    value={form.mac}
                    onChange={(e) => setForm({ ...form, mac: e.target.value })}
                  />
                </div>
              </>
            )}

            <div className="form-field full" style={{ marginTop: 4 }}>
              <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  checked={form.set_as_default}
                  onChange={(e) => setForm({ ...form, set_as_default: e.target.checked })}
                />
                <span>Jadikan konfigurasi bawaan jika tersambung ke Wi-Fi baru</span>
              </label>
            </div>
          </div>

          <div style={{ display: 'flex', gap: 10, marginTop: 14, flexWrap: 'wrap' }}>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              Simpan & Terapkan Sekarang
            </button>
          </div>
        </form>

        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Gateway go2rtc</h3>
            <div style={{ display: 'flex', gap: 8 }}>
              <span className={`badge ${go2rtcInfo?.alive ? 'badge-green' : 'badge-rose'}`}>
                {go2rtcInfo?.alive ? 'Online (:1984)' : 'Offline'}
              </span>
              <button className="btn" style={{ padding: '5px 10px' }} onClick={onRestartGo2rtc}>
                Restart go2rtc
              </button>
              <button
                className="btn"
                style={{ padding: '5px 10px' }}
                onClick={() => {
                  setShowLogs(!showLogs)
                  if (!showLogs) onFetchLogs()
                }}
              >
                {showLogs ? 'Tutup Log' : 'Lihat Log'}
              </button>
            </div>
          </div>
          <div className="muted">
            Producers: <span className="mono">{go2rtcInfo?.producers ?? 0}</span> | Consumers:{' '}
            <span className="mono">{go2rtcInfo?.consumers ?? 0}</span> | Media siap:{' '}
            <span className="mono">{go2rtcInfo?.has_media ? 'Ya' : 'Menunggu'}</span>
          </div>
          {showLogs && (
            <div className="log-box" style={{ marginTop: 10 }}>
              {(go2rtcLogs || []).length > 0
                ? go2rtcLogs.slice(-40).join('\n')
                : 'Belum ada log baru dari proses go2rtc yang dikelola dashboard.'}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
