import React, { useState } from 'react';

const RATIO_DEFS = [
  { key: '9:16', name: 'Vertical 9:16', res: '1080 × 1920', where: 'Reels, Shorts, TikTok', gw: 15, gh: 26 },
  { key: '1:1', name: 'Square 1:1', res: '1080 × 1080', where: 'Feed & Carousel', gw: 22, gh: 22 },
  { key: '16:9', name: 'Wide 16:9', res: '1920 × 1080', where: 'YouTube & Desktop', gw: 26, gh: 15 },
];

const FPS_DEFS = [
  { val: '24', label: '24 fps' },
  { val: '30', label: '30 fps' },
  { val: '60', label: '60 fps' },
];

const QUALITY_DEFS = [
  { key: 'draft', name: 'Draft', spec: 'CRF 28 • Faster encode', size: '~12 MB' },
  { key: 'std', name: 'Standard', spec: 'CRF 23 • Recommended', size: '~24 MB' },
  { key: 'prod', name: 'Master', spec: 'CRF 18 • Studio fidelity', size: '~48 MB' },
];

export default function ExportSettingsWorkspace({
  activeProject,
  hardwareInfo,
  storageStats,
  renderHistory = [],
  activeRender = null,
  onStartRender,
  isRendering,
  onCancelRender,
  onRetryRender,
  onDownloadRender,
  onOpenStorageFolder,
  onOpenStorageCleanup,
  onRefreshHardware,
}) {
  const [ratio, setRatio] = useState('9:16');
  const [fps, setFps] = useState('30');
  const [quality, setQuality] = useState('prod');
  const [fallback, setFallback] = useState(true);
  const [burn, setBurn] = useState(true);
  const [srt, setSrt] = useState(true);
  const [filename, setFilename] = useState(() => `${activeProject?.name || 'clip'}_export_${Date.now().toString().slice(-4)}`);

  const isCuda = Boolean(hardwareInfo?.cuda_available);
  const encoderName = isCuda ? 'h264_nvenc (NVIDIA NVENC)' : 'libx264 (CPU safe mode)';

  const formatBytes = (bytes) => {
    if (!bytes) return '0 MB';
    const mb = bytes / (1024 * 1024);
    if (mb > 1024) return `${(mb / 1024).toFixed(2)} GB`;
    return `${mb.toFixed(1)} MB`;
  };

  const selectedRatioDef = RATIO_DEFS.find((r) => r.key === ratio) || RATIO_DEFS[0];
  const selectedQualityDef = QUALITY_DEFS.find((q) => q.key === quality) || QUALITY_DEFS[1];

  const handleLaunch = () => {
    if (onStartRender) {
      onStartRender({
        filename,
        aspectRatio: ratio,
        fps,
        quality: quality === 'prod' ? 'high' : quality === 'std' ? 'balanced' : 'light',
        encoder: isCuda ? 'nvenc' : 'cpu',
        cpuFallback: fallback,
        burnCaptions: burn,
        exportSrt: srt,
      });
    }
  };

  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: '28px',
        width: '100%',
        paddingBottom: '40px',
      }}
    >
      {/* Page Header */}
      <div>
        <h1
          style={{
            margin: 0,
            fontFamily: "var(--ag-font-display)",
            fontSize: '28px',
            fontWeight: 700,
            letterSpacing: '-0.02em',
            color: 'var(--ag-text-primary)',
          }}
        >
          Export Center
        </h1>
        <p style={{ margin: '4px 0 0', fontSize: '14px', color: 'var(--ag-text-secondary)' }}>
          Configure render quality, resolution, and hardware encoder acceleration.
        </p>
      </div>

      {/* Main 2-Column Grid: Choices (Left) & Boarding Pass Summary / Core (Right) */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'minmax(0, 1.15fr) minmax(360px, 0.85fr)',
          gap: '24px',
          alignItems: 'start',
        }}
      >
        {/* =========================================================================
            LEFT COLUMN: Export Choices
            ========================================================================= */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
          {/* Format & Aspect Ratio Cards */}
          <div className="aurora-panel" style={{ padding: '22px 24px', display: 'flex', flexDirection: 'column', gap: '14px' }}>
            <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '11px', textTransform: 'uppercase', color: 'var(--ag-violet)', letterSpacing: '0.06em' }}>
              Format &amp; Composition
            </span>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '12px' }}>
              {RATIO_DEFS.map((r) => (
                <button
                  key={r.key}
                  type="button"
                  onClick={() => setRatio(r.key)}
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    gap: '8px',
                    padding: '16px 12px',
                    borderRadius: '16px',
                    backgroundColor: ratio === r.key ? 'rgba(139, 124, 255, 0.14)' : 'rgba(255, 255, 255, 0.03)',
                    border: `1.5px solid ${ratio === r.key ? 'var(--ag-violet)' : 'rgba(255, 255, 255, 0.08)'}`,
                    color: ratio === r.key ? '#F4F5F9' : '#9AA0B4',
                    cursor: 'pointer',
                    textAlign: 'center',
                  }}
                >
                  <div
                    style={{
                      width: `${r.gw * 1.5}px`,
                      height: `${r.gh * 1.5}px`,
                      borderRadius: '4px',
                      border: `2px solid ${ratio === r.key ? 'var(--ag-violet)' : 'rgba(255, 255, 255, 0.3)'}`,
                      backgroundColor: ratio === r.key ? 'rgba(139, 124, 255, 0.2)' : 'transparent',
                    }}
                  />
                  <div style={{ fontSize: '13px', fontWeight: 600 }}>{r.name}</div>
                  <div style={{ fontSize: '11px', color: '#62687F' }}>{r.res}</div>
                </button>
              ))}
            </div>
          </div>

          {/* Frame Rate & Quality Slider */}
          <div className="aurora-panel" style={{ padding: '22px 24px', display: 'flex', flexDirection: 'column', gap: '16px' }}>
            <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '11px', textTransform: 'uppercase', color: 'var(--ag-cyan)', letterSpacing: '0.06em' }}>
              Frame Rate &amp; Quality Preset
            </span>

            {/* Framerate Selection */}
            <div>
              <div style={{ fontSize: '12px', color: '#9AA0B4', marginBottom: '6px' }}>Target Frame Rate</div>
              <div style={{ display: 'flex', gap: '8px' }}>
                {FPS_DEFS.map((f) => (
                  <button
                    key={f.val}
                    type="button"
                    onClick={() => setFps(f.val)}
                    style={{
                      flex: 1,
                      height: '36px',
                      borderRadius: '10px',
                      backgroundColor: fps === f.val ? 'rgba(61, 224, 255, 0.16)' : 'rgba(255, 255, 255, 0.03)',
                      border: `1px solid ${fps === f.val ? 'var(--ag-cyan)' : 'rgba(255, 255, 255, 0.08)'}`,
                      color: fps === f.val ? '#F4F5F9' : '#9AA0B4',
                      fontFamily: "var(--ag-font-mono)",
                      fontSize: '13px',
                      fontWeight: 600,
                      cursor: 'pointer',
                    }}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Quality Presets */}
            <div>
              <div style={{ fontSize: '12px', color: '#9AA0B4', marginBottom: '6px' }}>Encoding Profile</div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '8px' }}>
                {QUALITY_DEFS.map((q) => (
                  <button
                    key={q.key}
                    type="button"
                    onClick={() => setQuality(q.key)}
                    style={{
                      padding: '12px 14px',
                      borderRadius: '12px',
                      backgroundColor: quality === q.key ? 'rgba(139, 124, 255, 0.16)' : 'rgba(255, 255, 255, 0.03)',
                      border: `1px solid ${quality === q.key ? 'var(--ag-violet)' : 'rgba(255, 255, 255, 0.08)'}`,
                      color: quality === q.key ? '#F4F5F9' : '#9AA0B4',
                      cursor: 'pointer',
                      textAlign: 'left',
                    }}
                  >
                    <div style={{ fontSize: '13px', fontWeight: 600 }}>{q.name}</div>
                    <div style={{ fontSize: '11px', color: '#62687F', marginTop: '2px' }}>{q.spec}</div>
                    <div style={{ fontSize: '10px', fontFamily: "var(--ag-font-mono)", color: 'var(--ag-cyan)', marginTop: '4px' }}>
                      {q.size}
                    </div>
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Hardware & Subtitles Toggles */}
          <div className="aurora-panel" style={{ padding: '22px 24px', display: 'flex', flexDirection: 'column', gap: '14px' }}>
            <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '11px', textTransform: 'uppercase', color: 'var(--ag-mint)', letterSpacing: '0.06em' }}>
              Encoder &amp; Subtitle Options
            </span>

            {/* Hardware Acceleration Status */}
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                padding: '12px 16px',
                borderRadius: '12px',
                backgroundColor: isCuda ? 'rgba(77, 240, 176, 0.08)' : 'rgba(255, 200, 107, 0.08)',
                border: `1px solid ${isCuda ? 'rgba(77, 240, 176, 0.25)' : 'rgba(255, 200, 107, 0.25)'}`,
              }}
            >
              <div>
                <div style={{ fontSize: '13px', fontWeight: 600, color: '#F4F5F9' }}>
                  {isCuda ? 'GPU Acceleration Enabled' : 'CPU Software Mode'}
                </div>
                <div style={{ fontSize: '11px', color: '#9AA0B4' }}>{encoderName}</div>
              </div>
              <span
                style={{
                  fontFamily: "var(--ag-font-mono)",
                  fontSize: '11px',
                  color: isCuda ? 'var(--ag-mint)' : 'var(--ag-amber)',
                }}
              >
                {isCuda ? 'NVENC Active' : 'CPU libx264'}
              </span>
            </div>

            {/* Subtitle Toggles */}
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px' }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '12px 14px', borderRadius: '12px', background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.06)' }}>
                <div>
                  <div style={{ fontSize: '13px', fontWeight: 600, color: '#F4F5F9' }}>Burn Subtitles</div>
                  <div style={{ fontSize: '11px', color: '#62687F' }}>Render into video</div>
                </div>
                <button type="button" className={`sw ${burn ? 'on' : ''}`} onClick={() => setBurn(!burn)}>
                  <i />
                </button>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '12px 14px', borderRadius: '12px', background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.06)' }}>
                <div>
                  <div style={{ fontSize: '13px', fontWeight: 600, color: '#F4F5F9' }}>Save .SRT</div>
                  <div style={{ fontSize: '11px', color: '#62687F' }}>Separate subtitle</div>
                </div>
                <button type="button" className={`sw ${srt ? 'on' : ''}`} onClick={() => setSrt(!srt)}>
                  <i />
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* =========================================================================
            RIGHT COLUMN: Boarding-Pass Summary Ticket & Render Engine Core
            ========================================================================= */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
          {/* Glass Boarding-Pass Ticket */}
          <div
            className="aurora-panel"
            style={{
              borderRadius: '24px',
              padding: '24px',
              display: 'flex',
              flexDirection: 'column',
              gap: '16px',
              position: 'relative',
              background: 'linear-gradient(135deg, rgba(22, 25, 35, 0.8) 0%, rgba(14, 16, 22, 0.95) 100%)',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '11px', textTransform: 'uppercase', color: 'var(--ag-violet)', letterSpacing: '0.08em' }}>
                Export Manifest Ticket
              </span>
              <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '10px', color: '#62687F' }}>
                PASS #701
              </span>
            </div>

            {/* Editable Filename */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
              <label style={{ fontSize: '11px', color: '#9AA0B4' }}>Output Filename:</label>
              <input
                type="text"
                value={filename}
                onChange={(e) => setFilename(e.target.value)}
                style={{
                  height: '38px',
                  padding: '0 12px',
                  borderRadius: '10px',
                  background: 'rgba(7, 8, 12, 0.7)',
                  border: '1px solid rgba(255, 255, 255, 0.1)',
                  color: '#F4F5F9',
                  fontFamily: "var(--ag-font-mono)",
                  fontSize: '13px',
                }}
              />
            </div>

            {/* Ticket Manifest Grid */}
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: '1fr 1fr',
                gap: '12px',
                padding: '14px',
                borderRadius: '14px',
                backgroundColor: 'rgba(7, 8, 12, 0.5)',
                border: '1px solid rgba(255, 255, 255, 0.06)',
              }}
            >
              <div>
                <div style={{ fontSize: '10px', color: '#62687F', textTransform: 'uppercase' }}>Resolution</div>
                <div style={{ fontSize: '13px', fontWeight: 600, color: '#F4F5F9' }}>{selectedRatioDef.res}</div>
              </div>
              <div>
                <div style={{ fontSize: '10px', color: '#62687F', textTransform: 'uppercase' }}>Framerate</div>
                <div style={{ fontSize: '13px', fontWeight: 600, color: '#F4F5F9' }}>{fps} FPS</div>
              </div>
              <div>
                <div style={{ fontSize: '10px', color: '#62687F', textTransform: 'uppercase' }}>Profile</div>
                <div style={{ fontSize: '13px', fontWeight: 600, color: 'var(--ag-violet)' }}>{selectedQualityDef.name}</div>
              </div>
              <div>
                <div style={{ fontSize: '10px', color: '#62687F', textTransform: 'uppercase' }}>Subtitles</div>
                <div style={{ fontSize: '13px', fontWeight: 600, color: burn ? 'var(--ag-mint)' : '#9AA0B4' }}>
                  {burn ? 'Burned' : 'Clean'}
                </div>
              </div>
            </div>

            {/* 3D Render Engine Core with Orbiting Rings */}
            <div
              style={{
                width: '100%',
                height: '140px',
                borderRadius: '16px',
                backgroundColor: '#07080C',
                border: '1px solid rgba(255, 255, 255, 0.08)',
                position: 'relative',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                overflow: 'hidden',
              }}
            >
              {/* Outer Orbiting Ring */}
              <div
                style={{
                  position: 'absolute',
                  width: '90px',
                  height: '90px',
                  borderRadius: '50%',
                  border: '1.5px dashed var(--ag-cyan)',
                  animation: isRendering ? 'spin 3s linear infinite' : 'spin 18s linear infinite',
                  opacity: 0.6,
                }}
              />

              {/* Inner Glowing Core */}
              <div
                style={{
                  width: '44px',
                  height: '44px',
                  borderRadius: '50%',
                  background: 'var(--ag-gradient-aurora)',
                  boxShadow: isRendering
                    ? '0 0 32px var(--ag-cyan), 0 0 16px var(--ag-violet)'
                    : 'var(--ag-glow-aurora)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  animation: isRendering ? 'pulse 1s infinite alternate' : 'none',
                }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: '20px', color: '#07080C' }}>
                  {isRendering ? 'sync' : 'bolt'}
                </span>
              </div>
            </div>

            {/* Render Launch / Cancel Button */}
            <button
              type="button"
              className="aurora-btn-primary"
              onClick={handleLaunch}
              disabled={isRendering}
              style={{ height: '46px', fontSize: '14px' }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>
                {isRendering ? 'sync' : 'rocket_launch'}
              </span>
              <span>{isRendering ? 'Rendering Export...' : 'Start Master Render'}</span>
            </button>
          </div>
        </div>
      </div>

      {/* Export History Section */}
      <div className="aurora-panel" style={{ padding: '24px', borderRadius: '24px' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '16px' }}>
          <div>
            <h2 style={{ margin: 0, fontFamily: "var(--ag-font-display)", fontSize: '18px', color: '#F4F5F9' }}>
              Export History &amp; Completed Clips
            </h2>
            <span style={{ fontSize: '12px', color: 'var(--ag-text-muted)' }}>
              {renderHistory.length} exports recorded
            </span>
          </div>

          <button
            type="button"
            className="aurora-btn-ghost"
            onClick={onOpenStorageFolder}
            style={{ height: '34px', fontSize: '12px' }}
          >
            <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>folder_open</span>
            <span>Open in Explorer</span>
          </button>
        </div>

        {renderHistory && renderHistory.length > 0 ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            {renderHistory.map((item, idx) => (
              <div
                key={item.render_id || idx}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  padding: '12px 16px',
                  borderRadius: '14px',
                  backgroundColor: 'rgba(255, 255, 255, 0.02)',
                  border: '1px solid rgba(255, 255, 255, 0.06)',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
                  <span className="material-symbols-outlined" style={{ color: 'var(--ag-mint)', fontSize: '22px' }}>
                    check_circle
                  </span>
                  <div>
                    <div style={{ fontSize: '13px', fontWeight: 600, color: '#F4F5F9' }}>
                      {item.filename || `Export_${item.render_id || idx + 1}.mp4`}
                    </div>
                    <div style={{ fontSize: '11px', color: 'var(--ag-text-muted)', marginTop: '2px' }}>
                      {item.aspect_ratio || '9:16'} • {item.quality || 'Master'} • {formatBytes(item.file_size)}
                    </div>
                  </div>
                </div>

                <div style={{ display: 'flex', gap: '8px' }}>
                  {onDownloadRender && (
                    <button
                      type="button"
                      className="aurora-btn-ghost"
                      onClick={() => onDownloadRender(item.render_id)}
                      style={{ height: '30px', padding: '0 10px', fontSize: '11px' }}
                    >
                      Download
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div style={{ textAlign: 'center', padding: '30px 20px', color: 'var(--ag-text-muted)', fontSize: '13px' }}>
            No exports completed yet. Use the Render button above to start your first master export.
          </div>
        )}
      </div>
    </div>
  );
}
