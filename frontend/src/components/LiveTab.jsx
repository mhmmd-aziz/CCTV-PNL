import { useMemo, useRef, useState } from 'react'
import { useCameraAudio } from '../hooks/useCameraAudio.js'
import {
  IconBulb,
  IconCameraPlus,
  IconExpand,
  IconFlip,
  IconPhone,
  IconPower,
  IconRecord,
  IconRotate,
  IconScreenshot,
  IconSiren,
  IconVolume,
} from './Icons.jsx'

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

function formatDuration(sec) {
  const s = Math.max(0, Math.floor(sec || 0))
  const mm = String(Math.floor(s / 60)).padStart(2, '0')
  const ss = String(s % 60).padStart(2, '0')
  return `${mm}:${ss}`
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

function nextQualityAction(subtype) {
  const s = String(subtype || '1').toLowerCase()
  if (s === '1' || s === 'sd') return 'quality_hd'
  if (s === '0' || s === '2' || s === 'hd') return 'quality_auto'
  return 'quality_sd'
}

function qualityLabel(subtype) {
  const s = String(subtype || '1').toLowerCase()
  if (s === '0' || s === '2' || s === 'hd') return 'HD 2K'
  if (s === '3' || s === 'auto') return 'Auto'
  return 'SD'
}

function parseResolution(resStr) {
  if (!resStr || typeof resStr !== 'string') return { rw: 0, rh: 0, isPortrait: false }
  const parts = resStr.toLowerCase().split('x')
  if (parts.length !== 2) return { rw: 0, rh: 0, isPortrait: false }
  const rw = parseInt(parts[0], 10) || 0
  const rh = parseInt(parts[1], 10) || 0
  return { rw, rh, isPortrait: rw > 0 && rh > 0 && rh > rw }
}

export default function LiveTab({
  status,
  cameras = [],
  selectedCamId,
  onSelectCamId,
  recentHistory = [],
  recentRecordings = [],
  onUpdateDetection,
  onCameraAction,
  onAutoSyncXiaomi,
  onOpenCamerasTab,
  onOpenWifiTab,
  onOpenHistoryTab,
  onPreviewEvent,
  onPreviewRecording,
  notify,
}) {
  const stageRef = useRef(null)
  const [layoutMode, setLayoutMode] = useState('auto') // auto | 1x1 | 2x2 | 3x2

  const stream = status?.stream || {}
  const wifi = status?.wifi || {}

  const enabledCameras = useMemo(() => {
    const activeList = (cameras || []).filter((c) => c.enabled !== false)
    if (activeList.length > 0) return activeList
    return [
      {
        id: 'aw300',
        name: wifi?.active_camera?.label || 'Xiaomi AW300',
        brand: 'xiaomi',
        source_mode: 'xiaomi',
        subtype: wifi?.active_camera?.subtype || '1',
        use_go2rtc: true,
        audio_supported: true,
        talk_supported: true,
        yolo_enabled: Boolean(stream.yolo_enabled),
        hardware: { siren_on: false, light_on: false },
        runtime: stream,
      },
    ]
  }, [cameras, stream, wifi?.active_camera?.label, wifi?.active_camera?.subtype])

  const selectedCam = useMemo(() => {
    return (
      enabledCameras.find((c) => c.id === selectedCamId) ||
      enabledCameras.find((c) => c.is_primary) ||
      enabledCameras[0]
    )
  }, [enabledCameras, selectedCamId])

  const selectedRuntime = selectedCam?.runtime || stream || {}
  const selectedHw = selectedCam?.hardware || { siren_on: false, light_on: false }
  const isXiaomiCam = selectedCam?.source_mode === 'xiaomi'
  const isLive = selectedRuntime.status === 'live'
  const isPaused = selectedRuntime.status === 'paused' || Boolean(selectedRuntime.paused)
  const isRecording = Boolean(selectedRuntime.recording)
  const isHwSirenOn = Boolean(selectedHw.siren_on)
  const isLightOn = Boolean(selectedHw.light_on)
  const yoloOn = Boolean(selectedRuntime.yolo_enabled ?? stream.yolo_enabled)
  const autoSnapOn = Boolean(stream.auto_snapshot)
  const presetId = getPresetId(stream.classes)

  const go2rtcAudioSrc =
    selectedCam && (selectedCam.source_mode === 'xiaomi' || (selectedCam.source_mode === 'rtsp' && selectedCam.use_go2rtc))
      ? selectedCam.id
      : null

  const audio = useCameraAudio(go2rtcAudioSrc, { onNotify: notify })
  const isSirenOn = Boolean(isHwSirenOn)

  const handleToggleSiren = async () => {
    if (isSirenOn) {
      onCameraAction(selectedCam.id, 'siren_off')
      return
    }
    const hadAudioOpen = Boolean(audio.listenOn || audio.talkOn || audio.audioState !== 'idle')
    audio.stopAll()
    if (hadAudioOpen) {
      await new Promise((resolve) => setTimeout(resolve, 260))
    }
    onCameraAction(selectedCam.id, 'siren_on')
  }

  const handleStopAllSiren = () => {
    onCameraAction(selectedCam.id, 'siren_off')
  }

  const handleToggleTalk = () => {
    audio.toggleTalk()
  }

  const handleHangUpTalk = () => {
    audio.hangUpTalk()
  }

  const effectiveColsClass = useMemo(() => {
    if (layoutMode === '1x1') return 'cols-1'
    if (layoutMode === '2x2') return 'cols-2'
    if (layoutMode === '3x2') return 'cols-3'
    if (enabledCameras.length <= 1) return 'cols-1'
    if (enabledCameras.length <= 4) return 'cols-2'
    return 'cols-3'
  }, [layoutMode, enabledCameras.length])

  const displayedCameras = useMemo(() => {
    if (layoutMode === '1x1' && selectedCam) return [selectedCam]
    return enabledCameras
  }, [layoutMode, enabledCameras, selectedCam])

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
        <audio ref={audio.audioElRef} autoPlay playsInline style={{ display: 'none' }} />

        {/* Adaptive Grid Header */}
        <div className="card-header" style={{ flexWrap: 'wrap', marginBottom: 12 }}>
          <div>
            <h2 className="card-title" style={{ fontSize: '1rem' }}>
              Monitor Kamera ({enabledCameras.length} Aktif)
            </h2>
            <div className="muted" style={{ fontSize: '0.75rem' }}>
              Grid menyesuaikan jumlah kamera otomatis — kontrol kamera & mode Auto-Snapshot tersedia di bawah
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            <div className="chip-row">
              {[
                { id: 'auto', label: `Auto (${enabledCameras.length <= 1 ? '1x1' : enabledCameras.length <= 4 ? '2x2' : '3x2'})` },
                { id: '1x1', label: 'Fokus 1x1' },
                { id: '2x2', label: 'Grid 2x2' },
                { id: '3x2', label: 'Grid 3x2' },
              ].map((m) => (
                <button
                  key={m.id}
                  type="button"
                  className={`filter-chip ${layoutMode === m.id ? 'active' : ''}`}
                  onClick={() => setLayoutMode(m.id)}
                >
                  {m.label}
                </button>
              ))}
            </div>

            <button
              type="button"
              className="btn btn-primary"
              style={{ padding: '5px 11px', fontSize: '0.78rem' }}
              onClick={onOpenCamerasTab}
            >
              <IconCameraPlus size={15} />
              Tambah Kamera
            </button>
          </div>
        </div>

        {layoutMode === '1x1' && enabledCameras.length > 1 && (
          <div className="chip-row" style={{ marginBottom: 10 }}>
            {enabledCameras.map((cam) => (
              <button
                key={cam.id}
                type="button"
                className={`filter-chip ${selectedCam?.id === cam.id ? 'active' : ''}`}
                onClick={() => onSelectCamId(cam.id)}
              >
                {cam.name}
              </button>
            ))}
          </div>
        )}

        {/* Adaptive Multi-Camera Grid */}
        <div ref={stageRef} className={`cam-grid ${effectiveColsClass}`}>
          {displayedCameras.map((cam) => {
            const rt = cam.runtime || {}
            const hw = cam.hardware || {}
            const camLive = rt.status === 'live'
            const camPaused = rt.status === 'paused' || Boolean(rt.paused)
            const camRec = Boolean(rt.recording)
            const camYolo = Boolean(rt.yolo_enabled)
            const isSelected = selectedCam?.id === cam.id
            const { rw, rh, isPortrait } = parseResolution(rt.resolution)
            const stageStyle =
              rw > 0 && rh > 0
                ? {
                    aspectRatio: `${rw} / ${rh}`,
                    ...(isPortrait
                      ? { maxHeight: '72vh', maxWidth: 'min(100%, 440px)', margin: '0 auto' }
                      : {}),
                  }
                : undefined

            return (
              <div
                key={cam.id}
                className={`cam-tile ${isSelected ? 'selected' : ''} ${isPortrait ? 'is-portrait' : ''}`}
                onClick={() => onSelectCamId(cam.id)}
              >
                <div className={`video-stage ${isPortrait ? 'is-portrait' : ''}`} style={stageStyle}>
                  <img
                    src={`/api/cameras/${encodeURIComponent(cam.id)}/video_feed`}
                    alt={`Live Stream ${cam.name}`}
                  />

                  <div className="video-hud-top">
                    <div className="hud-group">
                      <span className="hud-chip">
                        <span className={`dot ${camLive ? 'live' : camPaused ? 'warn' : 'err'}`} />
                        <strong>{cam.name}</strong>
                        <span>({camLive ? 'LIVE' : camPaused ? 'PAUSED' : (rt.status || 'WAIT').toUpperCase()})</span>
                      </span>
                      <span className="hud-chip">{rt.fps ?? 0} FPS</span>
                      {rt.resolution && <span className="hud-chip">{rt.resolution}</span>}
                      {hw.siren_on && (
                        <span className="hud-chip rec-chip">SIRINE CCTV ON</span>
                      )}
                      {camRec && (
                        <span className="hud-chip rec-chip">
                          ● REC {formatDuration(rt.recording_sec)}
                        </span>
                      )}
                    </div>

                    {/* Top-right Mi Home quick overlay icons: Lampu, Audio, Kualitas, Fullscreen */}
                    <div className="hud-group" onClick={(e) => e.stopPropagation()}>
                      {cam.source_mode === 'xiaomi' && (
                        <button
                          type="button"
                          className="hud-btn"
                          style={
                            hw.light_on
                              ? { background: 'var(--yellow)', borderColor: 'var(--yellow-hover)' }
                              : undefined
                          }
                          onClick={() => onCameraAction(cam.id, hw.light_on ? 'light_off' : 'light_on')}
                          title="Lampu Sorot CCTV (Spotlight)"
                        >
                          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                            <IconBulb size={14} active={Boolean(hw.light_on)} />
                            {hw.light_on ? 'Lampu ON' : 'Lampu'}
                          </span>
                        </button>
                      )}

                      {isSelected && go2rtcAudioSrc && (
                        <button
                          type="button"
                          className="hud-btn"
                          style={
                            audio.listenOn
                              ? { background: 'var(--yellow)', borderColor: 'var(--yellow-hover)' }
                              : undefined
                          }
                          onClick={audio.toggleListen}
                          title="Mute / Unmute Audio CCTV"
                        >
                          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                            <IconVolume size={14} muted={!audio.listenOn} />
                            {audio.listenOn ? 'Audio ON' : 'Mute'}
                          </span>
                        </button>
                      )}

                      {cam.source_mode === 'xiaomi' && (
                        <button
                          type="button"
                          className="hud-btn"
                          onClick={() => onCameraAction(cam.id, nextQualityAction(cam.subtype))}
                          title="Ubah Kualitas Stream (SD / HD / Auto)"
                        >
                          {qualityLabel(cam.subtype)}
                        </button>
                      )}

                      {cam.source_mode === 'xiaomi' && (
                        <button
                          type="button"
                          className="hud-btn"
                          onClick={onAutoSyncXiaomi}
                          title="Auto-Sync Mi Home"
                        >
                          Sync Mi Home
                        </button>
                      )}

                      <button
                        type="button"
                        className="hud-btn"
                        onClick={() => onCameraAction(cam.id, 'rotate_cw')}
                        title="Putar Tampilan 90° (Portrait / Landscape / 180°)"
                      >
                        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                          <IconRotate size={13} />
                          {(rt.rotation ?? cam.rotation ?? 0) !== 0 ? `${rt.rotation ?? cam.rotation}°` : 'Putar'}
                        </span>
                      </button>

                      <button
                        type="button"
                        className="hud-btn"
                        onClick={handleFullscreen}
                        title="Layar Penuh"
                      >
                        <IconExpand size={14} />
                      </button>
                    </div>
                  </div>

                  <div className="video-hud-bottom">
                    <div className="hud-group">
                      <span className="hud-chip">
                        {camYolo ? `YOLOv8n · ${rt.det_count ?? 0} objek` : 'YOLO OFF'}
                      </span>
                      <button
                        type="button"
                        className="hud-btn"
                        style={
                          autoSnapOn
                            ? { background: 'var(--green-soft)', borderColor: '#86efac', color: 'var(--green-ink)' }
                            : undefined
                        }
                        onClick={(e) => {
                          e.stopPropagation()
                          onUpdateDetection({ auto_snapshot: !autoSnapOn })
                        }}
                        title="Klik untuk aktif/nonaktifkan Mode Auto-Snapshot saat objek terdeteksi"
                      >
                        Auto-Snapshot: {autoSnapOn ? 'AKTIF' : 'OFF'}
                      </button>
                    </div>
                    {isSelected && (
                      <div className="hud-group">
                        <span className="hud-chip" style={{ background: 'var(--yellow)' }}>
                          Kamera Terpilih
                        </span>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )
          })}
        </div>

        {/* Offline helper banner */}
        {!isLive && !isPaused && (
          <div
            style={{
              marginTop: 10,
              padding: '10px 12px',
              borderRadius: 10,
              background: 'var(--amber-soft)',
              border: '1px solid #fde68a',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 10,
              flexWrap: 'wrap',
              fontSize: '0.82rem',
              color: 'var(--amber-ink)',
            }}
          >
            <span>
              Kamera <strong>{selectedCam?.name}</strong> belum live? Jika baru ganti perangkat atau IP di Mi Home, klik Sync.
            </span>
            <div style={{ display: 'flex', gap: 8 }}>
              <button
                type="button"
                className="btn btn-primary"
                style={{ padding: '5px 12px', fontSize: '0.78rem' }}
                onClick={onAutoSyncXiaomi}
              >
                Auto-Sync Mi Home
              </button>
              <button
                type="button"
                className="btn"
                style={{ padding: '5px 12px', fontSize: '0.78rem' }}
                onClick={onOpenCamerasTab}
              >
                Atur Kamera
              </button>
            </div>
          </div>
        )}

        {/* Mi Home Mirror Remote Control Dock */}
        <div className="remote-dock">
          <div className="remote-header">
            <div>
              <div style={{ fontWeight: 700, fontSize: '0.92rem' }}>
                Remote Kontrol Kamera — {selectedCam?.name || 'Xiaomi AW300'}
              </div>
              <div className="muted" style={{ fontSize: '0.75rem' }}>
                Kontrol langsung ke kamera: Suara (Mode Telepon), Screenshot, Rekam Video, Sirine asli ke speaker CCTV, Lampu Sorot & Mode Auto-Snapshot
              </div>
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
              {audio.audioState === 'connecting' && <span className="badge badge-amber">Menyambung Audio WebRTC...</span>}
              {audio.audioState === 'live' && <span className="badge badge-green">Audio WebRTC Aktif</span>}
              {audio.audioError && <span className="badge badge-rose">{audio.audioError}</span>}
              {isSirenOn && <span className="badge badge-rose">Sirine Mi Home Aktif (Di Speaker CCTV)</span>}
            </div>
          </div>

          {/* Interactive Phone Call Mode Bar when Talk is clicked */}
          {audio.talkOn && (
            <div className="phone-call-bar">
              <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <span
                  style={{
                    width: 34,
                    height: 34,
                    borderRadius: '50%',
                    background: '#10b981',
                    color: '#fff',
                    display: 'inline-flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                  }}
                >
                  <IconPhone size={18} />
                </span>
                <div>
                  <div style={{ fontWeight: 700, fontSize: '0.88rem' }}>
                    Mode Telepon Aktif — {selectedCam?.name} ({formatDuration(audio.talkSeconds)})
                  </div>
                  <div style={{ fontSize: '0.75rem', opacity: 0.9 }}>
                    Mikrofon Anda terhubung langsung ke speaker kamera + suara sekitar kamera diputar
                  </div>
                </div>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <span style={{ fontSize: '0.74rem', fontWeight: 600 }}>Mic</span>
                  <div className="mic-meter-track">
                    <div className="mic-meter-fill" style={{ width: `${audio.micLevel}%` }} />
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-danger"
                  style={{ background: '#dc2626', color: '#fff', borderColor: '#991b1b' }}
                  onClick={handleHangUpTalk}
                >
                  Tutup Telepon
                </button>
              </div>
            </div>
          )}

          {/* Siren Active Banner */}
          {isSirenOn && (
            <div
              className="phone-call-bar"
              style={{ background: '#fef2f2', borderColor: '#fca5a5', color: '#991b1b' }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <IconSiren size={20} />
                <div>
                  <div style={{ fontWeight: 700, fontSize: '0.88rem' }}>
                    SIRINE ASLI MI HOME AKTIF — Speaker {selectedCam?.name}
                  </div>
                  <div style={{ fontSize: '0.75rem' }}>
                    Menggunakan alarm bawaan AW300 langsung di speaker CCTV (tanpa mic & 0% suara di laptop)
                  </div>
                </div>
              </div>
              <div style={{ display: 'flex', gap: 8 }}>
                <button
                  type="button"
                  className="btn btn-danger"
                  style={{ background: '#dc2626', color: '#fff', borderColor: '#991b1b' }}
                  onClick={handleStopAllSiren}
                >
                  Matikan Sirine CCTV
                </button>
              </div>
            </div>
          )}

          <div className="remote-actions-grid">
            {/* 1. Suara / Mode Telepon (2-Way Intercom) */}
            <button
              type="button"
              disabled={!go2rtcAudioSrc}
              className={`remote-btn ${audio.talkOn ? 'is-active-green' : ''}`}
              onClick={handleToggleTalk}
            >
              <IconPhone size={20} />
              <span className="remote-btn-title">{audio.talkOn ? 'Mode Telepon' : 'Suara (Bicara)'}</span>
              <span className="remote-btn-sub">
                {audio.talkOn ? `Aktif · ${formatDuration(audio.talkSeconds)}` : 'Klik = Mode Telepon'}
              </span>
            </button>

            {/* 2. Screenshot */}
            <button
              type="button"
              disabled={!isLive}
              className="remote-btn"
              onClick={() => onCameraAction(selectedCam.id, 'snapshot')}
            >
              <IconScreenshot size={20} />
              <span className="remote-btn-title">Screenshot</span>
              <span className="remote-btn-sub">Simpan gambar HD</span>
            </button>

            {/* 3. Video Record MP4 */}
            <button
              type="button"
              disabled={!isLive && !isRecording}
              className={`remote-btn ${isRecording ? 'is-active-danger' : ''}`}
              onClick={() => onCameraAction(selectedCam.id, isRecording ? 'record_stop' : 'record_start')}
            >
              <IconRecord size={20} active={isRecording} />
              <span className="remote-btn-title">{isRecording ? 'Stop Rekam' : 'Video Record'}</span>
              <span className="remote-btn-sub">
                {isRecording ? `● REC ${formatDuration(selectedRuntime.recording_sec)}` : 'Simpan klip MP4'}
              </span>
            </button>

            {/* 4. Sirine Asli Mi Home (Hardware CCTV) */}
            <button
              type="button"
              disabled={!isXiaomiCam}
              className={`remote-btn ${isSirenOn ? 'is-active-amber' : ''}`}
              onClick={handleToggleSiren}
            >
              <IconSiren size={20} />
              <span className="remote-btn-title">{isSirenOn ? 'Sirine BUNYI' : 'Sirine CCTV'}</span>
              <span className="remote-btn-sub">
                {isXiaomiCam ? (isSirenOn ? 'Bunyi di CCTV · Matikan' : 'Alarm asli Mi Home') : 'Khusus Mi Home'}
              </span>
            </button>

            {/* 5. Lampu Sorot / Spotlight AW300 */}
            <button
              type="button"
              disabled={!isXiaomiCam}
              className={`remote-btn ${isLightOn ? 'is-active-yellow' : ''}`}
              onClick={() => onCameraAction(selectedCam.id, isLightOn ? 'light_off' : 'light_on')}
            >
              <IconBulb size={20} active={isLightOn} />
              <span className="remote-btn-title">{isLightOn ? 'Lampu ON' : 'Lampu Sorot'}</span>
              <span className="remote-btn-sub">
                {isXiaomiCam ? (isLightOn ? 'LED menyala' : 'LED AW300') : 'Khusus Mi Home'}
              </span>
            </button>

            {/* 6. Dengar Audio Sekitar + Kamera On/Off */}
            <button
              type="button"
              disabled={!go2rtcAudioSrc}
              className={`remote-btn ${audio.listenOn ? 'is-active-yellow' : ''}`}
              onClick={audio.toggleListen}
            >
              <IconVolume size={20} muted={!audio.listenOn} />
              <span className="remote-btn-title">{audio.listenOn ? 'Audio ON' : 'Dengar Audio'}</span>
              <span className="remote-btn-sub">{audio.listenOn ? 'Speaker menyala' : 'Dengar mic CCTV'}</span>
            </button>

            <button
              type="button"
              className={`remote-btn ${!isPaused ? 'is-active-green' : ''}`}
              onClick={() => onCameraAction(selectedCam.id, isPaused ? 'resume' : 'pause')}
            >
              <IconPower size={20} />
              <span className="remote-btn-title">{isPaused ? 'Nyalakan Kamera' : 'Kamera Aktif'}</span>
              <span className="remote-btn-sub">{isPaused ? 'Klik untuk lanjut' : 'Klik untuk jeda'}</span>
            </button>

            {/* 7. Putar 90° & Balik Arah 180° */}
            <button
              type="button"
              className={`remote-btn ${(selectedRuntime.rotation ?? selectedCam?.rotation ?? 0) !== 0 ? 'is-active-yellow' : ''}`}
              onClick={() => onCameraAction(selectedCam.id, 'rotate_cw')}
            >
              <IconRotate size={20} />
              <span className="remote-btn-title">
                Putar 90° ({selectedRuntime.rotation ?? selectedCam?.rotation ?? 0}°)
              </span>
              <span className="remote-btn-sub">Sesuaikan Portrait/Lanskap</span>
            </button>

            <button
              type="button"
              className="remote-btn"
              onClick={() => onCameraAction(selectedCam.id, 'flip_180')}
            >
              <IconFlip size={20} />
              <span className="remote-btn-title">Balik 180°</span>
              <span className="remote-btn-sub">
                {isXiaomiCam ? 'Putar arah terbalik' : 'Balik atas-bawah'}
              </span>
            </button>

            {isXiaomiCam && (
              <button
                type="button"
                className="remote-btn"
                onClick={() => onCameraAction(selectedCam.id, 'rollover_hw')}
              >
                <IconFlip size={20} />
                <span className="remote-btn-title">Balik Sensor CCTV</span>
                <span className="remote-btn-sub">Sinkron Mi Home 180°</span>
              </button>
            )}
          </div>
        </div>

        {/* YOLO & Mode Auto-Snapshot Strip */}
        <div className="control-strip">
          <div className="control-box">
            <div className="control-label">
              <span>Mode Deteksi YOLOv8n ({selectedCam?.name})</span>
              <span className={`badge ${yoloOn ? 'badge-yellow' : 'badge-muted'}`}>
                {yoloOn ? 'AKTIF' : 'NONAKTIF'}
              </span>
            </div>
            <div className="toggle-row">
              <span className="muted">
                {yoloOn ? 'Deteksi objek & bounding box aktif' : 'Stream polos tanpa bounding box'}
              </span>
              <button
                type="button"
                aria-label="Toggle YOLO Kamera"
                className={`switch ${yoloOn ? 'on' : ''}`}
                onClick={() => onCameraAction(selectedCam.id, yoloOn ? 'yolo_off' : 'yolo_on')}
              />
            </div>
          </div>

          <div className="control-box">
            <div className="control-label">
              <span>Mode Auto-Snapshot Deteksi</span>
              <span className={`badge ${autoSnapOn ? 'badge-green' : 'badge-muted'}`}>
                {autoSnapOn ? 'AKTIF' : 'NONAKTIF'}
              </span>
            </div>
            <div className="toggle-row">
              <span className="muted">
                {autoSnapOn
                  ? `Otomatis simpan foto saat ada objek (jeda ${stream.cooldown ?? 8}s)`
                  : 'Mati (hanya foto saat klik Screenshot)'}
              </span>
              <button
                type="button"
                aria-label="Toggle Auto Snapshot"
                className={`switch ${autoSnapOn ? 'on' : ''}`}
                onClick={() => onUpdateDetection({ auto_snapshot: !autoSnapOn })}
              />
            </div>
          </div>

          <div className="control-box">
            <div className="control-label">
              <span>Filter Target & Sensitivitas</span>
              <span className="mono">{Number(stream.conf ?? 0.4).toFixed(2)}</span>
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
            <input
              type="range"
              min="0.2"
              max="0.85"
              step="0.05"
              value={stream.conf ?? 0.4}
              onChange={(e) => onUpdateDetection({ conf: parseFloat(e.target.value) })}
            />
          </div>
        </div>
      </div>

      {/* Right Context Stack */}
      <div className="sidebar-stack">
        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Deteksi — {selectedCam?.name}</h3>
            <span className="badge badge-yellow">{selectedRuntime.det_count ?? 0} objek</span>
          </div>
          {!yoloOn ? (
            <p className="muted" style={{ margin: 0 }}>
              Mode YOLO kamera ini dimatikan. Aktifkan switch YOLO di bawah grid untuk mendeteksi objek.
            </p>
          ) : (selectedRuntime.detections || []).length === 0 ? (
            <p className="muted" style={{ margin: 0 }}>
              Belum ada objek terdeteksi di frame kamera terpilih.
            </p>
          ) : (
            <div className="det-list">
              {selectedRuntime.detections.map((d, idx) => (
                <span key={`${d.class_id}-${idx}`} className="badge badge-yellow">
                  {d.label} ({Math.round(d.conf * 100)}%)
                </span>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Status & Mode Aktif</h3>
            <button className="btn" style={{ padding: '5px 11px' }} onClick={onOpenWifiTab}>
              Wi-Fi
            </button>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, fontSize: '0.84rem' }}>
            <div className="toggle-row">
              <span className="muted">Wi-Fi Laptop</span>
              <strong>{wifi.ssid || 'Tidak terhubung'}</strong>
            </div>
            <div className="toggle-row">
              <span className="muted">Mode Auto-Snapshot</span>
              <span className={`badge ${autoSnapOn ? 'badge-green' : 'badge-muted'}`}>
                {autoSnapOn ? `AKTIF (${stream.cooldown ?? 8}s)` : 'NONAKTIF'}
              </span>
            </div>
            <div className="toggle-row">
              <span className="muted">Kualitas Stream</span>
              <div className="chip-row">
                {[
                  { act: 'quality_sd', label: 'SD', active: qualityLabel(selectedCam?.subtype) === 'SD' },
                  { act: 'quality_hd', label: 'HD 2K', active: qualityLabel(selectedCam?.subtype) === 'HD 2K' },
                  { act: 'quality_auto', label: 'Auto', active: qualityLabel(selectedCam?.subtype) === 'Auto' },
                ].map((q) => (
                  <button
                    key={q.act}
                    type="button"
                    disabled={!isXiaomiCam}
                    className={`filter-chip ${q.active ? 'active' : ''}`}
                    style={{ padding: '3px 9px', fontSize: '0.73rem' }}
                    onClick={() => onCameraAction(selectedCam.id, q.act)}
                  >
                    {q.label}
                  </button>
                ))}
              </div>
            </div>
            <div className="toggle-row">
              <span className="muted">Alamat IP / Stream</span>
              <span className="mono">{selectedCam?.ip || selectedCam?.rtsp_url || selectedRuntime.source || '-'}</span>
            </div>
            <div className="toggle-row">
              <span className="muted">GPU AI Engine</span>
              <span>{selectedRuntime.gpu_name || 'YOLOv8n'}</span>
            </div>
          </div>
          <div style={{ marginTop: 12, display: 'flex', gap: 8 }}>
            <button
              type="button"
              className="btn btn-yellow-soft"
              style={{ flex: 1 }}
              onClick={() => onCameraAction(selectedCam.id, 'reconnect')}
            >
              Reconnect Kamera
            </button>
            <button type="button" className="btn" onClick={onOpenCamerasTab}>
              + Kelola Grid
            </button>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Snapshot & Rekaman Terbaru</h3>
            <button className="btn" style={{ padding: '5px 11px' }} onClick={onOpenHistoryTab}>
              Lihat Semua
            </button>
          </div>

          {recentRecordings.length > 0 && (
            <div style={{ marginBottom: 10 }}>
              <div className="muted" style={{ fontSize: '0.73rem', fontWeight: 700, marginBottom: 5 }}>
                Video Rekaman Terbaru:
              </div>
              <div className="mini-history-list">
                {recentRecordings.slice(0, 2).map((rec) => (
                  <div key={rec.id} className="mini-history-item" onClick={() => onPreviewRecording(rec)}>
                    <span className="badge badge-rose">MP4 {rec.duration_sec}s</span>
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <div style={{ fontSize: '0.8rem', fontWeight: 700, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {rec.camera_name}
                      </div>
                      <div className="muted" style={{ fontSize: '0.72rem' }}>
                        {formatTime(rec.created_at)}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {recentHistory.length === 0 ? (
            <p className="muted" style={{ margin: 0 }}>
              Belum ada snapshot. Klik Screenshot atau nyalakan Mode Auto-Snapshot.
            </p>
          ) : (
            <div className="mini-history-list">
              {recentHistory.slice(0, 4).map((ev) => (
                <div key={ev.id} className="mini-history-item" onClick={() => onPreviewEvent(ev)}>
                  <img className="mini-thumb" src={ev.snapshot_url} alt={ev.summary} />
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ fontSize: '0.82rem', fontWeight: 700, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                      {ev.summary}
                    </div>
                    <div className="muted" style={{ fontSize: '0.72rem' }}>
                      {ev.camera_name || ev.camera_id} · {formatTime(ev.created_at)}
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
