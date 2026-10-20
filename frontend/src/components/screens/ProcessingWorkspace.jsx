import React, { useState, useEffect, useRef } from 'react';

/**
 * ProcessingWorkspace
 * Dedicated Aurora Glass Processing screen featuring:
 * 1. Cinematic Neural footage tunnel (canvas 3D perspective stream).
 * 2. 7-stage pipeline overlay (Ingestion -> Probing -> Whisper -> Highlights -> Rendering -> Thumbnails -> Finalizing).
 * 3. Live detail card (bottom-left) with elapsed time & honest stage detail.
 * 4. Live transcript ticker (bottom-right) streaming Whisper text as available.
 * 5. Found clips tray popping candidates as discovered.
 * 6. Background & Cancel controls.
 */
export default function ProcessingWorkspace({
  activeJobId,
  jobStatus,
  jobError,
  elapsedTimer = '00:00',
  candidatesData = null,
  transcriptSegments = [],
  onCancelJob,
  onRunInBackground,
  onOpenResults,
}) {
  const canvasRef = useRef(null);

  const PIPELINE_STAGES = [
    { key: 'downloading', step: 1, label: 'Ingestion', detail: 'Downloading and importing media source container' },
    { key: 'validating', step: 2, label: 'Probing', detail: 'FFprobe container inspection and audio stream check' },
    { key: 'transcribing', step: 3, label: 'Whisper', detail: 'faster-whisper token and speech timestamp extraction' },
    { key: 'selecting', step: 4, label: 'Highlights', detail: 'Deterministic scoring: hooks, density & pauses' },
    { key: 'rendering', step: 5, label: 'Rendering', detail: 'FFmpeg portrait crop, safe styling & ASS subtitles' },
    { key: 'generating_thumbnails', step: 6, label: 'Thumbnails', detail: 'Keyframe extraction at peak energy' },
    { key: 'finalizing', step: 7, label: 'Finalizing', detail: 'Persisting project assets to SQLite catalog' },
  ];

  const getStageIndex = (status) => {
    if (status === 'downloading' || status === 'queued') return 0;
    if (status === 'validating') return 1;
    if (status === 'transcribing' || status === 'recovering' || status === 'retrying') return 2;
    if (status === 'selecting') return 3;
    if (status === 'rendering') return 4;
    if (status === 'generating_thumbnails') return 5;
    if (status === 'finalizing') return 6;
    if (status === 'completed') return 7;
    return -1;
  };

  const currentStageIdx = getStageIndex(jobStatus?.status);
  const isCompleted = jobStatus?.status === 'completed';
  const isFailed = jobStatus?.status === 'failed' || Boolean(jobError);

  // Neural Footage Tunnel 3D Canvas
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    let animId;
    let frame = 0;

    const resize = () => {
      canvas.width = canvas.parentElement?.clientWidth || 800;
      canvas.height = canvas.parentElement?.clientHeight || 500;
    };
    resize();
    window.addEventListener('resize', resize);

    // Tunnel frame rectangles
    const numPlanes = 16;
    const planes = [];
    for (let i = 0; i < numPlanes; i++) {
      planes.push({
        z: (i / numPlanes) * 1000,
        speed: 1.8 + Math.random() * 0.4,
      });
    }

    const render = () => {
      frame++;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const cx = canvas.width / 2;
      const cy = canvas.height / 2;

      // Draw subtle perspective grid floor
      ctx.strokeStyle = 'rgba(61, 224, 255, 0.05)';
      ctx.lineWidth = 1;
      for (let x = -canvas.width; x < canvas.width * 2; x += 60) {
        ctx.beginPath();
        ctx.moveTo(cx, cy + 40);
        ctx.lineTo(x, canvas.height);
        ctx.stroke();
      }

      // Draw streaming tunnel frame planes
      planes.forEach((plane) => {
        plane.z -= (isCompleted ? 0.8 : 3.2);
        if (plane.z <= 20) {
          plane.z = 1000;
        }

        const scale = 300 / (plane.z + 100);
        const w = 320 * scale;
        const h = 180 * scale;
        const x = cx - w / 2;
        const y = cy - h / 2;

        const alpha = Math.min(0.28, Math.max(0.02, (1000 - plane.z) / 1000 * 0.35));
        ctx.strokeStyle = `rgba(61, 224, 255, ${alpha})`;
        ctx.lineWidth = Math.max(0.75, 2 * scale);
        ctx.strokeRect(x, y, w, h);

        // Frame corner ticks
        ctx.strokeStyle = `rgba(139, 124, 255, ${alpha * 1.5})`;
        const tick = 12 * scale;
        ctx.beginPath();
        ctx.moveTo(x, y + tick); ctx.lineTo(x, y); ctx.lineTo(x + tick, y);
        ctx.moveTo(x + w - tick, y); ctx.lineTo(x + w, y); ctx.lineTo(x + w, y + tick);
        ctx.moveTo(x + w, y + h - tick); ctx.lineTo(x + w, y + h); ctx.lineTo(x + w - tick, y + h);
        ctx.moveTo(x + tick, y + h); ctx.lineTo(x, y + h); ctx.lineTo(x, y + h - tick);
        ctx.stroke();
      });

      // Waveform ribbon running through center
      ctx.beginPath();
      ctx.strokeStyle = isCompleted ? 'rgba(77, 240, 176, 0.5)' : 'rgba(61, 224, 255, 0.5)';
      ctx.lineWidth = 2;
      for (let lx = 0; lx < canvas.width; lx += 8) {
        const distFromCenter = Math.abs(lx - cx) / cx;
        const amp = (1 - distFromCenter) * 22;
        const ly = cy + Math.sin(lx * 0.04 + frame * 0.08) * amp;
        if (lx === 0) ctx.moveTo(lx, ly);
        else ctx.lineTo(lx, ly);
      }
      ctx.stroke();

      animId = requestAnimationFrame(render);
    };

    render();

    return () => {
      cancelAnimationFrame(animId);
      window.removeEventListener('resize', resize);
    };
  }, [isCompleted]);

  const candidatesList = candidatesData?.candidates || [];
  const currentStageInfo = PIPELINE_STAGES[currentStageIdx] || PIPELINE_STAGES[0];

  return (
    <div
      style={{
        flex: 1,
        display: 'flex',
        flexDirection: 'column',
        position: 'relative',
        overflow: 'hidden',
        height: '100%',
        backgroundColor: '#07080C',
      }}
    >
      {/* 3D Footage Tunnel Canvas */}
      <canvas
        ref={canvasRef}
        style={{
          position: 'absolute',
          inset: 0,
          width: '100%',
          height: '100%',
          zIndex: 1,
          pointerEvents: 'none',
        }}
      />

      {/* Top Controls & Status Bar */}
      <div
        style={{
          position: 'relative',
          zIndex: 10,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '24px 32px 12px',
        }}
      >
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <span
              className="material-symbols-outlined"
              style={{
                fontSize: '24px',
                color: isFailed ? 'var(--ag-coral)' : isCompleted ? 'var(--ag-mint)' : 'var(--ag-cyan)',
                animation: isCompleted || isFailed ? 'none' : 'spin 4s linear infinite',
              }}
            >
              {isFailed ? 'error' : isCompleted ? 'check_circle' : 'neurology'}
            </span>
            <h1
              style={{
                fontFamily: "var(--ag-font-display)",
                fontSize: '22px',
                fontWeight: 700,
                color: 'var(--ag-text-primary)',
                letterSpacing: '-0.02em',
                margin: 0,
              }}
            >
              {isCompleted ? 'AI Pipeline Finished' : isFailed ? 'Processing Pipeline Alert' : 'Neural Pipeline Active'}
            </h1>
          </div>
          <p style={{ margin: '4px 0 0 0', fontSize: '13px', color: 'var(--ag-text-secondary)' }}>
            Job ID: <code style={{ fontFamily: "var(--ag-font-mono)", color: 'var(--ag-cyan)' }}>{activeJobId || 'Pending'}</code>
          </p>
        </div>

        {/* Action Controls */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
          {isCompleted ? (
            <button
              type="button"
              className="aurora-btn-primary"
              onClick={onOpenResults}
            >
              <span>View Results</span>
              <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>arrow_forward</span>
            </button>
          ) : (
            <>
              <button
                type="button"
                className="aurora-btn-ghost"
                onClick={onRunInBackground}
                title="Keep processing in background while navigating the studio"
              >
                <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>open_in_new</span>
                <span>Run in Background</span>
              </button>

              <button
                type="button"
                className="aurora-btn-ghost"
                onClick={onCancelJob}
                style={{
                  color: 'var(--ag-coral)',
                  borderColor: 'rgba(255, 107, 122, 0.3)',
                }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>cancel</span>
                <span>Cancel</span>
              </button>
            </>
          )}
        </div>
      </div>

      {/* Horizontal 7-Stage Pipeline Tracker */}
      <div
        style={{
          position: 'relative',
          zIndex: 10,
          padding: '16px 32px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          maxWidth: '1200px',
          width: '100%',
          margin: '0 auto',
          boxSizing: 'border-box',
        }}
      >
        {PIPELINE_STAGES.map((st, idx) => {
          const isPast = currentStageIdx > idx || isCompleted;
          const isCurrent = currentStageIdx === idx && !isCompleted && !isFailed;
          const isFailStage = isFailed && currentStageIdx === idx;

          return (
            <React.Fragment key={st.key}>
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  gap: '8px',
                  minWidth: '80px',
                }}
              >
                <div
                  style={{
                    width: '38px',
                    height: '38px',
                    borderRadius: '50%',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    backgroundColor: isPast
                      ? 'rgba(77, 240, 176, 0.15)'
                      : isCurrent
                      ? 'rgba(61, 224, 255, 0.2)'
                      : isFailStage
                      ? 'rgba(255, 107, 122, 0.2)'
                      : 'rgba(22, 25, 35, 0.7)',
                    border: `1.5px solid ${
                      isPast
                        ? 'var(--ag-mint)'
                        : isCurrent
                        ? 'var(--ag-cyan)'
                        : isFailStage
                        ? 'var(--ag-coral)'
                        : 'rgba(255, 255, 255, 0.1)'
                    }`,
                    boxShadow: isCurrent
                      ? '0 0 16px var(--ag-cyan)'
                      : isPast
                      ? '0 0 10px rgba(77, 240, 176, 0.4)'
                      : 'none',
                    color: isPast
                      ? 'var(--ag-mint)'
                      : isCurrent
                      ? 'var(--ag-cyan)'
                      : isFailStage
                      ? 'var(--ag-coral)'
                      : 'var(--ag-text-muted)',
                    transition: 'all 0.3s cubic-bezier(0.2, 0.8, 0.2, 1)',
                  }}
                >
                  {isPast ? (
                    <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>check</span>
                  ) : isFailStage ? (
                    <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>close</span>
                  ) : (
                    <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '13px', fontWeight: 600 }}>
                      {st.step}
                    </span>
                  )}
                </div>

                <span
                  style={{
                    fontFamily: "var(--ag-font-ui)",
                    fontSize: '12px',
                    fontWeight: isCurrent ? 600 : 500,
                    color: isCurrent
                      ? 'var(--ag-text-primary)'
                      : isPast
                      ? 'var(--ag-mint)'
                      : 'var(--ag-text-muted)',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {st.label}
                </span>
              </div>

              {/* Connecting line between stages */}
              {idx < PIPELINE_STAGES.length - 1 && (
                <div
                  style={{
                    flex: 1,
                    height: '2px',
                    margin: '0 8px 24px',
                    backgroundColor: isPast
                      ? 'var(--ag-mint)'
                      : isCurrent
                      ? 'var(--ag-cyan)'
                      : 'rgba(255, 255, 255, 0.08)',
                    boxShadow: isPast || isCurrent ? '0 0 8px currentColor' : 'none',
                    transition: 'background-color 0.4s ease',
                  }}
                />
              )}
            </React.Fragment>
          );
        })}
      </div>

      {/* Center Spacer / Footage Focus */}
      <div style={{ flex: 1 }} />

      {/* Bottom Overlays: Live Detail Card (Left) & Found Clips / Ticker (Right) */}
      <div
        style={{
          position: 'relative',
          zIndex: 10,
          display: 'grid',
          gridTemplateColumns: 'minmax(320px, 440px) 1fr',
          gap: '20px',
          padding: '24px 32px 32px',
          alignItems: 'end',
        }}
      >
        {/* Live Detail Card (Bottom Left) */}
        <div
          className="aurora-panel"
          style={{
            padding: '20px 24px',
            borderRadius: '20px',
            display: 'flex',
            flexDirection: 'column',
            gap: '12px',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <span
              style={{
                fontFamily: "var(--ag-font-mono)",
                fontSize: '11px',
                textTransform: 'uppercase',
                letterSpacing: '0.06em',
                color: isCompleted ? 'var(--ag-mint)' : 'var(--ag-cyan)',
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
              }}
            >
              <i
                style={{
                  width: '6px',
                  height: '6px',
                  borderRadius: '50%',
                  background: 'currentColor',
                }}
              />
              {isCompleted ? 'Pipeline Complete' : isFailed ? 'Failed' : `Stage ${currentStageIdx + 1} of 7`}
            </span>
            <span
              style={{
                fontFamily: "var(--ag-font-mono)",
                fontSize: '13px',
                color: 'var(--ag-text-primary)',
              }}
            >
              ⏱ {elapsedTimer}
            </span>
          </div>

          <div>
            <div style={{ fontSize: '16px', fontWeight: 600, color: '#F4F5F9' }}>
              {currentStageInfo.label}
            </div>
            <div style={{ fontSize: '13px', color: '#9AA0B4', marginTop: '4px', lineHeight: 1.4 }}>
              {jobError ? jobError : currentStageInfo.detail}
            </div>
          </div>
        </div>

        {/* Bottom Right: Found Clips Tray & Live Transcript Ticker */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
          {/* Found Clips Tray */}
          {candidatesList.length > 0 && (
            <div
              className="aurora-panel"
              style={{
                padding: '12px 18px',
                borderRadius: '16px',
                display: 'flex',
                alignItems: 'center',
                gap: '12px',
                overflowX: 'auto',
              }}
            >
              <span
                style={{
                  fontSize: '12px',
                  fontWeight: 600,
                  color: 'var(--ag-amber)',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                  whiteSpace: 'nowrap',
                }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>star</span>
                Found ({candidatesList.length}):
              </span>
              {candidatesList.map((cand, i) => (
                <div
                  key={cand.candidate_id || i}
                  style={{
                    padding: '4px 10px',
                    borderRadius: '8px',
                    backgroundColor: 'rgba(255, 255, 255, 0.06)',
                    border: '1px solid rgba(255, 255, 255, 0.1)',
                    fontSize: '12px',
                    fontFamily: "var(--ag-font-mono)",
                    color: 'var(--ag-text-primary)',
                    whiteSpace: 'nowrap',
                  }}
                >
                  Clip #{i + 1} ({cand.duration_seconds ? `${cand.duration_seconds.toFixed(0)}s` : '30s'})
                </div>
              ))}
            </div>
          )}

          {/* Live Transcript Ticker */}
          {transcriptSegments && transcriptSegments.length > 0 && (
            <div
              className="aurora-panel"
              style={{
                padding: '12px 18px',
                borderRadius: '16px',
                display: 'flex',
                alignItems: 'center',
                gap: '12px',
              }}
            >
              <span
                className="material-symbols-outlined"
                style={{ color: 'var(--ag-cyan)', fontSize: '18px' }}
              >
                mic
              </span>
              <div
                style={{
                  flex: 1,
                  fontFamily: "var(--ag-font-ui)",
                  fontSize: '13px',
                  color: 'var(--ag-text-secondary)',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                &ldquo;{transcriptSegments[transcriptSegments.length - 1]?.text || 'Transcribing speech cadence...'}&rdquo;
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
