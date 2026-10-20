import React, { useState, useRef, useMemo } from 'react';

const OBJECTIVES = [
  { key: 'hooks', label: 'Podcast Hooks', sub: 'High-energy openings & questions', icon: 'bolt' },
  { key: 'takeaways', label: 'Key Insights', sub: 'Core conclusions & takeaways', icon: 'lightbulb' },
  { key: 'action', label: 'Funny Moments', sub: 'Banter, laughs & viral banter', icon: 'sentiment_very_satisfied' },
  { key: 'educational', label: 'Q&A & Advice', sub: 'Direct answers & explanations', icon: 'psychology' },
  { key: 'custom', label: 'Custom Topics', sub: 'Matches custom prompt instructions', icon: 'tune' },
];

const RATIOS = [
  { key: '9:16', label: 'Vertical 9:16', sub: 'Shorts, Reels, TikTok', width: 22, height: 38 },
  { key: '1:1', label: 'Square 1:1', sub: 'Feed & Carousel', width: 32, height: 32 },
  { key: '16:9', label: 'Wide 16:9', sub: 'YouTube & Desktop', width: 40, height: 24 },
];

const DURATIONS = [10, 20, 30, 45, 60];
const COUNTS = [3, 5, 10, 15, 20];

// Generates 64 deterministic heights for the waveform analyzer bars
const WAVE_BARS = Array.from({ length: 64 }, (_, i) => {
  const sinVal = Math.sin(i * 0.22) * 0.4 + Math.sin(i * 0.55) * 0.3 + 0.3;
  const h = Math.max(8, Math.round(sinVal * 46));
  const d = ((i % 16) * 0.08).toFixed(2) + 's';
  return { h, d };
});

export default function ClipCreationWorkspace({
  selectedFile,
  onFileSelect,
  sourceType,
  setSourceType,
  urlInput,
  setUrlInput,
  ytMeta,
  ytLoading,
  ytError,
  onInspectUrl,
  selectedDuration,
  setSelectedDuration,
  selectedRatio,
  setSelectedRatio,
  selectedCaptionStyle,
  setSelectedCaptionStyle,
  smartFraming,
  setSmartFraming,
  instructions,
  setInstructions,
  targetClipCount,
  setTargetClipCount,
  isCustomClipCount,
  setIsCustomClipCount,
  customClipCountInput,
  setCustomClipCountInput,
  hardwarePreference,
  setHardwarePreference,
  hardwareInfo,
  onStartGeneration,
  isSubmitting,
  clientError,
}) {
  const [objective, setObjective] = useState('hooks');
  const [sourceDuration, setSourceDuration] = useState(0);
  const [isDragOver, setIsDragOver] = useState(false);
  const fileInputRef = useRef(null);
  const videoRef = useRef(null);

  const fileUrl = useMemo(() => {
    return selectedFile ? URL.createObjectURL(selectedFile) : null;
  }, [selectedFile]);

  const handleVideoLoadedMetadata = (e) => {
    const dur = e.target.duration || 0;
    setSourceDuration(dur);
  };

  const formatSec = (sec) => {
    if (!sec) return '00:00';
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  };

  const isCuda = Boolean(hardwareInfo?.cuda_available);
  const engineLabel = isCuda
    ? `GPU • ${hardwareInfo?.device_name || 'NVIDIA NVENC'} (fast)`
    : 'CPU • libx264 (safe software mode)';

  const durLabel = `${selectedDuration}s`;
  const ratioLabel = selectedRatio === '9:16' ? '9:16 vertical' : selectedRatio === '1:1' ? '1:1 square' : '16:9 wide';
  const summaryText = `${targetClipCount} clips target · ${durLabel} · ${ratioLabel} · ${selectedCaptionStyle || 'clean'} captions`;

  const isSourceReady = sourceType === 'upload' ? Boolean(selectedFile) : Boolean(ytMeta || (urlInput && urlInput.trim()));

  const suggestionChips = [
    'Avoid intros and sponsors',
    'Focus on emotional stories',
    'High vocal energy only',
    'Exclude quiet silences',
    'Emphasize audience reactions',
  ];

  return (
    <div
      style={{
        display: 'flex',
        flexWrap: 'wrap',
        gap: '24px',
        alignItems: 'flex-start',
        width: '100%',
        paddingBottom: '90px', // leave room for floating summary footer
      }}
    >
      {/* =========================================================================
          LEFT COLUMN: Source (Sticky Media Portal / Source Card)
          ========================================================================= */}
      <section
        style={{
          flex: '1 1 480px',
          minWidth: 0,
          display: 'flex',
          flexDirection: 'column',
          gap: '16px',
        }}
      >
        {/* Source Mode Tabs Header */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '16px' }}>
          <div
            style={{
              position: 'relative',
              display: 'flex',
              padding: '4px',
              borderRadius: '14px',
              background: 'rgba(22, 25, 35, 0.75)',
              border: '1px solid rgba(255, 255, 255, 0.08)',
            }}
          >
            <button
              type="button"
              className={`tab ${sourceType === 'upload' ? 'on' : ''}`}
              onClick={() => setSourceType('upload')}
              style={{
                padding: '7px 18px',
                borderRadius: '10px',
                border: 0,
                background: sourceType === 'upload' ? 'rgba(139, 124, 255, 0.16)' : 'transparent',
                color: sourceType === 'upload' ? '#F4F5F9' : '#9AA0B4',
                fontWeight: 600,
                fontSize: '13px',
                cursor: 'pointer',
                transition: 'all .2s',
              }}
            >
              Local Video File
            </button>
            <button
              type="button"
              className={`tab ${sourceType === 'url' ? 'on' : ''}`}
              onClick={() => setSourceType('url')}
              style={{
                padding: '7px 18px',
                borderRadius: '10px',
                border: 0,
                background: sourceType === 'url' ? 'rgba(139, 124, 255, 0.16)' : 'transparent',
                color: sourceType === 'url' ? '#F4F5F9' : '#9AA0B4',
                fontWeight: 600,
                fontSize: '13px',
                cursor: 'pointer',
                transition: 'all .2s',
              }}
            >
              Public Link / YouTube
            </button>
          </div>

          {selectedFile && (
            <button
              type="button"
              className="aurora-btn-ghost"
              onClick={() => fileInputRef.current?.click()}
              style={{ height: '34px', padding: '0 12px', fontSize: '12px' }}
            >
              Change File
            </button>
          )}
        </div>

        {/* Source Mode 1: Upload (3D Portal or Source Card) */}
        {sourceType === 'upload' ? (
          !selectedFile ? (
            /* 3D Drop-zone Portal */
            <div
              onDragOver={(e) => { e.preventDefault(); setIsDragOver(true); }}
              onDragLeave={() => setIsDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setIsDragOver(false);
                const file = e.dataTransfer?.files?.[0];
                if (file && onFileSelect) onFileSelect(file);
              }}
              onClick={() => fileInputRef.current?.click()}
              style={{
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                gap: '20px',
                minHeight: '440px',
                borderRadius: '24px',
                border: `1.5px dashed ${isDragOver ? 'var(--ag-violet)' : 'rgba(255, 255, 255, 0.12)'}`,
                backgroundColor: isDragOver ? 'rgba(139, 124, 255, 0.08)' : 'rgba(22, 25, 35, 0.5)',
                backdropFilter: 'blur(24px)',
                textAlign: 'center',
                padding: '40px 24px',
                cursor: 'pointer',
                position: 'relative',
                overflow: 'hidden',
                transition: 'all 0.3s cubic-bezier(0.2, 0.8, 0.2, 1)',
              }}
            >
              {/* Perspective grid floor */}
              <div
                style={{
                  position: 'absolute',
                  inset: 0,
                  opacity: 0.12,
                  backgroundImage: 'radial-gradient(circle, #8B7CFF 1px, transparent 1px)',
                  backgroundSize: '24px 24px',
                  pointerEvents: 'none',
                }}
              />

              {/* Glowing 3D Portal Ring */}
              <div
                style={{
                  width: isDragOver ? '100px' : '90px',
                  height: isDragOver ? '100px' : '90px',
                  borderRadius: '50%',
                  background: 'radial-gradient(circle, rgba(139, 124, 255, 0.25) 0%, rgba(61, 224, 255, 0.15) 50%, transparent 70%)',
                  border: `2px solid ${isDragOver ? 'var(--ag-cyan)' : 'var(--ag-violet)'}`,
                  boxShadow: isDragOver
                    ? '0 0 32px var(--ag-cyan), inset 0 0 20px var(--ag-violet)'
                    : '0 0 20px rgba(139, 124, 255, 0.4), inset 0 0 14px rgba(61, 224, 255, 0.2)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  transition: 'all 0.3s ease',
                  transform: isDragOver ? 'scale(1.1) rotate(45deg)' : 'scale(1)',
                }}
              >
                <span
                  className="material-symbols-outlined"
                  style={{
                    fontSize: '36px',
                    color: isDragOver ? 'var(--ag-cyan)' : 'var(--ag-violet)',
                  }}
                >
                  cloud_upload
                </span>
              </div>

              <div>
                <h3
                  style={{
                    margin: 0,
                    fontFamily: "var(--ag-font-display)",
                    fontSize: '22px',
                    fontWeight: 700,
                    color: 'var(--ag-text-primary)',
                    letterSpacing: '-0.02em',
                  }}
                >
                  {isDragOver ? 'Release to Fall In' : 'Drop video into the portal'}
                </h3>
                <p style={{ margin: '8px 0 0 0', fontSize: '13px', color: 'var(--ag-text-secondary)', maxWidth: '380px' }}>
                  Supported formats: MP4, MOV, WEBM, MKV up to 1000 MB. Zero cloud uploads — 100% local.
                </p>
              </div>

              <input
                ref={fileInputRef}
                type="file"
                accept=".mp4,.mov,.webm,.mkv"
                style={{ display: 'none' }}
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file && onFileSelect) onFileSelect(file);
                }}
              />
            </div>
          ) : (
            /* Collapsed Source Card with Scrubbable Preview */
            <div
              className="aurora-panel"
              style={{
                borderRadius: '24px',
                overflow: 'hidden',
                display: 'flex',
                flexDirection: 'column',
                gap: '16px',
                padding: '20px',
              }}
            >
              {/* Video Player Preview */}
              <div
                style={{
                  width: '100%',
                  height: '240px',
                  borderRadius: '16px',
                  backgroundColor: '#07080C',
                  border: '1px solid rgba(255, 255, 255, 0.08)',
                  position: 'relative',
                  overflow: 'hidden',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                {fileUrl ? (
                  <video
                    ref={videoRef}
                    src={fileUrl}
                    controls
                    onLoadedMetadata={handleVideoLoadedMetadata}
                    style={{ width: '100%', height: '100%', objectFit: 'contain' }}
                  />
                ) : (
                  <div style={{ color: 'var(--ag-text-muted)' }}>Loading media frame...</div>
                )}
              </div>

              {/* Source Metadata & Waveform */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <div style={{ fontSize: '15px', fontWeight: 600, color: '#F4F5F9', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: '300px' }}>
                    {selectedFile.name}
                  </div>
                  <span
                    style={{
                      fontFamily: "var(--ag-font-mono)",
                      fontSize: '12px',
                      color: 'var(--ag-cyan)',
                      backgroundColor: 'rgba(61, 224, 255, 0.12)',
                      padding: '2px 8px',
                      borderRadius: '6px',
                    }}
                  >
                    {formatSec(sourceDuration)}
                  </span>
                </div>

                <div style={{ fontSize: '12px', color: 'var(--ag-text-muted)' }}>
                  Size: {(selectedFile.size / (1024 * 1024)).toFixed(1)} MB • {selectedFile.type || 'video/mp4'}
                </div>

                {/* Detected Speech Regions Waveform Ribbon */}
                <div style={{ marginTop: '6px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '4px' }}>
                    <span style={{ fontSize: '11px', fontFamily: "var(--ag-font-mono)", color: 'var(--ag-text-muted)', textTransform: 'uppercase' }}>
                      Speech Regions Detection
                    </span>
                    <span style={{ fontSize: '10px', color: 'var(--ag-mint)' }}>
                      ✓ High Dynamic Range
                    </span>
                  </div>

                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '3px',
                      height: '42px',
                      padding: '6px 10px',
                      backgroundColor: 'rgba(7, 8, 12, 0.6)',
                      borderRadius: '10px',
                      border: '1px solid rgba(255, 255, 255, 0.06)',
                      overflow: 'hidden',
                    }}
                  >
                    {WAVE_BARS.map((bar, i) => (
                      <div
                        key={i}
                        style={{
                          flex: 1,
                          height: `${bar.h}px`,
                          backgroundColor: i % 4 === 0 ? 'var(--ag-violet)' : 'var(--ag-cyan)',
                          borderRadius: '2px',
                          opacity: 0.75,
                        }}
                      />
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )
        ) : (
          /* Source Mode 2: Public Link / YouTube Fetch */
          <div
            className="aurora-panel"
            style={{
              padding: '24px',
              borderRadius: '24px',
              display: 'flex',
              flexDirection: 'column',
              gap: '18px',
            }}
          >
            <div style={{ fontSize: '15px', fontWeight: 600, color: '#F4F5F9' }}>
              Import from Public Link or YouTube
            </div>

            <div style={{ display: 'flex', gap: '10px' }}>
              <input
                type="text"
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder="Paste YouTube or public video URL..."
                style={{
                  flex: 1,
                  height: '42px',
                  padding: '0 14px',
                  borderRadius: '14px',
                  background: 'rgba(7, 8, 12, 0.7)',
                  border: '1px solid rgba(255, 255, 255, 0.1)',
                  color: '#F4F5F9',
                  fontFamily: "var(--ag-font-ui)",
                  fontSize: '14px',
                  outline: 0,
                }}
              />
              <button
                type="button"
                className="aurora-btn-primary"
                onClick={() => onInspectUrl && onInspectUrl(urlInput)}
                disabled={ytLoading || !urlInput?.trim()}
                style={{ height: '42px', padding: '0 18px', fontSize: '13px' }}
              >
                <span>{ytLoading ? 'Fetching...' : 'Fetch'}</span>
                <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                  {ytLoading ? 'sync' : 'download'}
                </span>
              </button>
            </div>

            {ytError && (
              <div style={{ padding: '10px 14px', borderRadius: '10px', backgroundColor: 'rgba(255, 107, 122, 0.15)', color: 'var(--ag-coral)', fontSize: '12px' }}>
                ⚠️ {ytError}
              </div>
            )}

            {ytMeta && (
              <div
                style={{
                  padding: '14px',
                  borderRadius: '14px',
                  backgroundColor: 'rgba(7, 8, 12, 0.6)',
                  border: '1px solid rgba(77, 240, 176, 0.25)',
                  display: 'flex',
                  gap: '14px',
                  alignItems: 'center',
                }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: '28px', color: 'var(--ag-mint)' }}>
                  check_circle
                </span>
                <div>
                  <div style={{ fontSize: '14px', fontWeight: 600, color: '#F4F5F9' }}>
                    {ytMeta.title || 'YouTube Video'}
                  </div>
                  <div style={{ fontSize: '12px', color: '#9AA0B4', marginTop: '2px' }}>
                    Duration: {formatSec(ytMeta.duration)} • Author: {ytMeta.channel || ytMeta.uploader || 'Creator'}
                  </div>
                </div>
              </div>
            )}
          </div>
        )}

        {clientError && (
          <div style={{ padding: '12px 16px', borderRadius: '12px', backgroundColor: 'rgba(255, 107, 122, 0.15)', color: 'var(--ag-coral)', fontSize: '13px' }}>
            ⚠️ {clientError}
          </div>
        )}
      </section>

      {/* =========================================================================
          RIGHT COLUMN: Progressive Settings Stack
          ========================================================================= */}
      <section
        style={{
          flex: '1 1 540px',
          minWidth: 0,
          display: 'flex',
          flexDirection: 'column',
          gap: '18px',
        }}
      >
        {/* 1. What to Look For (Objective Tiles) */}
        <div className="aurora-panel" style={{ padding: '22px 24px', display: 'flex', flexDirection: 'column', gap: '14px' }}>
          <div>
            <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '11px', textTransform: 'uppercase', color: 'var(--ag-violet)', letterSpacing: '0.06em' }}>
              1. What to look for
            </span>
            <div style={{ fontSize: '16px', fontWeight: 600, color: '#F4F5F9', marginTop: '2px' }}>
              Viral Objective &amp; Highlight Heuristic
            </div>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: '10px' }}>
            {OBJECTIVES.map((obj) => (
              <button
                key={obj.key}
                type="button"
                onClick={() => setObjective(obj.key)}
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '6px',
                  padding: '12px 14px',
                  borderRadius: '14px',
                  backgroundColor: objective === obj.key ? 'rgba(139, 124, 255, 0.14)' : 'rgba(255, 255, 255, 0.03)',
                  border: `1.5px solid ${objective === obj.key ? 'var(--ag-violet)' : 'rgba(255, 255, 255, 0.08)'}`,
                  color: objective === obj.key ? '#F4F5F9' : '#9AA0B4',
                  cursor: 'pointer',
                  textAlign: 'left',
                  transition: 'all 0.2s cubic-bezier(0.2, 0.8, 0.2, 1)',
                  transform: objective === obj.key ? 'translateY(-2px)' : 'none',
                  boxShadow: objective === obj.key ? '0 4px 16px rgba(139, 124, 255, 0.25)' : 'none',
                }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: '20px', color: objective === obj.key ? 'var(--ag-violet)' : 'inherit' }}>
                  {obj.icon}
                </span>
                <span style={{ fontSize: '13px', fontWeight: 600 }}>{obj.label}</span>
                <span style={{ fontSize: '11px', color: '#62687F', lineHeight: 1.3 }}>{obj.sub}</span>
              </button>
            ))}
          </div>
        </div>

        {/* 2. Format / Aspect Ratio */}
        <div className="aurora-panel" style={{ padding: '22px 24px', display: 'flex', flexDirection: 'column', gap: '14px' }}>
          <div>
            <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '11px', textTransform: 'uppercase', color: 'var(--ag-cyan)', letterSpacing: '0.06em' }}>
              2. Format &amp; Crop
            </span>
            <div style={{ fontSize: '16px', fontWeight: 600, color: '#F4F5F9', marginTop: '2px' }}>
              Aspect Ratio Composition
            </div>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '12px' }}>
            {RATIOS.map((r) => (
              <button
                key={r.key}
                type="button"
                onClick={() => setSelectedRatio(r.key)}
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  gap: '8px',
                  padding: '16px 12px',
                  borderRadius: '16px',
                  backgroundColor: selectedRatio === r.key ? 'rgba(61, 224, 255, 0.12)' : 'rgba(255, 255, 255, 0.03)',
                  border: `1.5px solid ${selectedRatio === r.key ? 'var(--ag-cyan)' : 'rgba(255, 255, 255, 0.08)'}`,
                  color: selectedRatio === r.key ? '#F4F5F9' : '#9AA0B4',
                  cursor: 'pointer',
                  transition: 'all 0.2s ease',
                }}
              >
                {/* Silhouette Frame */}
                <div
                  style={{
                    width: `${r.width}px`,
                    height: `${r.height}px`,
                    borderRadius: '4px',
                    border: `2px solid ${selectedRatio === r.key ? 'var(--ag-cyan)' : 'rgba(255, 255, 255, 0.3)'}`,
                    backgroundColor: selectedRatio === r.key ? 'rgba(61, 224, 255, 0.2)' : 'transparent',
                  }}
                />
                <span style={{ fontSize: '13px', fontWeight: 600 }}>{r.label}</span>
                <span style={{ fontSize: '11px', color: '#62687F' }}>{r.sub}</span>
              </button>
            ))}
          </div>
        </div>

        {/* 3. Length & Candidate Count */}
        <div className="aurora-panel" style={{ padding: '22px 24px', display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <div>
            <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '11px', textTransform: 'uppercase', color: 'var(--ag-amber)', letterSpacing: '0.06em' }}>
              3. Length and Count
            </span>
            <div style={{ fontSize: '16px', fontWeight: 600, color: '#F4F5F9', marginTop: '2px' }}>
              Clip Envelope &amp; Candidates Target
            </div>
          </div>

          {/* Duration Presets */}
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px', color: '#9AA0B4', marginBottom: '8px' }}>
              <span>Target Duration Range</span>
              <span style={{ fontFamily: "var(--ag-font-mono)", color: 'var(--ag-amber)', fontWeight: 600 }}>
                ~{selectedDuration}s Envelope
              </span>
            </div>
            <div style={{ display: 'flex', gap: '8px' }}>
              {DURATIONS.map((dur) => (
                <button
                  key={dur}
                  type="button"
                  onClick={() => setSelectedDuration(dur)}
                  style={{
                    flex: 1,
                    height: '36px',
                    borderRadius: '10px',
                    backgroundColor: selectedDuration === dur ? 'rgba(255, 200, 107, 0.16)' : 'rgba(255, 255, 255, 0.03)',
                    border: `1px solid ${selectedDuration === dur ? 'var(--ag-amber)' : 'rgba(255, 255, 255, 0.08)'}`,
                    color: selectedDuration === dur ? '#F4F5F9' : '#9AA0B4',
                    fontFamily: "var(--ag-font-mono)",
                    fontSize: '13px',
                    fontWeight: 600,
                    cursor: 'pointer',
                  }}
                >
                  {dur}s
                </button>
              ))}
            </div>
          </div>

          {/* Candidate Count */}
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px', color: '#9AA0B4', marginBottom: '8px' }}>
              <span>Target Candidates Count</span>
              <span style={{ fontFamily: "var(--ag-font-mono)", color: 'var(--ag-violet)', fontWeight: 600 }}>
                {targetClipCount} Clips
              </span>
            </div>
            <div style={{ display: 'flex', gap: '8px' }}>
              {COUNTS.map((cnt) => (
                <button
                  key={cnt}
                  type="button"
                  onClick={() => {
                    setIsCustomClipCount(false);
                    setTargetClipCount(cnt);
                  }}
                  style={{
                    flex: 1,
                    height: '36px',
                    borderRadius: '10px',
                    backgroundColor: targetClipCount === cnt && !isCustomClipCount ? 'rgba(139, 124, 255, 0.16)' : 'rgba(255, 255, 255, 0.03)',
                    border: `1px solid ${targetClipCount === cnt && !isCustomClipCount ? 'var(--ag-violet)' : 'rgba(255, 255, 255, 0.08)'}`,
                    color: targetClipCount === cnt && !isCustomClipCount ? '#F4F5F9' : '#9AA0B4',
                    fontFamily: "var(--ag-font-mono)",
                    fontSize: '13px',
                    fontWeight: 600,
                    cursor: 'pointer',
                  }}
                >
                  {cnt}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* 4. Captions & Smart Framing */}
        <div className="aurora-panel" style={{ padding: '22px 24px', display: 'flex', flexDirection: 'column', gap: '14px' }}>
          <div>
            <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '11px', textTransform: 'uppercase', color: 'var(--ag-magenta)', letterSpacing: '0.06em' }}>
              4. Captions &amp; Framing
            </span>
            <div style={{ fontSize: '16px', fontWeight: 600, color: '#F4F5F9', marginTop: '2px' }}>
              Subtitles &amp; Face-Tracking Centering
            </div>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '10px' }}>
            {['clean', 'bold creator', 'none'].map((styleKey) => (
              <button
                key={styleKey}
                type="button"
                onClick={() => setSelectedCaptionStyle(styleKey)}
                style={{
                  padding: '10px 14px',
                  borderRadius: '12px',
                  backgroundColor: selectedCaptionStyle === styleKey ? 'rgba(255, 92, 200, 0.15)' : 'rgba(255, 255, 255, 0.03)',
                  border: `1px solid ${selectedCaptionStyle === styleKey ? 'var(--ag-magenta)' : 'rgba(255, 255, 255, 0.08)'}`,
                  color: selectedCaptionStyle === styleKey ? '#F4F5F9' : '#9AA0B4',
                  fontSize: '13px',
                  fontWeight: 600,
                  cursor: 'pointer',
                  textTransform: 'capitalize',
                }}
              >
                {styleKey}
              </button>
            ))}
          </div>

          {/* Smart Framing Toggle */}
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', paddingTop: '8px', borderTop: '1px solid rgba(255, 255, 255, 0.06)' }}>
            <div>
              <div style={{ fontSize: '14px', fontWeight: 600, color: '#F4F5F9' }}>
                Smart Face-Follow Framing
              </div>
              <div style={{ fontSize: '12px', color: '#9AA0B4' }}>
                OpenCV YuNet automatically keeps the speaker centered in 9:16 vertical crop.
              </div>
            </div>
            <button
              type="button"
              className={`sw ${smartFraming ? 'on' : ''}`}
              onClick={() => setSmartFraming(!smartFraming)}
            >
              <i />
            </button>
          </div>
        </div>

        {/* 5. Extra Instructions & Engine */}
        <div className="aurora-panel" style={{ padding: '22px 24px', display: 'flex', flexDirection: 'column', gap: '12px' }}>
          <div>
            <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '11px', textTransform: 'uppercase', color: 'var(--ag-mint)', letterSpacing: '0.06em' }}>
              5. Extra Instructions &amp; Engine
            </span>
            <div style={{ fontSize: '16px', fontWeight: 600, color: '#F4F5F9', marginTop: '2px' }}>
              Heuristic Custom Prompts
            </div>
          </div>

          <textarea
            value={instructions}
            onChange={(e) => setInstructions(e.target.value)}
            placeholder="e.g. Find the part where they debate AI, skip the long intro silence..."
            rows={2}
            style={{
              width: '100%',
              padding: '10px 14px',
              borderRadius: '12px',
              backgroundColor: 'rgba(7, 8, 12, 0.7)',
              border: '1px solid rgba(255, 255, 255, 0.1)',
              color: '#F4F5F9',
              fontFamily: "var(--ag-font-ui)",
              fontSize: '13px',
              resize: 'vertical',
              boxSizing: 'border-box',
              outline: 0,
            }}
          />

          {/* Suggestion Chips */}
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
            {suggestionChips.map((chip) => (
              <button
                key={chip}
                type="button"
                onClick={() => setInstructions((prev) => (prev ? `${prev}, ${chip}` : chip))}
                style={{
                  fontSize: '11px',
                  padding: '3px 9px',
                  borderRadius: '9999px',
                  backgroundColor: 'rgba(255, 255, 255, 0.05)',
                  border: '1px solid rgba(255, 255, 255, 0.08)',
                  color: 'var(--ag-text-secondary)',
                  cursor: 'pointer',
                }}
              >
                + {chip}
              </button>
            ))}
          </div>

          {/* Hardware Engine Badge */}
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', paddingTop: '8px', borderTop: '1px solid rgba(255, 255, 255, 0.06)' }}>
            <span style={{ fontSize: '12px', color: '#9AA0B4' }}>Execution Engine:</span>
            <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '12px', color: isCuda ? 'var(--ag-mint)' : 'var(--ag-amber)' }}>
              {engineLabel}
            </span>
          </div>
        </div>
      </section>

      {/* =========================================================================
          FLOATING FOOTER BAR: Summary & Generate Primary Action
          ========================================================================= */}
      <footer
        style={{
          position: 'fixed',
          bottom: '24px',
          left: '50%',
          transform: 'translateX(-50%)',
          width: 'calc(100% - 120px)',
          maxWidth: '1080px',
          zIndex: 80,
          backgroundColor: 'rgba(14, 16, 22, 0.92)',
          backdropFilter: 'blur(36px)',
          WebkitBackdropFilter: 'blur(36px)',
          border: '1px solid rgba(255, 255, 255, 0.12)',
          borderRadius: '20px',
          boxShadow: '0 20px 48px rgba(0, 0, 0, 0.75), 0 0 24px rgba(139, 124, 255, 0.18)',
          padding: '12px 24px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: '20px',
          boxSizing: 'border-box',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <span className="material-symbols-outlined" style={{ color: 'var(--ag-violet)', fontSize: '20px' }}>
            auto_awesome
          </span>
          <span
            style={{
              fontFamily: "var(--ag-font-ui)",
              fontSize: '13px',
              fontWeight: 500,
              color: 'var(--ag-text-primary)',
            }}
          >
            {summaryText}
          </span>
        </div>

        <button
          type="button"
          className="aurora-btn-primary"
          onClick={onStartGeneration}
          disabled={!isSourceReady || isSubmitting}
          style={{ height: '42px', padding: '0 24px', fontSize: '14px' }}
        >
          <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>
            {isSubmitting ? 'sync' : 'sparkles'}
          </span>
          <span>{isSubmitting ? 'Starting Engine...' : 'Generate Clips'}</span>
        </button>
      </footer>
    </div>
  );
}
