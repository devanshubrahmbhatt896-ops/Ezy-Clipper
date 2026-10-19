import React, { useState, useEffect, useRef, useCallback } from 'react';

function formatTimecode(seconds) {
  if (seconds == null || isNaN(seconds)) return '00:00.00';
  const clamped = Math.max(0, seconds);
  const m = Math.floor(clamped / 60);
  const s = Math.floor(clamped % 60);
  const cs = Math.floor((clamped % 1) * 100);
  const mm = m < 10 ? `0${m}` : `${m}`;
  const ss = s < 10 ? `0${s}` : `${s}`;
  const ccs = cs < 10 ? `0${cs}` : `${cs}`;
  return `${mm}:${ss}.${ccs}`;
}

export function TimelineTrimmer({
  clip,
  sourceDuration = 60,
  videoRef,
  segments = [],
  onSaveTrim,
  isRendering = false,
  renderError = null,
  renderSuccess = null,
}) {
  const origStart = clip?.start_seconds ?? 0.0;
  const origEnd = clip?.end_seconds ?? (origStart + 10.0);

  const [trimStart, setTrimStart] = useState(origStart);
  const [trimEnd, setTrimEnd] = useState(origEnd);
  const [playhead, setPlayhead] = useState(origStart);

  // Undo / Redo History Stack
  const [history, setHistory] = useState([[origStart, origEnd]]);
  const [historyIdx, setHistoryIdx] = useState(0);

  const trackRef = useRef(null);
  const canvasRef = useRef(null);
  const draggingRef = useRef(null); // 'start' | 'end' | 'playhead'

  const minDuration = 1.0;
  const maxBound = Math.max(sourceDuration || 60, trimEnd + 5);


  // Push new state to history
  const pushHistory = useCallback((newS, newE) => {
    setHistory((prev) => {
      const sliced = prev.slice(0, historyIdx + 1);
      // Avoid duplicate consecutive entries
      const last = sliced[sliced.length - 1];
      if (last && Math.abs(last[0] - newS) < 0.01 && Math.abs(last[1] - newE) < 0.01) {
        return prev;
      }
      return [...sliced, [newS, newE]];
    });
    setHistoryIdx((prev) => prev + 1);
  }, [historyIdx]);

  // Undo / Redo handlers
  const handleUndo = useCallback(() => {
    if (historyIdx > 0) {
      const prevIdx = historyIdx - 1;
      const [s, e] = history[prevIdx];
      setTrimStart(s);
      setTrimEnd(e);
      setHistoryIdx(prevIdx);
      if (videoRef?.current) {
        videoRef.current.currentTime = 0;
      }
    }
  }, [historyIdx, history, videoRef]);

  const handleRedo = useCallback(() => {
    if (historyIdx < history.length - 1) {
      const nextIdx = historyIdx + 1;
      const [s, e] = history[nextIdx];
      setTrimStart(s);
      setTrimEnd(e);
      setHistoryIdx(nextIdx);
      if (videoRef?.current) {
        videoRef.current.currentTime = 0;
      }
    }
  }, [historyIdx, history, videoRef]);

  // Keyboard accessibility: Ctrl+Z / Ctrl+Y
  useEffect(() => {
    const handleKeyDown = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'z') {
        if (e.shiftKey) {
          e.preventDefault();
          handleRedo();
        } else {
          e.preventDefault();
          handleUndo();
        }
      } else if ((e.ctrlKey || e.metaKey) && e.key === 'y') {
        e.preventDefault();
        handleRedo();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [handleUndo, handleRedo]);

  // Track video playhead updates
  useEffect(() => {
    const vid = videoRef?.current;
    if (!vid) return;

    const onTimeUpdate = () => {
      // Map clip relative time to absolute time
      const absTime = trimStart + vid.currentTime;
      setPlayhead(absTime);
    };

    vid.addEventListener('timeupdate', onTimeUpdate);
    return () => vid.removeEventListener('timeupdate', onTimeUpdate);
  }, [videoRef, trimStart]);

  // Draw speech-aligned waveform on canvas
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const width = canvas.width;
    const height = canvas.height;

    ctx.clearRect(0, 0, width, height);

    // Compute synthetic / segment speech density bars
    const barsCount = 120;
    const barWidth = width / barsCount;

    for (let i = 0; i < barsCount; i++) {
      const t = (i / barsCount) * maxBound;
      // Check if speech occurs at time t
      let speechDensity = 0.15; // baseline noise
      for (const seg of segments) {
        if (t >= seg.start && t <= seg.end) {
          speechDensity = 0.8;
          // check word boundary peak
          if (Array.isArray(seg.words)) {
            for (const w of seg.words) {
              if (Math.abs(t - w.start) < 0.2 || Math.abs(t - w.end) < 0.2) {
                speechDensity = 0.95;
                break;
              }
            }
          }
          break;
        }
      }

      // Add slight rhythmic pseudo-variance for authentic sound visual
      const variance = Math.sin(i * 1.3) * 0.15 + Math.cos(i * 0.7) * 0.1;
      const finalAmp = Math.max(0.1, Math.min(1.0, speechDensity + variance));
      const barH = finalAmp * (height * 0.8);
      const y = (height - barH) / 2;

      // Highlight active trimmed range
      const isInTrim = t >= trimStart && t <= trimEnd;
      if (isInTrim) {
        ctx.fillStyle = '#06b6d4'; // bright cyan inside trim window
      } else {
        ctx.fillStyle = '#334155'; // muted slate outside trim window
      }

      ctx.fillRect(i * barWidth + 1, y, Math.max(1, barWidth - 1.5), barH);
    }
  }, [segments, trimStart, trimEnd, maxBound]);

  // Dragging logic
  const handlePointerDown = (type) => (e) => {
    e.preventDefault();
    draggingRef.current = type;
    window.addEventListener('pointermove', handlePointerMove);
    window.addEventListener('pointerup', handlePointerUp);
  };

  const getTimeFromEvent = (e) => {
    if (!trackRef.current) return 0;
    const rect = trackRef.current.getBoundingClientRect();
    const x = Math.max(0, Math.min(rect.width, e.clientX - rect.left));
    const fraction = x / rect.width;
    return fraction * maxBound;
  };

  const handlePointerMove = (e) => {
    if (!draggingRef.current) return;
    const t = getTimeFromEvent(e);

    if (draggingRef.current === 'start') {
      const clamped = Math.max(0, Math.min(trimEnd - minDuration, Math.round(t * 10) / 10));
      setTrimStart(clamped);
      if (videoRef?.current) {
        videoRef.current.currentTime = 0;
      }
    } else if (draggingRef.current === 'end') {
      const clamped = Math.min(maxBound, Math.max(trimStart + minDuration, Math.round(t * 10) / 10));
      setTrimEnd(clamped);
    } else if (draggingRef.current === 'playhead') {
      const clamped = Math.max(trimStart, Math.min(trimEnd, t));
      setPlayhead(clamped);
      if (videoRef?.current) {
        videoRef.current.currentTime = Math.max(0, clamped - trimStart);
      }
    }
  };

  const handlePointerUp = () => {
    if (draggingRef.current === 'start' || draggingRef.current === 'end') {
      pushHistory(trimStart, trimEnd);
    }
    draggingRef.current = null;
    window.removeEventListener('pointermove', handlePointerMove);
    window.removeEventListener('pointerup', handlePointerUp);
  };

  // Nudge Helpers
  const nudgeStart = (delta) => {
    const next = Math.max(0, Math.min(trimEnd - minDuration, Math.round((trimStart + delta) * 10) / 10));
    setTrimStart(next);
    pushHistory(next, trimEnd);
    if (videoRef?.current) {
      videoRef.current.currentTime = 0;
    }
  };

  const nudgeEnd = (delta) => {
    const next = Math.min(maxBound, Math.max(trimStart + minDuration, Math.round((trimEnd + delta) * 10) / 10));
    setTrimEnd(next);
    pushHistory(trimStart, next);
  };

  const handleReset = () => {
    setTrimStart(origStart);
    setTrimEnd(origEnd);
    pushHistory(origStart, origEnd);
    if (videoRef?.current) {
      videoRef.current.currentTime = 0;
    }
  };

  // Validation
  const currentDuration = trimEnd - trimStart;
  const isTooShort = currentDuration < minDuration;
  const isOutOfRange = trimStart < 0 || trimEnd > maxBound;
  const isModified = Math.abs(trimStart - origStart) > 0.05 || Math.abs(trimEnd - origEnd) > 0.05;
  const canSave = !isTooShort && !isOutOfRange && !isRendering && isModified;

  // Percentage calculations for rendering visual markers
  const startPct = (trimStart / maxBound) * 100;
  const endPct = (trimEnd / maxBound) * 100;
  const playheadPct = Math.max(startPct, Math.min(endPct, (playhead / maxBound) * 100));

  return (
    <div className="timeline-trimmer-card" role="region" aria-label="Timeline Trimmer">
      <header className="trimmer-header">
        <div className="trimmer-title-group">
          <span className="material-symbols-outlined trimmer-icon">tune</span>
          <span className="trimmer-title">Timeline Trimmer & Waveform</span>
          {isModified && <span className="trimmer-badge modified">Trimmed</span>}
        </div>

        <div className="trimmer-history-actions">
          <button
            type="button"
            className="btn-trimmer-icon"
            onClick={handleUndo}
            disabled={historyIdx === 0 || isRendering}
            title="Undo Trim (Ctrl+Z)"
            aria-label="Undo Trim"
          >
            <span className="material-symbols-outlined">undo</span>
          </button>
          <button
            type="button"
            className="btn-trimmer-icon"
            onClick={handleRedo}
            disabled={historyIdx >= history.length - 1 || isRendering}
            title="Redo Trim (Ctrl+Y)"
            aria-label="Redo Trim"
          >
            <span className="material-symbols-outlined">redo</span>
          </button>
          <button
            type="button"
            className="btn-trimmer-subtle"
            onClick={handleReset}
            disabled={!isModified || isRendering}
            title="Reset to Original Window"
          >
            Reset
          </button>
        </div>
      </header>

      {/* Interactive Time Track & Waveform */}
      <div className="trimmer-track-container">
        <div
          ref={trackRef}
          className="trimmer-track"
          onPointerDown={handlePointerDown('playhead')}
        >
          {/* Waveform Canvas */}
          <canvas
            ref={canvasRef}
            className="trimmer-waveform-canvas"
            width={600}
            height={44}
          />

          {/* Active Highlight Band */}
          <div
            className="trimmer-active-band"
            style={{
              left: `${startPct}%`,
              width: `${Math.max(0, endPct - startPct)}%`,
            }}
          />

          {/* Left / Start Handle */}
          <div
            className="trimmer-handle handle-start"
            style={{ left: `${startPct}%` }}
            onPointerDown={handlePointerDown('start')}
            role="slider"
            aria-valuenow={trimStart}
            aria-valuemin={0}
            aria-valuemax={trimEnd - minDuration}
            aria-label="Clip Start Handle"
            tabIndex={0}
          >
            <div className="handle-grip" />
            <span className="handle-tag">{formatTimecode(trimStart)}</span>
          </div>

          {/* Right / End Handle */}
          <div
            className="trimmer-handle handle-end"
            style={{ left: `${endPct}%` }}
            onPointerDown={handlePointerDown('end')}
            role="slider"
            aria-valuenow={trimEnd}
            aria-valuemin={trimStart + minDuration}
            aria-valuemax={maxBound}
            aria-label="Clip End Handle"
            tabIndex={0}
          >
            <div className="handle-grip" />
            <span className="handle-tag">{formatTimecode(trimEnd)}</span>
          </div>

          {/* Playhead Scrubber */}
          <div
            className="trimmer-playhead"
            style={{ left: `${playheadPct}%` }}
          />
        </div>

        {/* Time Ruler Labels */}
        <div className="trimmer-ruler-labels">
          <span>00:00.00</span>
          <span>{formatTimecode(maxBound / 2)}</span>
          <span>{formatTimecode(maxBound)}</span>
        </div>
      </div>

      {/* Timecode & Nudge Controls */}
      <div className="trimmer-controls-grid">
        <div className="timecode-col">
          <label className="timecode-label">Clip Start</label>
          <div className="timecode-value-box">{formatTimecode(trimStart)}</div>
          <div className="nudge-btn-row">
            <button type="button" className="btn-nudge" onClick={() => nudgeStart(-1.0)} disabled={isRendering}>-1s</button>
            <button type="button" className="btn-nudge" onClick={() => nudgeStart(-0.1)} disabled={isRendering}>-0.1s</button>
            <button type="button" className="btn-nudge" onClick={() => nudgeStart(0.1)} disabled={isRendering}>+0.1s</button>
            <button type="button" className="btn-nudge" onClick={() => nudgeStart(1.0)} disabled={isRendering}>+1s</button>
          </div>
        </div>

        <div className="timecode-col center-metric">
          <label className="timecode-label">Trimmed Duration</label>
          <div className={`metric-duration ${isTooShort ? 'invalid' : ''}`}>
            {currentDuration.toFixed(1)}s
          </div>
          <span className="metric-limit-caption">Min: {minDuration.toFixed(1)}s • Source: {sourceDuration.toFixed(1)}s</span>
        </div>

        <div className="timecode-col">
          <label className="timecode-label">Clip End</label>
          <div className="timecode-value-box">{formatTimecode(trimEnd)}</div>
          <div className="nudge-btn-row">
            <button type="button" className="btn-nudge" onClick={() => nudgeEnd(-1.0)} disabled={isRendering}>-1s</button>
            <button type="button" className="btn-nudge" onClick={() => nudgeEnd(-0.1)} disabled={isRendering}>-0.1s</button>
            <button type="button" className="btn-nudge" onClick={() => nudgeEnd(0.1)} disabled={isRendering}>+0.1s</button>
            <button type="button" className="btn-nudge" onClick={() => nudgeEnd(1.0)} disabled={isRendering}>+1s</button>
          </div>
        </div>
      </div>

      {/* Warnings & Messages */}
      {isTooShort && (
        <div className="trimmer-warning-box">
          <span className="material-symbols-outlined">warning</span>
          <span>Clip duration must be at least {minDuration.toFixed(1)} seconds.</span>
        </div>
      )}

      {renderError && (
        <div className="trimmer-error-box">
          <span className="material-symbols-outlined">error</span>
          <span>{renderError}</span>
        </div>
      )}

      {renderSuccess && (
        <div className="trimmer-success-box">
          <span className="material-symbols-outlined">check_circle</span>
          <span>{renderSuccess}</span>
        </div>
      )}

      {/* Apply / Re-render Action Button */}
      <footer className="trimmer-footer">
        <button
          type="button"
          className="btn-apply-trim"
          disabled={!canSave}
          onClick={() => onSaveTrim(trimStart, trimEnd)}
        >
          {isRendering ? (
            <>
              <div className="spinner-subtle" />
              <span>Re-rendering Trimmed Clip with FFmpeg...</span>
            </>
          ) : (
            <>
              <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>content_cut</span>
              <span>Apply Trim & Re-render Clip</span>
            </>
          )}
        </button>
      </footer>
    </div>
  );
}
export default TimelineTrimmer;
