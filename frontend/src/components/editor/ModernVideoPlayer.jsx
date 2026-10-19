import React, { useEffect, useRef, useState, useMemo } from 'react';
import { resolveMediaStreamUrl } from '../../lib/api';
import InteractiveCanvasGizmo from './InteractiveCanvasGizmo';

function hexToRgba(hex, alpha = 1.0) {
  if (!hex || typeof hex !== 'string') return `rgba(0,0,0,${alpha})`;
  let clean = hex.replace('#', '').trim();
  if (clean.length === 3) {
    clean = clean.split('').map((c) => c + c).join('');
  }
  if (clean.length === 6) {
    const r = parseInt(clean.substring(0, 2), 16) || 0;
    const g = parseInt(clean.substring(2, 4), 16) || 0;
    const b = parseInt(clean.substring(4, 6), 16) || 0;
    return `rgba(${r}, ${g}, ${b}, ${alpha})`;
  }
  return `rgba(0,0,0,${alpha})`;
}

/**
 * Builds CSS filter string for preview approximation of FFmpeg eq and colorlevels.
 */
function buildPreviewCssFilter(colorAdjustments, effects) {
  const parts = [];
  if (colorAdjustments && colorAdjustments.enabled !== false) {
    const b = Number(colorAdjustments.brightness) || 0;
    const c = Number(colorAdjustments.contrast) !== undefined ? Number(colorAdjustments.contrast) : 1.0;
    const s = Number(colorAdjustments.saturation) !== undefined ? Number(colorAdjustments.saturation) : 1.0;

    if (b !== 0) parts.push(`brightness(${Math.round((1 + b) * 100)}%)`);
    if (c !== 1.0) parts.push(`contrast(${Math.round(c * 100)}%)`);
    if (s !== 1.0) parts.push(`saturate(${Math.round(s * 100)}%)`);

    const hi = Number(colorAdjustments.highlights) || 0;
    const sh = Number(colorAdjustments.shadows) || 0;
    if (hi !== 0 || sh !== 0) {
      parts.push(`drop-shadow(0 0 ${Math.abs(Math.round(hi * 4))}px rgba(255,255,255,${Math.max(0, hi)}))`);
    }
  }

  if (effects) {
    if (effects.grayscale) parts.push('grayscale(100%)');
    if (effects.sepia) parts.push('sepia(100%)');
    if (Number(effects.blur) > 0) parts.push(`blur(${effects.blur}px)`);
  }

  return parts.length > 0 ? parts.join(' ') : 'none';
}

export default function ModernVideoPlayer({
  project,
  playhead = 0,
  onPlayheadChange,
  isPlaying = false,
  onTogglePlay,
  selectedClipId,
  selectedTextId,
  onSelectClip,
  onSelectText,
  onUpdateClipTransform,
  onUpdateTextTransform,
  isMuted = false,
  onToggleMute,
}) {
  const videoRef = useRef(null);
  const containerRef = useRef(null);

  const [videoLoading, setVideoLoading] = useState(false);
  const [videoError, setVideoError] = useState(null);
  const [isAutoplayMuted, setIsAutoplayMuted] = useState(false);

  // Canvas aspect ratio sizing
  const aspectRatio = project?.aspect_ratio || '9:16';
  const canvasWidth = project?.width || (aspectRatio === '16:9' ? 1920 : 1080);
  const canvasHeight = project?.height || (aspectRatio === '16:9' ? 1080 : 1920);

  // Viewport display dimensions in pixels
  const { viewportWidth, viewportHeight } = useMemo(() => {
    const maxHeight = 460;
    if (aspectRatio === '16:9') {
      const w = Math.min(640, maxHeight * (16 / 9));
      return { viewportWidth: Math.round(w), viewportHeight: Math.round(w * (9 / 16)) };
    } else if (aspectRatio === '1:1') {
      return { viewportWidth: maxHeight, viewportHeight: maxHeight };
    } else if (aspectRatio === '4:5') {
      const w = Math.round(maxHeight * (4 / 5));
      return { viewportWidth: w, viewportHeight: maxHeight };
    }
    // Default 9:16
    const w = Math.round(maxHeight * (9 / 16));
    return { viewportWidth: w, viewportHeight: maxHeight };
  }, [aspectRatio]);

  // Find active top video clip at playhead
  const activeClip = useMemo(() => {
    if (!project || !Array.isArray(project.clips)) return null;
    const sortedTracks = [...(project.tracks || [])].sort((a, b) => (b.z_order || 0) - (a.z_order || 0));

    for (const track of sortedTracks) {
      if (track.muted || track.track_type !== 'video') continue;
      const match = project.clips.find((c) => {
        if (c.track_id !== track.track_id) return false;
        const start = Number(c.timeline_start) || 0;
        const dur = Number(c.duration) || 0;
        return playhead >= start && playhead < start + dur;
      });
      if (match) return match;
    }
    return null;
  }, [project, playhead]);

  // Find media asset for active clip
  const activeAsset = useMemo(() => {
    if (!activeClip || !project?.media_pool) return null;
    return project.media_pool.find((a) => a.source_id === activeClip.source_id);
  }, [activeClip, project]);

  // Active and selected text elements for preview rendering
  const displayedTextElements = useMemo(() => {
    if (!project || !Array.isArray(project.text_elements)) return [];
    const map = new Map();

    // 1. Text elements active at current playhead position
    for (const elem of project.text_elements) {
      const start = Number(elem.timeline_start) || 0;
      const dur = Math.max(0.1, Number(elem.duration) || 1);
      if (playhead >= start && playhead < start + dur) {
        map.set(elem.element_id, { ...elem, isCurrentlyActive: true });
      }
    }

    // 2. Currently selected text element (always visible in preview while selected for editing)
    if (selectedTextId) {
      const sel = project.text_elements.find((t) => t.element_id === selectedTextId);
      if (sel && !map.has(sel.element_id)) {
        map.set(sel.element_id, { ...sel, isCurrentlyActive: false, isGhost: true });
      }
    }

    return Array.from(map.values());
  }, [project?.text_elements, playhead, selectedTextId]);

  // Stream URL for active asset
  const streamUrl = useMemo(() => {
    if (!activeAsset) return '';
    return resolveMediaStreamUrl(activeAsset.stream_url || activeAsset.source_id);
  }, [activeAsset]);

  // Current media offset in seconds inside the source video
  const targetMediaTime = useMemo(() => {
    if (!activeClip) return 0;
    const clipOffset = Math.max(0, playhead - (Number(activeClip.timeline_start) || 0));
    return (Number(activeClip.source_start) || Number(activeClip.source_in) || 0) + clipOffset;
  }, [activeClip, playhead]);

  // Control video play / pause state
  useEffect(() => {
    const video = videoRef.current;
    if (!video || !streamUrl) return;

    if (isPlaying) {
      const playPromise = video.play();
      if (playPromise !== undefined) {
        playPromise.catch((err) => {
          if (err.name === 'NotAllowedError') {
            console.warn('[ModernVideoPlayer] Autoplay prevented; falling back to muted playback.');
            setIsAutoplayMuted(true);
            video.muted = true;
            video.play().catch((e) => {
              if (e.name !== 'AbortError') console.warn('[ModernVideoPlayer] Muted playback failed:', e);
            });
          } else if (err.name !== 'AbortError') {
            console.warn('[ModernVideoPlayer] Playback failed:', err);
          }
        });
      }
    } else {
      video.pause();
    }
  }, [isPlaying, streamUrl]);

  // Sync video time when seeking or pausing
  useEffect(() => {
    const video = videoRef.current;
    if (!video || !activeClip) return;

    video.volume = Math.max(0, Math.min(1, activeClip.volume !== undefined ? activeClip.volume : 1.0));
    video.muted = !!activeClip.muted || isMuted || isAutoplayMuted;

    if (!isPlaying) {
      if (Math.abs(video.currentTime - targetMediaTime) > 0.02) {
        video.currentTime = targetMediaTime;
      }
    } else {
      // If playing but user clicked far away on timeline, seek video
      if (Math.abs(video.currentTime - targetMediaTime) > 0.4) {
        video.currentTime = targetMediaTime;
      }
    }
  }, [targetMediaTime, isPlaying, activeClip, isMuted, isAutoplayMuted]);

  // High-frequency media clock: synchronize timeline playhead to video playback
  useEffect(() => {
    const video = videoRef.current;
    if (!video || !isPlaying || !activeClip) return;

    let animId = null;

    const syncPlaybackClock = () => {
      if (!video || video.paused || video.ended) return;

      const sourceIn = Number(activeClip.source_start) || Number(activeClip.source_in) || 0;
      const sourceOut = Number(activeClip.source_end) || Number(activeClip.source_out) || Infinity;

      // Handle reaching source out boundary
      if (video.currentTime >= sourceOut - 0.02) {
        const clipEndTimeline = (Number(activeClip.timeline_start) || 0) + (Number(activeClip.duration) || (sourceOut - sourceIn));
        onPlayheadChange?.(clipEndTimeline);
        return;
      }

      const currentTimelinePos = (Number(activeClip.timeline_start) || 0) + (video.currentTime - sourceIn);
      onPlayheadChange?.(Math.max(0, currentTimelinePos));

      animId = requestAnimationFrame(syncPlaybackClock);
    };

    animId = requestAnimationFrame(syncPlaybackClock);

    return () => {
      if (animId) cancelAnimationFrame(animId);
    };
  }, [isPlaying, activeClip, onPlayheadChange]);

  // Fallback video timeupdate handler
  const handleTimeUpdate = () => {
    const video = videoRef.current;
    if (!video || !activeClip || !isPlaying) return;

    const sourceIn = Number(activeClip.source_start) || Number(activeClip.source_in) || 0;
    const sourceOut = Number(activeClip.source_end) || Number(activeClip.source_out) || Infinity;

    if (video.currentTime >= sourceOut) {
      const clipEndTimeline = (Number(activeClip.timeline_start) || 0) + (Number(activeClip.duration) || (sourceOut - sourceIn));
      onPlayheadChange?.(clipEndTimeline);
      return;
    }

    const currentTimelinePos = (Number(activeClip.timeline_start) || 0) + (video.currentTime - sourceIn);
    onPlayheadChange?.(Math.max(0, currentTimelinePos));
  };

  // Selected element for gizmo
  const selectedTextElem = useMemo(() => {
    if (!selectedTextId || !project?.text_elements) return null;
    return project.text_elements.find((t) => t.element_id === selectedTextId);
  }, [selectedTextId, project]);

  const selectedClipElem = useMemo(() => {
    if (!selectedClipId || !project?.clips) return null;
    return project.clips.find((c) => c.clip_id === selectedClipId);
  }, [selectedClipId, project]);

  const gizmoElement = selectedTextElem || selectedClipElem;
  const gizmoType = selectedTextElem ? 'text' : 'clip';

  const handleGizmoUpdate = (changes) => {
    if (selectedTextElem) {
      onUpdateTextTransform?.(selectedTextElem.element_id, changes);
    } else if (selectedClipElem) {
      onUpdateClipTransform?.(selectedClipElem.clip_id, changes);
    }
  };

  // Visual filter for active clip
  const clipFilter = useMemo(() => {
    if (!activeClip) return 'none';
    return buildPreviewCssFilter(activeClip.color_adjustments, activeClip.effects);
  }, [activeClip]);

  return (
    <div
      ref={containerRef}
      className="modern-editor-viewport-wrapper"
      style={{
        width: `${viewportWidth}px`,
        height: `${viewportHeight}px`,
      }}
      onClick={(e) => {
        if (isAutoplayMuted) {
          setIsAutoplayMuted(false);
          if (videoRef.current) videoRef.current.muted = false;
          onToggleMute?.(false);
        }
        if (e.target === containerRef.current || e.target.classList.contains('preview-video-element')) {
          onSelectClip?.(null);
          onSelectText?.(null);
        }
      }}
    >
      {/* Video Element */}
      {streamUrl ? (
        <video
          ref={videoRef}
          src={streamUrl}
          className="preview-video-element"
          style={{
            width: '100%',
            height: '100%',
            objectFit: activeClip?.effects?.fitting_mode || 'cover',
            filter: clipFilter,
            display: 'block',
          }}
          onTimeUpdate={handleTimeUpdate}
          onWaiting={() => setVideoLoading(true)}
          onPlaying={() => setVideoLoading(false)}
          onError={() => setVideoError('Error streaming media source.')}
          playsInline
        />
      ) : (
        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            color: 'var(--ed-text-muted)',
            fontSize: '12px',
            textAlign: 'center',
            padding: '16px',
          }}
        >
          <div style={{ fontSize: '28px', marginBottom: '8px', opacity: 0.4 }}>🎬</div>
          <div>Empty Timeline Track</div>
          <div style={{ fontSize: '10px', marginTop: '4px', opacity: 0.6 }}>
            Add media from the bin below to start preview
          </div>
        </div>
      )}

      {/* Autoplay Muted Fallback Badge */}
      {isAutoplayMuted && (
        <button
          type="button"
          data-testid="autoplay-unmute-badge"
          onClick={(e) => {
            e.stopPropagation();
            setIsAutoplayMuted(false);
            if (videoRef.current) {
              videoRef.current.muted = false;
            }
            onToggleMute?.(false);
          }}
          style={{
            position: 'absolute',
            bottom: '12px',
            left: '12px',
            zIndex: 35,
            background: 'rgba(15, 23, 42, 0.92)',
            border: '1px solid rgba(244, 63, 94, 0.6)',
            borderRadius: '20px',
            color: '#ffffff',
            padding: '5px 12px',
            fontSize: '11px',
            fontWeight: '600',
            cursor: 'pointer',
            display: 'flex',
            alignItems: 'center',
            gap: '6px',
            backdropFilter: 'blur(4px)',
            boxShadow: '0 2px 10px rgba(0,0,0,0.6)',
            pointerEvents: 'auto',
          }}
          title="Autoplay was muted by browser policy. Click to enable audio."
        >
          <span style={{ fontSize: '13px' }}>🔇</span> Click to Unmute
        </button>
      )}

      {/* Text & Caption Overlays */}
      {displayedTextElements.map((elem) => {
        const isSelected = elem.element_id === selectedTextId;
        const scale = Number(elem.scale) || 1.0;
        const rot = Number(elem.rotation) || 0;
        const px = Number(elem.position_x) || 0;
        const py = Number(elem.position_y) || 0;

        const screenX = (viewportWidth / 2) + px * (viewportWidth / canvasWidth);
        const screenY = (viewportHeight / 2) + py * (viewportHeight / canvasHeight);

        // Responsive font scaling with guaranteed readability floor
        const rawFontSize = Number(elem.font_size) || 48;
        const scaleFactor = Math.max(viewportWidth / canvasWidth, viewportHeight / canvasHeight);
        const previewFontSize = Math.max(14, Math.round(rawFontSize * scaleFactor * 1.5));

        const textColor = elem.color || '#FFFFFF';
        const bgOpacity = elem.background_opacity !== undefined ? Number(elem.background_opacity) : 0.6;
        const bgColor = hexToRgba(elem.background_color || '#000000', bgOpacity);
        const outlineW = Number(elem.outline_width) || 2;
        const outlineCol = elem.outline_color || '#000000';

        // Ghost indicator when element is selected but playhead is outside duration
        const isGhost = !!elem.isGhost;
        const textOpacity = (elem.opacity !== undefined ? Number(elem.opacity) : 1.0) * (isGhost ? 0.8 : 1.0);

        return (
          <div
            key={elem.element_id}
            data-testid={`preview-text-${elem.element_id}`}
            className={`preview-text-element ${isSelected ? 'selected' : ''} ${isGhost ? 'ghost-preview' : ''}`}
            style={{
              position: 'absolute',
              left: `${screenX}px`,
              top: `${screenY}px`,
              transform: `translate(-50%, -50%) rotate(${rot}deg) scale(${scale})`,
              fontFamily: elem.font_family || 'Arial, sans-serif',
              fontSize: `${previewFontSize}px`,
              fontWeight: elem.font_weight || 'bold',
              fontStyle: elem.italic ? 'italic' : 'normal',
              color: textColor,
              opacity: textOpacity,
              backgroundColor: bgOpacity > 0 ? bgColor : 'transparent',
              padding: bgOpacity > 0 ? '4px 10px' : '2px 4px',
              borderRadius: '4px',
              border: isGhost ? '1px dashed rgba(236, 72, 153, 0.8)' : 'none',
              textShadow: outlineW > 0
                ? `0 0 ${outlineW}px ${outlineCol}, 0 0 ${outlineW * 2}px ${outlineCol}`
                : '0 1px 3px rgba(0,0,0,0.85)',
              cursor: 'pointer',
              whiteSpace: 'pre-wrap',
              textAlign: elem.alignment || 'center',
              userSelect: 'none',
              zIndex: isSelected ? 24 : 20,
              pointerEvents: 'auto',
              boxSizing: 'border-box',
              lineHeight: 1.25,
            }}
            onClick={(e) => {
              e.stopPropagation();
              onSelectText?.(elem.element_id);
            }}
          >
            {elem.text || 'Caption'}
          </div>
        );
      })}

      {/* Interactive Transform Gizmo (Phase 5.2) */}
      <InteractiveCanvasGizmo
        selectedElement={gizmoElement}
        elementType={gizmoType}
        viewportWidth={viewportWidth}
        viewportHeight={viewportHeight}
        canvasWidth={canvasWidth}
        canvasHeight={canvasHeight}
        onUpdateTransform={handleGizmoUpdate}
      />
    </div>
  );
}
