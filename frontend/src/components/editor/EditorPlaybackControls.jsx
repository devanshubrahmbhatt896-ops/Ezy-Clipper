import React from 'react';

function formatTimecode(seconds) {
  const s = Math.max(0, Number(seconds) || 0);
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const secs = Math.floor(s % 60);
  const ms = Math.floor((s % 1) * 100);

  const pad = (n) => String(n).padStart(2, '0');
  if (hrs > 0) {
    return `${pad(hrs)}:${pad(mins)}:${pad(secs)}.${pad(ms)}`;
  }
  return `${pad(mins)}:${pad(secs)}.${pad(ms)}`;
}

export default function EditorPlaybackControls({
  playhead = 0,
  duration = 30,
  isPlaying = false,
  onTogglePlay,
  onSeek,
  loop = false,
  onToggleLoop,
  fps = 30,
  isMuted = false,
  onToggleMute,
}) {
  const frameDuration = 1 / Math.max(1, fps);

  const handleStepBack = () => {
    onSeek?.(Math.max(0, playhead - frameDuration));
  };

  const handleStepForward = () => {
    onSeek?.(Math.min(duration, playhead + frameDuration));
  };

  const handleJumpStart = () => {
    onSeek?.(0);
  };

  const handleJumpEnd = () => {
    onSeek?.(duration);
  };

  return (
    <div className="modern-editor-controls-bar">
      {/* Timecode */}
      <div className="timecode-display" title="Current Playhead / Total Timeline Duration">
        {formatTimecode(playhead)} <span style={{ opacity: 0.5 }}>/</span> {formatTimecode(duration)}
      </div>

      <div style={{ height: '16px', width: '1px', backgroundColor: 'var(--ed-border)' }} />

      {/* Navigation Buttons */}
      <button
        className="ed-btn ed-btn-ghost"
        style={{ padding: '4px 8px' }}
        onClick={handleJumpStart}
        title="Jump to Start (Home)"
      >
        ⏮
      </button>

      <button
        className="ed-btn ed-btn-ghost"
        style={{ padding: '4px 8px' }}
        onClick={handleStepBack}
        title="Step 1 Frame Back (←)"
      >
        ◀
      </button>

      <button
        className="ed-btn ed-btn-primary"
        style={{ width: '42px', height: '30px', padding: 0 }}
        onClick={onTogglePlay}
        title={isPlaying ? 'Pause (Space)' : 'Play (Space)'}
      >
        {isPlaying ? '⏸' : '▶'}
      </button>

      <button
        className="ed-btn ed-btn-ghost"
        style={{ padding: '4px 8px' }}
        onClick={handleStepForward}
        title="Step 1 Frame Forward (→)"
      >
        ▶
      </button>

      <button
        className="ed-btn ed-btn-ghost"
        style={{ padding: '4px 8px' }}
        onClick={handleJumpEnd}
        title="Jump to End (End)"
      >
        ⏭
      </button>

      <div style={{ height: '16px', width: '1px', backgroundColor: 'var(--ed-border)' }} />

      {/* Loop toggle */}
      <button
        className={`ed-btn ed-btn-ghost ${loop ? 'active' : ''}`}
        style={{ padding: '4px 8px', color: loop ? 'var(--ed-cyan)' : 'var(--ed-text-muted)' }}
        onClick={onToggleLoop}
        title="Toggle Loop Playback"
      >
        🔁
      </button>

      {/* Audio mute / unmute toggle */}
      {onToggleMute && (
        <button
          className={`ed-btn ed-btn-ghost ${isMuted ? 'active' : ''}`}
          style={{ padding: '4px 8px', color: isMuted ? 'var(--ed-rose, #f43f5e)' : 'var(--ed-text-muted)' }}
          onClick={onToggleMute}
          title={isMuted ? 'Unmute Audio (M)' : 'Mute Audio (M)'}
          data-testid="audio-toggle-btn"
        >
          {isMuted ? '🔇' : '🔊'}
        </button>
      )}
    </div>
  );
}
