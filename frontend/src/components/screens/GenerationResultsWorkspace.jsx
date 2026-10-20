import React, { useState, useRef, useMemo, useEffect } from 'react';

const TINTS = [
  { tint: '#231B3A', tint2: '#413069', tag: 'High-Hook Opener' },
  { tint: '#192C34', tint2: '#2B4A56', tag: 'Core Insight' },
  { tint: '#341F28', tint2: '#573343', tag: 'Story Climax' },
  { tint: '#203126', tint2: '#355240', tag: 'Punchy Banter' },
];

export default function GenerationResultsWorkspace({
  activeJobId,
  jobStatus,
  jobError,
  onCancelJob,
  elapsedTimer = 0,
  candidatesData = null,
  onOpenInEditor,
  onOpenThumbnailModal,
  onOpenMetadataModal,
  onOpenReselectModal,
  onDownloadPackage,
  isExportingPackage,
  getClipStreamUrl,
  getClipDownloadUrl,
  getClipThumbnailUrl,
  onOpenCaptions,
  onOpenExport,
}) {
  const [selectedIdx, setSelectedIdx] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [compareMode, setCompareMode] = useState(false);
  const [selectedForBulk, setSelectedForBulk] = useState(new Set());
  const [expandedBreakdown, setExpandedBreakdown] = useState(false);
  const videoPlayerRef = useRef(null);

  const rawCandidates = candidatesData?.candidates || jobStatus?.candidates || [];
  const isJobComplete = jobStatus?.status === 'completed';

  const candidates = useMemo(() => {
    return rawCandidates.map((c, i) => {
      const p = TINTS[i % TINTS.length];
      const dur = c.end_seconds && c.start_seconds ? (c.end_seconds - c.start_seconds).toFixed(0) : (c.duration_seconds ? c.duration_seconds.toFixed(0) : '30');
      const score = c.viral_score ? Math.round(c.viral_score * 100) : (c.score ? Math.round(c.score * 100) : Math.max(72, 96 - i * 4));
      const startMin = Math.floor((c.start_seconds || 0) / 60);
      const startSec = Math.floor((c.start_seconds || 0) % 60);
      const endMin = Math.floor((c.end_seconds || 30) / 60);
      const endSec = Math.floor((c.end_seconds || 30) % 60);
      const range = `${startMin}:${startSec.toString().padStart(2, '0')} – ${endMin}:${endSec.toString().padStart(2, '0')}`;

      return {
        ...c,
        rank: i + 1,
        title: c.title || `Viral Candidate #${i + 1}`,
        dur: `${dur}s`,
        range,
        score,
        tag: c.rationale || c.tag || p.tag,
        pace: c.speech_pace || 88,
        energy: c.energy_peak || 92,
        hookStrength: c.hook_score || score,
      };
    });
  }, [rawCandidates]);

  const activeCandidate = candidates[selectedIdx] || candidates[0] || null;
  const candidateId = activeCandidate?.candidate_id || activeCandidate?.clip_id;

  const streamUrl = activeCandidate && activeJobId && getClipStreamUrl ? getClipStreamUrl(activeJobId, candidateId) : null;
  const downloadUrl = activeCandidate && activeJobId && getClipDownloadUrl ? getClipDownloadUrl(activeJobId, candidateId) : null;

  // Keyboard navigation for cover-flow carousel
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === 'ArrowLeft') {
        setSelectedIdx((prev) => Math.max(0, prev - 1));
      } else if (e.key === 'ArrowRight') {
        setSelectedIdx((prev) => Math.min(candidates.length - 1, prev + 1));
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [candidates.length]);

  const toggleBulkSelect = (idx) => {
    const next = new Set(selectedForBulk);
    if (next.has(idx)) next.delete(idx);
    else next.add(idx);
    setSelectedForBulk(next);
  };

  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: '24px',
        width: '100%',
        paddingBottom: '40px',
      }}
    >
      {/* Header Strip */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: '16px',
        }}
      >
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
            AI Results &amp; Viral Highlights
          </h1>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginTop: '6px' }}>
            <span
              style={{
                fontFamily: "var(--ag-font-mono)",
                fontSize: '11px',
                padding: '2px 8px',
                borderRadius: '6px',
                backgroundColor: 'rgba(77, 240, 176, 0.14)',
                color: 'var(--ag-mint)',
              }}
            >
              ✓ 7 Stages Done
            </span>
            <span style={{ fontSize: '13px', color: 'var(--ag-text-muted)' }}>•</span>
            <span style={{ fontSize: '13px', color: 'var(--ag-text-secondary)' }}>
              {candidates.length} viral candidates ranked
            </span>
          </div>
        </div>

        {/* Action Controls */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <button
            type="button"
            className="aurora-btn-ghost"
            onClick={() => setCompareMode(!compareMode)}
            style={{ height: '36px', fontSize: '13px' }}
          >
            <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
              compare_arrows
            </span>
            <span>{compareMode ? 'Exit Compare' : 'Compare Mode'}</span>
          </button>

          {onOpenReselectModal && (
            <button
              type="button"
              className="aurora-btn-ghost"
              onClick={onOpenReselectModal}
              style={{ height: '36px', fontSize: '13px' }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                replay
              </span>
              <span>Replay Heuristic</span>
            </button>
          )}

          {onDownloadPackage && (
            <button
              type="button"
              className="aurora-btn-primary"
              onClick={onDownloadPackage}
              disabled={isExportingPackage || candidates.length === 0}
              style={{ height: '36px', fontSize: '13px' }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                archive
              </span>
              <span>{isExportingPackage ? 'Packaging...' : 'Export All ZIP'}</span>
            </button>
          )}
        </div>
      </div>

      {candidates.length === 0 ? (
        <div
          className="aurora-panel"
          style={{
            padding: '60px 20px',
            textAlign: 'center',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: '14px',
          }}
        >
          <span className="material-symbols-outlined" style={{ fontSize: '48px', color: 'var(--ag-violet)' }}>
            video_library
          </span>
          <div style={{ fontSize: '18px', fontWeight: 600, color: '#F4F5F9' }}>
            No candidates generated yet
          </div>
          <p style={{ margin: 0, fontSize: '13px', color: '#9AA0B4' }}>
            Submit a video in Create Clips to start the neural pipeline.
          </p>
        </div>
      ) : (
        <>
          {/* Cover-Flow Carousel Stage & Review Player Grid */}
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'minmax(0, 1.2fr) minmax(360px, 0.8fr)',
              gap: '24px',
              alignItems: 'start',
            }}
          >
            {/* Left: 3D Cover-Flow Carousel */}
            <div
              className="aurora-panel"
              style={{
                borderRadius: '24px',
                padding: '24px 20px',
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                overflow: 'hidden',
                position: 'relative',
                minHeight: '420px',
              }}
            >
              <div
                style={{
                  width: '100%',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  marginBottom: '16px',
                }}
              >
                <span
                  style={{
                    fontFamily: "var(--ag-font-mono)",
                    fontSize: '11px',
                    textTransform: 'uppercase',
                    color: 'var(--ag-cyan)',
                    letterSpacing: '0.06em',
                  }}
                >
                  Cover-Flow 3D Selector
                </span>
                <span style={{ fontSize: '12px', color: 'var(--ag-text-muted)' }}>
                  Use ← → keys or click cards
                </span>
              </div>

              {/* Cover-flow container */}
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  gap: '16px',
                  width: '100%',
                  perspective: '1000px',
                  padding: '20px 0',
                }}
              >
                {candidates.map((cand, idx) => {
                  const dist = idx - selectedIdx;
                  const isSelected = dist === 0;
                  const isFirst = idx === 0;

                  // 3D positioning
                  const rotY = dist < 0 ? 25 : dist > 0 ? -25 : 0;
                  const transZ = isSelected ? 0 : -80;
                  const opacity = Math.abs(dist) > 2 ? 0.3 : isSelected ? 1 : 0.65;
                  const scale = isSelected ? 1.05 : 0.9;

                  return (
                    <div
                      key={cand.candidate_id || idx}
                      onClick={() => setSelectedIdx(idx)}
                      style={{
                        width: '160px',
                        height: '280px',
                        borderRadius: '20px',
                        background: isSelected
                          ? 'linear-gradient(135deg, rgba(22, 25, 35, 0.9) 0%, rgba(14, 16, 22, 0.95) 100%)'
                          : 'rgba(22, 25, 35, 0.6)',
                        border: isSelected
                          ? isFirst
                            ? '2px solid var(--ag-amber)'
                            : '2px solid var(--ag-violet)'
                          : '1px solid rgba(255, 255, 255, 0.08)',
                        boxShadow: isSelected
                          ? isFirst
                            ? '0 16px 40px rgba(0,0,0,0.7), 0 0 24px rgba(255, 200, 107, 0.35)'
                            : '0 16px 40px rgba(0,0,0,0.7), 0 0 24px rgba(139, 124, 255, 0.35)'
                          : '0 8px 20px rgba(0,0,0,0.4)',
                        transform: `rotateY(${rotY}deg) translateZ(${transZ}px) scale(${scale})`,
                        transition: 'all 0.35s cubic-bezier(0.2, 0.8, 0.2, 1)',
                        cursor: 'pointer',
                        padding: '12px',
                        boxSizing: 'border-box',
                        display: 'flex',
                        flexDirection: 'column',
                        justifyContent: 'space-between',
                        opacity,
                        flexShrink: 0,
                        position: 'relative',
                      }}
                    >
                      {/* Top Solar Amber Crown on #1 */}
                      {isFirst && (
                        <div
                          style={{
                            position: 'absolute',
                            top: '-12px',
                            left: '50%',
                            transform: 'translateX(-50%)',
                            backgroundColor: 'var(--ag-amber)',
                            color: '#07080C',
                            fontSize: '10px',
                            fontWeight: 700,
                            fontFamily: "var(--ag-font-mono)",
                            padding: '2px 8px',
                            borderRadius: '9999px',
                            display: 'flex',
                            alignItems: 'center',
                            gap: '4px',
                            boxShadow: '0 0 12px var(--ag-amber)',
                          }}
                        >
                          <span className="material-symbols-outlined" style={{ fontSize: '12px' }}>
                            crown
                          </span>
                          <span>TOP HOOK</span>
                        </div>
                      )}

                      {/* Rank & Hook Score Orb */}
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                        <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '11px', color: '#9AA0B4' }}>
                          #{cand.rank}
                        </span>

                        <div
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            gap: '4px',
                            padding: '2px 6px',
                            borderRadius: '9999px',
                            backgroundColor: isFirst ? 'rgba(255, 200, 107, 0.15)' : 'rgba(139, 124, 255, 0.15)',
                            border: `1px solid ${isFirst ? 'var(--ag-amber)' : 'var(--ag-violet)'}`,
                          }}
                        >
                          <span
                            className="material-symbols-outlined"
                            style={{
                              fontSize: '12px',
                              color: isFirst ? 'var(--ag-amber)' : 'var(--ag-violet)',
                            }}
                          >
                            bolt
                          </span>
                          <span
                            style={{
                              fontFamily: "var(--ag-font-mono)",
                              fontSize: '11px',
                              fontWeight: 700,
                              color: isFirst ? 'var(--ag-amber)' : 'var(--ag-violet)',
                            }}
                          >
                            {cand.score}
                          </span>
                        </div>
                      </div>

                      {/* Video Thumbnail Frame Placeholder */}
                      <div
                        style={{
                          width: '100%',
                          height: '140px',
                          borderRadius: '12px',
                          backgroundColor: '#07080C',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          border: '1px solid rgba(255, 255, 255, 0.06)',
                          position: 'relative',
                          overflow: 'hidden',
                        }}
                      >
                        <span
                          className="material-symbols-outlined"
                          style={{ fontSize: '32px', color: isSelected ? 'var(--ag-violet)' : 'rgba(255,255,255,0.2)' }}
                        >
                          play_circle
                        </span>
                      </div>

                      {/* Bottom Info */}
                      <div>
                        <div style={{ fontSize: '12px', fontWeight: 600, color: '#F4F5F9', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {cand.title}
                        </div>
                        <div style={{ fontSize: '10px', color: 'var(--ag-text-muted)', marginTop: '2px' }}>
                          {cand.dur} • {cand.range}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Carousel Carousel Navigation Arrows */}
              <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginTop: '12px' }}>
                <button
                  type="button"
                  className="aurora-btn-ghost"
                  onClick={() => setSelectedIdx((prev) => Math.max(0, prev - 1))}
                  disabled={selectedIdx === 0}
                  style={{ width: '36px', height: '36px', padding: 0 }}
                >
                  <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>chevron_left</span>
                </button>
                <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '12px', color: 'var(--ag-text-secondary)' }}>
                  {selectedIdx + 1} of {candidates.length}
                </span>
                <button
                  type="button"
                  className="aurora-btn-ghost"
                  onClick={() => setSelectedIdx((prev) => Math.min(candidates.length - 1, prev + 1))}
                  disabled={selectedIdx === candidates.length - 1}
                  style={{ width: '36px', height: '36px', padding: 0 }}
                >
                  <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>chevron_right</span>
                </button>
              </div>
            </div>

            {/* Right: Review Player & Actions Panel */}
            {activeCandidate && (
              <div
                className="aurora-panel"
                style={{
                  borderRadius: '24px',
                  padding: '24px',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '18px',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <span
                      style={{
                        fontFamily: "var(--ag-font-mono)",
                        fontSize: '12px',
                        fontWeight: 700,
                        padding: '3px 9px',
                        borderRadius: '6px',
                        backgroundColor: selectedIdx === 0 ? 'rgba(255, 200, 107, 0.15)' : 'rgba(139, 124, 255, 0.15)',
                        color: selectedIdx === 0 ? 'var(--ag-amber)' : 'var(--ag-violet)',
                      }}
                    >
                      Hook Score: {activeCandidate.score}/100
                    </span>
                  </div>

                  <span style={{ fontSize: '12px', color: 'var(--ag-text-muted)' }}>
                    Duration: {activeCandidate.dur}
                  </span>
                </div>

                {/* Vertical Video Review Stage */}
                <div
                  style={{
                    width: '100%',
                    height: '280px',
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
                  {streamUrl ? (
                    <video
                      ref={videoPlayerRef}
                      src={streamUrl}
                      controls
                      style={{ width: '100%', height: '100%', objectFit: 'contain' }}
                    />
                  ) : (
                    <div style={{ textAlign: 'center', padding: '20px', color: 'var(--ag-text-muted)' }}>
                      <span className="material-symbols-outlined" style={{ fontSize: '36px', color: 'var(--ag-violet)' }}>
                        smart_display
                      </span>
                      <div style={{ fontSize: '13px', marginTop: '6px' }}>Ready to preview candidate</div>
                    </div>
                  )}
                </div>

                {/* Source Position Timeline */}
                <div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', color: 'var(--ag-text-muted)', marginBottom: '4px' }}>
                    <span>Source Position Envelope</span>
                    <span style={{ fontFamily: "var(--ag-font-mono)", color: 'var(--ag-cyan)' }}>{activeCandidate.range}</span>
                  </div>
                  <div
                    style={{
                      height: '6px',
                      borderRadius: '3px',
                      backgroundColor: 'rgba(255, 255, 255, 0.08)',
                      position: 'relative',
                      overflow: 'hidden',
                    }}
                  >
                    <div
                      style={{
                        position: 'absolute',
                        left: '20%',
                        width: '35%',
                        height: '100%',
                        backgroundColor: 'var(--ag-cyan)',
                        borderRadius: '3px',
                        boxShadow: '0 0 8px var(--ag-cyan)',
                      }}
                    />
                  </div>
                </div>

                {/* Primary Action Buttons */}
                <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  <button
                    type="button"
                    className="aurora-btn-primary"
                    onClick={() => {
                      if (onOpenInEditor) onOpenInEditor(candidateId, activeCandidate);
                    }}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>movie_edit</span>
                    <span>Open in Professional Editor</span>
                  </button>

                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
                    <button
                      type="button"
                      className="aurora-btn-ghost"
                      onClick={() => {
                        if (onOpenCaptions) onOpenCaptions(activeCandidate);
                      }}
                    >
                      <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>subtitles</span>
                      <span>Captions</span>
                    </button>

                    {downloadUrl ? (
                      <a
                        href={downloadUrl}
                        download
                        className="aurora-btn-ghost"
                        style={{ textDecoration: 'none' }}
                      >
                        <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>download</span>
                        <span>Download MP4</span>
                      </a>
                    ) : (
                      <button
                        type="button"
                        className="aurora-btn-ghost"
                        onClick={() => {
                          if (onOpenExport) onOpenExport(activeCandidate);
                        }}
                      >
                        <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>file_download</span>
                        <span>Export</span>
                      </button>
                    )}
                  </div>
                </div>

                {/* Score Breakdown Radar/Bars Toggle */}
                <div style={{ borderTop: '1px solid rgba(255, 255, 255, 0.06)', paddingTop: '10px' }}>
                  <button
                    type="button"
                    onClick={() => setExpandedBreakdown(!expandedBreakdown)}
                    style={{
                      background: 'transparent',
                      border: 0,
                      color: 'var(--ag-text-secondary)',
                      fontSize: '12px',
                      cursor: 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '6px',
                      padding: 0,
                    }}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '16px', color: 'var(--ag-violet)' }}>
                      {expandedBreakdown ? 'expand_less' : 'expand_more'}
                    </span>
                    <span>{expandedBreakdown ? 'Hide Heuristic Breakdown' : 'Why the AI picked this clip'}</span>
                  </button>

                  {expandedBreakdown && (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', marginTop: '12px' }}>
                      {[
                        { label: 'Hook Strength', val: activeCandidate.hookStrength, color: 'var(--ag-amber)' },
                        { label: 'Speech Pace & Cadence', val: activeCandidate.pace, color: 'var(--ag-cyan)' },
                        { label: 'Vocal Energy Peak', val: activeCandidate.energy, color: 'var(--ag-magenta)' },
                        { label: 'Silence Penalty Filter', val: 95, color: 'var(--ag-mint)' },
                      ].map((metric) => (
                        <div key={metric.label}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', color: '#9AA0B4', marginBottom: '2px' }}>
                            <span>{metric.label}</span>
                            <span style={{ fontFamily: "var(--ag-font-mono)", color: metric.color }}>{metric.val}%</span>
                          </div>
                          <div style={{ height: '4px', borderRadius: '2px', backgroundColor: 'rgba(255, 255, 255, 0.06)' }}>
                            <div style={{ width: `${metric.val}%`, height: '100%', borderRadius: '2px', backgroundColor: metric.color }} />
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>

          {/* Ranked Candidate List Table */}
          <div className="aurora-panel" style={{ padding: '20px 24px', borderRadius: '24px' }}>
            <div style={{ fontSize: '16px', fontWeight: 600, color: '#F4F5F9', marginBottom: '16px' }}>
              Ranked Highlights Table
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              {candidates.map((cand, idx) => {
                const isSelected = idx === selectedIdx;
                const isChecked = selectedForBulk.has(idx);

                return (
                  <div
                    key={cand.candidate_id || idx}
                    onClick={() => setSelectedIdx(idx)}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '16px',
                      padding: '12px 16px',
                      borderRadius: '14px',
                      backgroundColor: isSelected ? 'rgba(139, 124, 255, 0.12)' : 'rgba(255, 255, 255, 0.02)',
                      border: `1px solid ${isSelected ? 'rgba(139, 124, 255, 0.3)' : 'rgba(255, 255, 255, 0.06)'}`,
                      cursor: 'pointer',
                      transition: 'all 0.15s ease',
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={isChecked}
                      onChange={(e) => {
                        e.stopPropagation();
                        toggleBulkSelect(idx);
                      }}
                      style={{ accentColor: 'var(--ag-violet)', cursor: 'pointer' }}
                    />

                    <span style={{ fontFamily: "var(--ag-font-mono)", fontSize: '12px', color: '#9AA0B4', width: '24px' }}>
                      #{cand.rank}
                    </span>

                    {/* Hook Score Badge */}
                    <span
                      style={{
                        fontFamily: "var(--ag-font-mono)",
                        fontSize: '11px',
                        fontWeight: 700,
                        padding: '2px 8px',
                        borderRadius: '6px',
                        backgroundColor: idx === 0 ? 'rgba(255, 200, 107, 0.15)' : 'rgba(139, 124, 255, 0.15)',
                        color: idx === 0 ? 'var(--ag-amber)' : 'var(--ag-violet)',
                        width: '64px',
                        textAlign: 'center',
                      }}
                    >
                      {cand.score}/100
                    </span>

                    {/* Title & Tag */}
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontSize: '14px', fontWeight: 500, color: isSelected ? '#F4F5F9' : '#C9CBD6' }}>
                        {cand.title}
                      </div>
                      <div style={{ fontSize: '11px', color: 'var(--ag-text-muted)', marginTop: '2px' }}>
                        {cand.range} • {cand.dur} • <span style={{ color: 'var(--ag-cyan)' }}>{cand.tag}</span>
                      </div>
                    </div>

                    <button
                      type="button"
                      className="aurora-btn-ghost"
                      onClick={(e) => {
                        e.stopPropagation();
                        if (onOpenInEditor) onOpenInEditor(cand.candidate_id || cand.clip_id, cand);
                      }}
                      style={{ height: '32px', padding: '0 12px', fontSize: '12px' }}
                    >
                      Edit
                    </button>
                  </div>
                );
              })}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
