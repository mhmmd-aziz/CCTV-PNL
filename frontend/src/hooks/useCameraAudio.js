import { useCallback, useEffect, useRef, useState } from 'react'

/**
 * Manages live WebRTC audio via go2rtc (/api/go2rtc/ws):
 * - listenOn: recvonly audio from camera mic -> laptop speaker
 * - talkOn: 2-way "Phone Mode" microphone backchannel -> camera speaker
 * (Siren is pushed 100% server-side from Python -> go2rtc -> CCTV speaker, never touching browser mic or laptop!)
 */
export function useCameraAudio(streamId, { onNotify } = {}) {
  const [listenOn, setListenOn] = useState(false)
  const [talkOn, setTalkOn] = useState(false)
  const [audioState, setAudioState] = useState('idle') // idle | connecting | live | error
  const [audioError, setAudioError] = useState(null)
  const [talkSeconds, setTalkSeconds] = useState(0)
  const [micLevel, setMicLevel] = useState(0)

  const audioElRef = useRef(null)
  const pcRef = useRef(null)
  const wsRef = useRef(null)
  const micStreamRef = useRef(null)
  const audioCtxRef = useRef(null)
  const micMeterRafRef = useRef(null)

  const teardownMedia = useCallback(() => {
    if (micMeterRafRef.current) {
      window.cancelAnimationFrame(micMeterRafRef.current)
      micMeterRafRef.current = null
    }
    if (micStreamRef.current) {
      micStreamRef.current.getTracks().forEach((t) => t.stop())
      micStreamRef.current = null
    }
    if (audioCtxRef.current) {
      try {
        audioCtxRef.current.close()
      } catch {
        // Ignore close error
      }
      audioCtxRef.current = null
    }
    if (pcRef.current) {
      try {
        pcRef.current.close()
      } catch {
        // Ignore
      }
      pcRef.current = null
    }
    if (wsRef.current) {
      try {
        wsRef.current.close()
      } catch {
        // Ignore
      }
      wsRef.current = null
    }
    if (audioElRef.current) {
      audioElRef.current.srcObject = null
    }
    setMicLevel(0)
  }, [])

  useEffect(() => {
    setListenOn(false)
    setTalkOn(false)
    setAudioError(null)
    setAudioState('idle')
    teardownMedia()
  }, [streamId, teardownMedia])

  useEffect(() => {
    if (!talkOn) {
      setTalkSeconds(0)
      return undefined
    }
    const id = window.setInterval(() => setTalkSeconds((s) => s + 1), 1000)
    return () => window.clearInterval(id)
  }, [talkOn])

  useEffect(() => {
    const needSession = Boolean(streamId && (listenOn || talkOn))
    if (!needSession) {
      teardownMedia()
      setAudioState('idle')
      return undefined
    }

    let cancelled = false
    setAudioState('connecting')
    setAudioError(null)

    const startSession = async () => {
      try {
        const pc = new RTCPeerConnection({
          bundlePolicy: 'max-bundle',
          iceServers: [{ urls: ['stun:stun.cloudflare.com:3478', 'stun:stun.l.google.com:19302'] }],
        })
        pcRef.current = pc

        const remoteTracks = []

        if (talkOn) {
          if (!navigator.mediaDevices?.getUserMedia) {
            throw new Error('Browser tidak mengizinkan akses mikrofon (gunakan http://127.0.0.1:8000)')
          }
          const micStream = await navigator.mediaDevices.getUserMedia({
            audio: {
              echoCancellation: true,
              noiseSuppression: true,
              autoGainControl: true,
            },
            video: false,
          })
          if (cancelled) {
            micStream.getTracks().forEach((t) => t.stop())
            return
          }
          micStreamRef.current = micStream
          micStream.getAudioTracks().forEach((track) => {
            pc.addTransceiver(track, { direction: 'sendonly' })
          })

          try {
            const AudioCtx = window.AudioContext || window.webkitAudioContext
            const ctx = new AudioCtx()
            audioCtxRef.current = ctx
            const src = ctx.createMediaStreamSource(micStream)
            const analyser = ctx.createAnalyser()
            analyser.fftSize = 256
            src.connect(analyser)
            const bins = new Uint8Array(analyser.frequencyBinCount)
            const tick = () => {
              if (cancelled) return
              analyser.getByteTimeDomainData(bins)
              let peak = 0
              for (let i = 0; i < bins.length; i += 1) {
                const v = Math.abs(bins[i] - 128) / 128
                if (v > peak) peak = v
              }
              setMicLevel(Math.min(100, Math.round(peak * 220)))
              micMeterRafRef.current = window.requestAnimationFrame(tick)
            }
            tick()
          } catch {
            // Optional audio meter
          }
        }

        if (listenOn || talkOn) {
          const transceiver = pc.addTransceiver('audio', { direction: 'recvonly' })
          if (transceiver?.receiver?.track) {
            remoteTracks.push(transceiver.receiver.track)
          }
        }

        pc.addEventListener('track', (ev) => {
          if (cancelled || !audioElRef.current) return
          const stream = ev.streams?.[0] || new MediaStream([ev.track])
          audioElRef.current.muted = false
          audioElRef.current.volume = 1.0
          audioElRef.current.srcObject = stream
          audioElRef.current.play().catch(() => {})
        })

        if (audioElRef.current && remoteTracks.length > 0) {
          audioElRef.current.muted = false
          audioElRef.current.volume = 1.0
          audioElRef.current.srcObject = new MediaStream(remoteTracks)
          audioElRef.current.play().catch(() => {})
        }

        const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
        const ws = new WebSocket(`${proto}://${window.location.host}/api/go2rtc/ws?src=${encodeURIComponent(streamId)}`)
        wsRef.current = ws

        let remoteDescReady = false
        const pendingCandidates = []

        const addCandSafe = async (candValue) => {
          try {
            await pc.addIceCandidate({ candidate: candValue, sdpMid: '0' })
          } catch {
            try {
              await pc.addIceCandidate({ candidate: candValue, sdpMid: '1' })
            } catch {
              // Ignore invalid candidate mid
            }
          }
        }

        ws.addEventListener('open', async () => {
          if (cancelled) return
          pc.addEventListener('icecandidate', (ev) => {
            if (!ev.candidate || ws.readyState !== WebSocket.OPEN) return
            ws.send(JSON.stringify({ type: 'webrtc/candidate', value: ev.candidate.candidate }))
          })
          const offer = await pc.createOffer()
          await pc.setLocalDescription(offer)
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'webrtc/offer', value: pc.localDescription.sdp }))
          }
        })

        ws.addEventListener('message', async (ev) => {
          if (cancelled) return
          try {
            const msg = JSON.parse(ev.data)
            if (msg.type === 'webrtc/candidate' && msg.value) {
              if (!remoteDescReady) {
                pendingCandidates.push(msg.value)
              } else {
                await addCandSafe(msg.value)
              }
            } else if (msg.type === 'webrtc/answer' && msg.value) {
              await pc.setRemoteDescription({ type: 'answer', sdp: msg.value })
              remoteDescReady = true
              while (pendingCandidates.length > 0) {
                const cand = pendingCandidates.shift()
                await addCandSafe(cand)
              }
              setAudioState('live')
            } else if (msg.type === 'error') {
              const errMsg = msg.value || 'Stream kamera tidak mendukung audio WebRTC'
              setAudioError(errMsg)
              setAudioState('error')
            }
          } catch {
            // Ignore malformed payload
          }
        })

        ws.addEventListener('close', () => {
          if (!cancelled) {
            setAudioState((prev) => (prev === 'error' ? 'error' : 'idle'))
          }
        })

        pc.addEventListener('connectionstatechange', () => {
          if (cancelled) return
          if (pc.connectionState === 'connected') {
            setAudioState('live')
          } else if (pc.connectionState === 'disconnected') {
            setAudioState('connecting')
          } else if (pc.connectionState === 'failed') {
            setAudioError('Koneksi audio WebRTC gagal / perangkat sibuk')
            setAudioState('error')
          }
        })
      } catch (err) {
        if (!cancelled) {
          const msg = err?.message || 'Gagal membuka saluran audio'
          setAudioError(msg)
          setAudioState('error')
          setTalkOn(false)
          onNotify?.(msg)
        }
      }
    }

    startSession()

    return () => {
      cancelled = true
      teardownMedia()
    }
  }, [streamId, listenOn, talkOn, teardownMedia, onNotify])

  const toggleListen = useCallback(() => {
    setListenOn((prev) => !prev)
  }, [])

  const toggleTalk = useCallback(() => {
    setTalkOn((prev) => {
      const next = !prev
      if (next) {
        setListenOn(true)
      }
      return next
    })
  }, [])

  const stopAll = useCallback(() => {
    setTalkOn(false)
    setListenOn(false)
  }, [])

  return {
    audioElRef,
    listenOn,
    talkOn,
    audioState,
    audioError,
    talkSeconds,
    micLevel,
    toggleListen,
    toggleTalk,
    hangUpTalk: () => setTalkOn(false),
    stopAll,
  }
}
