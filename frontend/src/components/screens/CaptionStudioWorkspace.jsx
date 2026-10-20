import React, { useState, useRef, useMemo, useEffect } from 'react';

const PRESETS = [
  { id: 'bold', name: 'Social Bold', color: '#FFFFFF', highlight: '#FFC86B', stroke: '#07080C', animation: 'word-pop' },
  { id: 'kinetic', name: 'Kinetic', color: '#3DE0FF', highlight: '#FF5CC8', stroke: '#0E1016', animation: 'bounce' },
  { id: 'minimal', name: 'Minimal', color: '#F4F5F9', highlight: '#8B7CFF', stroke: 'transparent', animation: 'typewriter' },
  { id: 'karaoke', name: 'Karaoke', color: '#9AA0B4', highlight: '#3DE0FF', stroke: '#07080C', animation: 'highlight-sweep' },
  { id: 'boxed', name: 'Boxed', color: '#07080C', highlight: '#F4F5F9', stroke: '#FFC86B', animation: 'word-pop', bgBox: '#FFC86B' },
  { id: 'neon', name: 'Neon', color: '#3DE0FF', highlight: '#FF5CC8', stroke: '#8B7CFF', animation: 'bounce' },
];

const TARGET_LANGUAGES = [
  { code: 'hi', name: 'Hindi (हिंदी)' },
  { code: 'es', name: 'Spanish (Español)' },
  { code: 'de', name: 'German (Deutsch)' },
  { code: 'fr', name: 'French (Français)' },
  { code: 'ja', name: 'Japanese (日本語)' },
];

const SAMPLE_SEGMENTS = [
  { id: 's0', start: 0.0, end: 3.2, text: 'Most people edit too late' },
  { id: 's1', start: 3.2, end: 7.0, text: 'They finish the whole video first' },
  { id: 's2', start: 7.0, end: 11.4, text: 'and then add a hook at the end' },
  { id: 's3', start: 11.4, end: 15.8, text: 'The first three seconds decide everything' },
  { id: 's4', start: 15.8, end: 21.0, text: 'So start with the line people will repeat' },
  { id: 's5', start: 21.0, end: 27.5, text: 'That is the difference between scrolling and watching' },
];

export default function CaptionStudioWorkspace({
  activeJobId,
  transcriptData,
  onSaveTranscript,
  isSavingTranscript,
  onRerenderCaptions,
  isRerendering,
  getClipStreamUrl,
}) {
  const [selectedPreset, setSelectedPreset] = useState('bold');
  const [fontSize, setFontSize] = useState(26);
  const [isUppercase, setIsUppercase] = useState(true);
  const [animationMode, setAnimationMode] = useState('word-pop');
  const [textColor, setTextColor] = useState('#FFFFFF');
  const [highlightColor, setHighlightColor] = useState('#FFC86B');
  const [strokeWidth, setStrokeWidth] = useState(2);
  const [activeIdx, setActiveIdx] = useState(0);
  const [searchQuery, setSearchQuery] = useState('');
  const [isDirty, setIsDirty] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);

  // Local editable segments
  const [segments, setSegments] = useState(() => {
    const raw = transcriptData?.segments || [];
    if (raw.length > 0) {
      return raw.map((seg, idx) => ({
        id: seg.id || `seg_${idx}`,
        start: Number(seg.start) || 0,
        end: Number(seg.end) || 0,
        text: seg.text || '',
        words: seg.words || seg.text?.split(' ').map((w, wIdx) => ({
          word: w,
          start: Number(seg.start) + wIdx * 0.35,
          end: Number(seg.start) + (wIdx + 1) * 0.35,
        })) || [],
      }));
    }
    return SAMPLE_SEGMENTS.map((s) => ({
      ...s,
      words: s.text.split(' ').map((w, i) => ({
        word: w,
        start: s.start + i * 0.4,
        end: s.start + (i + 1) * 0.4,
      })),
    }));
  });

  useEffect(() => {
    if (transcriptData?.segments && transcriptData.segments.length > 0) {
      setSegments(
        transcriptData.segments.map((seg, idx) => ({
          id: seg.id || `seg_${idx}`,
          start: Number(seg.start) || 0,
          end: Number(seg.end) || 0,
          text: seg.text || '',
          words: seg.words || seg.text?.split(' ').map((w, wIdx) => ({
            word: w,
            start: Number(seg.start) + wIdx * 0.35,
            end: Number(seg.start) + (wIdx + 1) * 0.35,
          })) || [],
        }))
      );
    }
  }, [transcriptData]);

  const activePresetConfig = PRESETS.find((p) => p.id === selectedPreset) || PRESETS[0];

  const formatSec = (sec) => {
    if (!sec && sec !== 0) return '00:00.0';
    const m = Math.floor(sec / 60);
    const remainder = (sec % 60).toFixed(1);
    return `${m.toString().padStart(2, '0')}:${remainder.padStart(4, '0')}`;
  };

  const filteredSegments = useMemo(() => {
    if (!searchQuery.trim()) return segments;
    const q = searchQuery.toLowerCase();
    return segments.filter((s) => s.text.toLowerCase().includes(q));
  }, [segments, searchQuery]);

  const currentSegment = segments[activeIdx] || segments[0] || null;

  const handleTextChange = (id, newText) => {
    setSegments((prev) =>
      prev.map((s) => (s.id === id ? { ...s, text: newText } : s))
    );
    setIsDirty(true);
  };

  const handleSave = () => {
    if (onSaveTranscript) {
      onSaveTranscript(segments);
      setIsDirty(false);
    }
  };

  const handleExportSRT = () => {
    let srt = '';
    segments.forEach((seg, i) => {
      const startH = Math.floor(seg.start / 3600);
      const startM = Math.floor((seg.start % 3600) / 60);
      const startS = Math.floor(seg.start % 60);
      const startMs = Math.round((seg.start % 1) * 1000);

      const endH = Math.floor(seg.end / 3600);
      const endM = Math.floor((seg.end % 3600) / 60);
      const endS = Math.floor(seg.end % 60);
      const endMs = Math.round((seg.end % 1) * 1000);

      const formatTimecode = (h, m, s, ms) =>
        `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')},${String(ms).padStart(3, '0')}`;

      srt += `${i + 1}\n${formatTimecode(startH, startM, startS, startMs)} --> ${formatTimecode(endH, endM, endS, endMs)}\n${seg.text}\n\n`;
    });

    const blob = new Blob([srt], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `captions_${activeJobId || 'project'}.srt`;
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: '20px',
        width: '100%',
        height: '100%',
        paddingBottom: '20px',
      }}
    >
      {/* Top Header & Save Actions */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '14px' }}>
        <div>
          <h1
            style={{
              margin: 0,
              fontFamily: "var(--ag-font-display)",
              fontSize: '26px',
              fontWeight: 700,
              letterSpacing: '-0.02em',
              color: 'var(--ag-text-primary)',
            }}
          >
            Caption Studio
          </h1>
          <p style={{ margin: '4px 0 0', fontSize: '13px', color: 'var(--ag-text-secondary)' }}>
            Design typography styles, adjust word timings, and burn animated captions into exported MP4.
          </p>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <button
            type="button"
            className="aurora-btn-ghost"
            onClick={handleExportSRT}
            style={{ height: '36px', fontSize: '13px' }}
          >
            <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>subtitles</span>
            <span>Export SRT</span>
          </button>

          <button
            type="button"
            className="aurora-btn-ghost"
            onClick={handleSave}
            disabled={!isDirty || isSavingTranscript}
            style={{ height: '36px', fontSize: '13px' }}
          >
            <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
              {isSavingTranscript ? 'sync' : 'save'}
            </span>
            <span>{isSavingTranscript ? 'Saving...' : isDirty ? 'Save Changes' : 'Saved'}</span>
          </button>

          <button
            type="button"
            className="aurora-btn-primary"
            onClick={() => onRerenderCaptions && onRerenderCaptions()}
            disabled={isRerendering}
            style={{ height: '36px', fontSize: '13px' }}
          >
            <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
              {isRerendering ? 'sync' : 'movie'}
            </span>
            <span>{isRerendering ? 'Burning...' : 'Burn Captions to MP4'}</span>
          </button>
        </div>
      </div>

      {/* 3-Column Studio Layout */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'minmax(300px, 360px) minmax(360px, 1fr) minmax(320px, 360px)',
          gap: '20px',
          flex: 1,
          minHeight: '520px',
          alignItems: 'stretch',
        }}
      >
        {/* =========================================================================
            COLUMN 1: Time-Aligned Transcript Editor
            ========================================================================= */}
        <div
          className="aurora-panel"
          style={{
            borderRadius: '24px',
            padding: '20px',
            display: 'flex',
            flexDirection: 'column',
            gap: '14px',
            height: '100%',
            boxSizing: 'border-box',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '11px', textTransform: 'uppercase', color: 'var(--ag-violet)', letterSpacing: '0.06em' }}>
              Transcript Lines ({segments.length})
            </span>
            {isDirty && (
              <span style={{ fontSize: '11px', color: 'var(--ag-amber)', fontFamily: "var(--ag-font-mono)" }}>
                ● Unsaved edits
              </span>
            )}
          </div>

          {/* Search box */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', padding: '6px 12px', borderRadius: '12px', backgroundColor: 'rgba(7, 8, 12, 0.7)', border: '1px solid rgba(255, 255, 255, 0.08)' }}>
            <span className="material-symbols-outlined" style={{ fontSize: '16px', color: '#8F93A1' }}>search</span>
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search transcript..."
              style={{ flex: 1, background: 'transparent', border: 0, outline: 0, color: '#F4F5F9', fontSize: '12px' }}
            />
          </div>

          {/* Segments Scroll List */}
          <div
            style={{
              flex: 1,
              overflowY: 'auto',
              display: 'flex',
              flexDirection: 'column',
              gap: '8px',
              paddingRight: '4px',
            }}
          >
            {filteredSegments.map((seg, idx) => {
              const isActive = idx === activeIdx;
              return (
                <div
                  key={seg.id}
                  onClick={() => setActiveIdx(idx)}
                  style={{
                    padding: '12px 14px',
                    borderRadius: '14px',
                    backgroundColor: isActive ? 'rgba(139, 124, 255, 0.14)' : 'rgba(255, 255, 255, 0.02)',
                    border: `1px solid ${isActive ? 'rgba(139, 124, 255, 0.35)' : 'rgba(255, 255, 255, 0.06)'}`,
                    cursor: 'pointer',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '6px',
                    transition: 'all 0.15s ease',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                    <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '11px', color: isActive ? 'var(--ag-violet)' : '#62687F' }}>
                      {formatSec(seg.start)} – {formatSec(seg.end)}
                    </span>
                    <span style={{ fontSize: '10px', color: '#62687F' }}>#{idx + 1}</span>
                  </div>

                  <textarea
                    value={seg.text}
                    onChange={(e) => handleTextChange(seg.id, e.target.value)}
                    rows={2}
                    style={{
                      background: 'transparent',
                      border: 0,
                      outline: 0,
                      color: '#F4F5F9',
                      fontFamily: "var(--ag-font-ui)",
                      fontSize: '13px',
                      resize: 'none',
                      lineHeight: 1.4,
                    }}
                  />
                </div>
              );
            })}
          </div>
        </div>

        {/* =========================================================================
            COLUMN 2: Live Preview in Tilting Phone Stage
            ========================================================================= */}
        <div
          className="aurora-panel"
          style={{
            borderRadius: '24px',
            padding: '24px 20px',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '16px',
            position: 'relative',
          }}
        >
          <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '11px', textTransform: 'uppercase', color: 'var(--ag-cyan)', letterSpacing: '0.06em' }}>
            Live Device Preview
          </span>

          {/* 3D Phone Preview Frame */}
          <div
            style={{
              width: '240px',
              height: '420px',
              borderRadius: '36px',
              border: '6px solid #1E2028',
              boxShadow: '0 24px 60px rgba(0,0,0,0.8), 0 0 24px rgba(61, 224, 255, 0.15)',
              backgroundColor: '#07080C',
              position: 'relative',
              overflow: 'hidden',
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            {/* Phone notch */}
            <div
              style={{
                position: 'absolute',
                top: '8px',
                width: '70px',
                height: '14px',
                borderRadius: '7px',
                backgroundColor: '#1E2028',
                zIndex: 10,
              }}
            />

            {/* Video background or subtle mock canvas */}
            <div
              style={{
                position: 'absolute',
                inset: 0,
                background: 'linear-gradient(180deg, #12141D 0%, #07080C 100%)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: '48px', color: 'rgba(255,255,255,0.06)' }}>
                movie
              </span>
            </div>

            {/* Live Burned Caption Demo Overlay */}
            {currentSegment && (
              <div
                style={{
                  position: 'absolute',
                  bottom: '60px',
                  left: '16px',
                  right: '16px',
                  textAlign: 'center',
                  zIndex: 5,
                  padding: activePresetConfig.bgBox ? '8px 12px' : '0',
                  borderRadius: activePresetConfig.bgBox ? '8px' : '0',
                  backgroundColor: activePresetConfig.bgBox ? activePresetConfig.bgBox : 'transparent',
                }}
              >
                <span
                  style={{
                    fontFamily: "var(--ag-font-display)",
                    fontSize: `${fontSize}px`,
                    fontWeight: 800,
                    textTransform: isUppercase ? 'uppercase' : 'none',
                    color: textColor,
                    textShadow: strokeWidth > 0 ? `0 2px 10px rgba(0,0,0,0.8), 0 0 ${strokeWidth * 3}px ${activePresetConfig.stroke}` : '0 2px 8px rgba(0,0,0,0.8)',
                    letterSpacing: '-0.01em',
                    lineHeight: 1.2,
                  }}
                >
                  {currentSegment.text.split(' ').map((w, wIdx) => {
                    const isHookWord = wIdx === 1 || w.length > 5;
                    return (
                      <span
                        key={wIdx}
                        style={{
                          color: isHookWord ? highlightColor : textColor,
                          marginRight: '6px',
                          display: 'inline-block',
                          animation: isHookWord ? 'wordPop 0.3s ease both' : 'none',
                        }}
                      >
                        {w}
                      </span>
                    );
                  })}
                </span>
              </div>
            )}
          </div>

          {/* Word-Level Timeline Strip */}
          {currentSegment?.words && currentSegment.words.length > 0 && (
            <div
              style={{
                width: '100%',
                display: 'flex',
                flexDirection: 'column',
                gap: '4px',
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', color: 'var(--ag-text-muted)' }}>
                <span>Word-level timing strip</span>
                <span style={{ fontFamily: "var(--ag-font-mono)" }}>{currentSegment.words.length} words</span>
              </div>

              <div
                style={{
                  display: 'flex',
                  gap: '4px',
                  padding: '6px 8px',
                  borderRadius: '10px',
                  backgroundColor: 'rgba(7, 8, 12, 0.7)',
                  border: '1px solid rgba(255, 255, 255, 0.08)',
                  overflowX: 'auto',
                }}
              >
                {currentSegment.words.map((w, i) => (
                  <div
                    key={i}
                    style={{
                      padding: '4px 8px',
                      borderRadius: '6px',
                      backgroundColor: 'rgba(139, 124, 255, 0.12)',
                      border: '1px solid rgba(139, 124, 255, 0.25)',
                      color: 'var(--ag-text-primary)',
                      fontSize: '11px',
                      fontFamily: "var(--ag-font-mono)",
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {w.word}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* =========================================================================
            COLUMN 3: Style Panel & Translation Placeholder
            ========================================================================= */}
        <div
          className="aurora-panel"
          style={{
            borderRadius: '24px',
            padding: '20px',
            display: 'flex',
            flexDirection: 'column',
            gap: '16px',
            overflowY: 'auto',
            height: '100%',
            boxSizing: 'border-box',
          }}
        >
          <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '11px', textTransform: 'uppercase', color: 'var(--ag-magenta)', letterSpacing: '0.06em' }}>
            Typography &amp; Style Presets
          </span>

          {/* Presets Grid */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '8px' }}>
            {PRESETS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                onClick={() => {
                  setSelectedPreset(preset.id);
                  setTextColor(preset.color);
                  setHighlightColor(preset.highlight);
                  setAnimationMode(preset.animation);
                }}
                style={{
                  padding: '10px 12px',
                  borderRadius: '12px',
                  backgroundColor: selectedPreset === preset.id ? 'rgba(255, 92, 200, 0.15)' : 'rgba(255, 255, 255, 0.03)',
                  border: `1.5px solid ${selectedPreset === preset.id ? 'var(--ag-magenta)' : 'rgba(255, 255, 255, 0.08)'}`,
                  color: selectedPreset === preset.id ? '#F4F5F9' : '#9AA0B4',
                  cursor: 'pointer',
                  textAlign: 'left',
                }}
              >
                <div style={{ fontSize: '12px', fontWeight: 600 }}>{preset.name}</div>
                <div style={{ display: 'flex', gap: '4px', marginTop: '6px' }}>
                  <span style={{ width: '10px', height: '10px', borderRadius: '50%', backgroundColor: preset.color }} />
                  <span style={{ width: '10px', height: '10px', borderRadius: '50%', backgroundColor: preset.highlight }} />
                </div>
              </button>
            ))}
          </div>

          {/* Controls: Size, Uppercase */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '12px', color: '#9AA0B4' }}>
              <span>Font Size: {fontSize}px</span>
              <input
                type="range"
                min="18"
                max="36"
                value={fontSize}
                onChange={(e) => setFontSize(Number(e.target.value))}
                style={{ width: '100px', accentColor: 'var(--ag-magenta)' }}
              />
            </div>

            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span style={{ fontSize: '12px', color: '#9AA0B4' }}>All Uppercase</span>
              <button
                type="button"
                className={`sw ${isUppercase ? 'on' : ''}`}
                onClick={() => setIsUppercase(!isUppercase)}
              >
                <i />
              </button>
            </div>
          </div>

          {/* Colors Selection */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            <span style={{ fontSize: '12px', color: '#9AA0B4' }}>Highlight Color</span>
            <div style={{ display: 'flex', gap: '8px' }}>
              {['#FFC86B', '#3DE0FF', '#FF5CC8', '#4DF0B0', '#FFFFFF'].map((col) => (
                <div
                  key={col}
                  onClick={() => setHighlightColor(col)}
                  style={{
                    width: '24px',
                    height: '24px',
                    borderRadius: '50%',
                    backgroundColor: col,
                    border: `2px solid ${highlightColor === col ? '#FFFFFF' : 'transparent'}`,
                    cursor: 'pointer',
                  }}
                />
              ))}
            </div>
          </div>

          {/* Translation Card (Planned / Coming Soon) */}
          <div
            style={{
              padding: '16px',
              borderRadius: '16px',
              backgroundColor: 'rgba(7, 8, 12, 0.6)',
              border: '1px solid rgba(255, 255, 255, 0.08)',
              display: 'flex',
              flexDirection: 'column',
              gap: '8px',
              marginTop: 'auto',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span style={{ fontSize: '13px', fontWeight: 600, color: '#F4F5F9' }}>
                Offline Translation
              </span>
              <span
                style={{
                  fontSize: '10px',
                  fontFamily: "var(--ag-font-mono)",
                  padding: '1px 6px',
                  borderRadius: '4px',
                  backgroundColor: 'rgba(255, 200, 107, 0.15)',
                  color: 'var(--ag-amber)',
                }}
              >
                Coming soon
              </span>
            </div>
            <p style={{ margin: 0, fontSize: '11px', color: '#62687F', lineHeight: 1.3 }}>
              Planned local translation model integration. No cloud API keys will be required.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
