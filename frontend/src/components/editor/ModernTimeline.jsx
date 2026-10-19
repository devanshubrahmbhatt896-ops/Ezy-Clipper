import React, { useRef, useState, useEffect, useMemo, useCallback } from 'react';
import WaveformRenderer from './WaveformRenderer';
import { resolveMediaStreamUrl } from '../../lib/api';

export default function ModernTimeline({
  project,
  playhead = 0,
  onPlayheadChange,
  selectedClipId,
  selectedTextId,
  onSelectClip,
  onSelectText,
  onMoveClip,
  onTrimClip,
  onSplitClip,
  onDuplicateClip,
  onDeleteClip,
  onMoveText,
  onTrimText,
  onSplitText,
  onDuplicateText,
  onDeleteText,
  onAddText,
  zoomLevel = 1.0,
  onZoomChange,
  isPlaying,
  onTogglePlay,
  snapEnabled = true,
  onToggleSnap,
}) {
  const timelineViewportRef = useRef(null);
  const [isScrubbing, setIsScrubbing] = useState(false);
  const [dragState, setDragState] = useState(null);

  // Pixels per second
  const pps = Math.max(15, Math.min(250, 50 * zoomLevel));

  // Compute total timeline length
  const totalDuration = useMemo(() => {
    let maxEnd = 30;
    if (project && Array.isArray(project.clips)) {
      for (const c of project.clips) {
        const end = (Number(c.timeline_start) || 0) + (Number(c.duration) || 0);
        if (end > maxEnd) maxEnd = end;
      }
    }
    if (project && Array.isArray(project.text_elements)) {
      for (const t of project.text_elements) {
        const end = (Number(t.timeline_start) || 0) + (Number(t.duration) || 0);
        if (end > maxEnd) maxEnd = end;
      }
    }
    return maxEnd + 15; // buffer for dragging
  }, [project]);

  const timelineWidth = Math.max(900, totalDuration * pps);

  // Ruler tick marks
  const rulerTicks = useMemo(() => {
    const ticks = [];
    const step = zoomLevel >= 2 ? 1 : zoomLevel >= 0.8 ? 5 : 10;
    for (let t = 0; t <= totalDuration; t += step) {
      ticks.push(t);
    }
    return ticks;
  }, [totalDuration, zoomLevel]);

  // Scrubbing on Ruler
  const handleRulerMouseDown = (e) => {
    const rect = timelineViewportRef.current?.getBoundingClientRect();
    if (!rect) return;

    const scrollLeft = timelineViewportRef.current.scrollLeft || 0;
    const clickX = e.clientX - rect.left + scrollLeft;
    const targetSeconds = Math.max(0, clickX / pps);
    onPlayheadChange?.(targetSeconds);
    setIsScrubbing(true);
  };

  // Magnetic snap helper
  const applySnapping = useCallback(
    (targetSeconds, excludeClipId = null) => {
      if (!snapEnabled) return targetSeconds;
      const snapThresholdSec = 8 / pps; // 8 screen pixels
      const snapPoints = [0, playhead];

      if (project?.clips) {
        for (const c of project.clips) {
          if (c.clip_id === excludeClipId) continue;
          const s = Number(c.timeline_start) || 0;
          const e = s + (Number(c.duration) || 0);
          snapPoints.push(s, e);
        }
      }

      for (const sp of snapPoints) {
        if (Math.abs(targetSeconds - sp) < snapThresholdSec) {
          return sp;
        }
      }
      return targetSeconds;
    },
    [snapEnabled, pps, playhead, project]
  );

  // Drag listeners
  useEffect(() => {
    const handleMouseMove = (e) => {
      if (isScrubbing && timelineViewportRef.current) {
        const rect = timelineViewportRef.current.getBoundingClientRect();
        const scrollLeft = timelineViewportRef.current.scrollLeft || 0;
        const currentX = e.clientX - rect.left + scrollLeft;
        const targetSeconds = Math.max(0, currentX / pps);
        onPlayheadChange?.(targetSeconds);
      } else if (dragState) {
        const deltaPx = e.clientX - dragState.initialX;
        const deltaSeconds = deltaPx / pps;

        if (dragState.type === 'move-clip') {
          let newStart = Math.max(0, dragState.initialTimelineStart + deltaSeconds);
          newStart = applySnapping(newStart, dragState.clipId);
          onMoveClip?.(dragState.clipId, newStart);
        } else if (dragState.type === 'trim-start-clip') {
          const newSourceStart = Math.max(0, dragState.initialSourceStart + deltaSeconds);
          onTrimClip?.(dragState.clipId, { newSourceStart });
        } else if (dragState.type === 'trim-end-clip') {
          const newSourceEnd = Math.max(
            dragState.initialSourceStart + 0.1,
            dragState.initialSourceEnd + deltaSeconds
          );
          onTrimClip?.(dragState.clipId, { newSourceEnd });
        } else if (dragState.type === 'move-text') {
          let newStart = Math.max(0, dragState.initialTimelineStart + deltaSeconds);
          newStart = applySnapping(newStart);
          onMoveText?.(dragState.textId, newStart);
        } else if (dragState.type === 'trim-end-text') {
          const newDur = Math.max(0.2, dragState.initialDuration + deltaSeconds);
          onTrimText?.(dragState.textId, newDur);
        }
      }
    };

    const handleMouseUp = () => {
      setIsScrubbing(false);
      setDragAction(null);
    };

    const setDragAction = (val) => setDragState(val);

    window.addEventListener('mousemove', handleMouseMove);
    window.addEventListener('mouseup', handleMouseUp);
    return () => {
      window.removeEventListener('mousemove', handleMouseMove);
      window.removeEventListener('mouseup', handleMouseUp);
    };
  }, [isScrubbing, dragState, pps, applySnapping, onPlayheadChange, onMoveClip, onTrimClip, onMoveText, onTrimText]);

  // Tracks list with guaranteed text track support
  const tracks = useMemo(() => {
    let list = [];
    if (project?.tracks && project.tracks.length > 0) {
      list = [...project.tracks];
      const hasTextTrack = list.some((t) => t.track_type === 'text' || t.track_id === 'track_txt_1');
      if (!hasTextTrack) {
        list.push({
          track_id: 'track_txt_1',
          name: 'Text & Captions',
          track_type: 'text',
          z_order: 10,
        });
      }
    } else {
      list = [
        { track_id: 'track_txt_1', name: 'Text & Captions', track_type: 'text', z_order: 2 },
        { track_id: 'track_v1', name: 'Video 1', track_type: 'video', z_order: 1 },
        { track_id: 'track_a1', name: 'Audio 1', track_type: 'audio', z_order: 0 },
      ];
    }
    return list.sort((a, b) => (b.z_order || 0) - (a.z_order || 0));
  }, [project]);

  return (
    <div className="modern-timeline-container">
      {/* Timeline Action Toolbar */}
      <div className="modern-timeline-toolbar">
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <button
            className="ed-btn ed-btn-ghost"
            style={{ padding: '3px 8px', fontSize: '11px' }}
            disabled={!selectedClipId && !selectedTextId}
            onClick={() => {
              if (selectedClipId) onSplitClip?.(selectedClipId, playhead);
              else if (selectedTextId) onSplitText?.(selectedTextId, playhead);
            }}
            title="Split selected item at playhead (S)"
          >
            ✂ Split
          </button>

          <button
            className="ed-btn ed-btn-ghost"
            style={{ padding: '3px 8px', fontSize: '11px' }}
            disabled={!selectedClipId && !selectedTextId}
            onClick={() => {
              if (selectedClipId) onDuplicateClip?.(selectedClipId);
              else if (selectedTextId) onDuplicateText?.(selectedTextId);
            }}
            title="Duplicate selected item (Ctrl+D)"
          >
            ⧉ Duplicate
          </button>

          <button
            className="ed-btn ed-btn-ghost"
            style={{ padding: '3px 8px', fontSize: '11px', color: 'var(--ed-rose)' }}
            disabled={!selectedClipId && !selectedTextId}
            onClick={() => {
              if (selectedClipId) onDeleteClip?.(selectedClipId);
              else if (selectedTextId) onDeleteText?.(selectedTextId);
            }}
            title="Delete selected item (Del / Backspace)"
          >
            🗑 Delete
          </button>

          <div style={{ height: '14px', width: '1px', backgroundColor: 'var(--ed-border)' }} />

          <button
            className="ed-btn ed-btn-ghost"
            style={{ padding: '3px 8px', fontSize: '11px' }}
            onClick={() => onAddText?.(playhead)}
            title="Add text overlay at playhead"
          >
            + Text
          </button>

          <button
            className={`ed-btn ed-btn-ghost ${snapEnabled ? 'active' : ''}`}
            style={{
              padding: '3px 8px',
              fontSize: '11px',
              color: snapEnabled ? 'var(--ed-cyan)' : 'var(--ed-text-muted)',
            }}
            onClick={onToggleSnap}
            title="Toggle Magnetic Snapping"
          >
            🧲 Snap: {snapEnabled ? 'ON' : 'OFF'}
          </button>
        </div>

        {/* Zoom Slider */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <span style={{ fontSize: '11px', color: 'var(--ed-text-muted)' }}>Zoom:</span>
          <input
            type="range"
            min="0.3"
            max="3.0"
            step="0.1"
            value={zoomLevel}
            onChange={(e) => onZoomChange?.(parseFloat(e.target.value))}
            style={{ width: '80px', accentColor: 'var(--ed-accent)' }}
            title="Timeline Zoom Level"
          />
        </div>
      </div>

      {/* Timeline Multi-track Body */}
      <div className="modern-timeline-body">
        {/* Fixed Track Headers Column */}
        <div className="modern-timeline-headers-lane">
          <div style={{ height: '24px', borderBottom: '1px solid var(--ed-border)', padding: '4px 8px', fontSize: '10px', color: 'var(--ed-text-muted)' }}>
            TRACKS
          </div>

          {tracks.map((t) => (
            <div key={t.track_id} className="timeline-track-header">
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <span style={{ fontSize: '10px', opacity: 0.6 }}>
                  {t.track_type === 'video' ? '🎬' : t.track_type === 'audio' ? '🎵' : '💬'}
                </span>
                <span>{t.name}</span>
              </div>
            </div>
          ))}
        </div>

        {/* Scrollable Tracks Viewport */}
        <div ref={timelineViewportRef} className="modern-timeline-tracks-viewport">
          {/* Timeline Ruler */}
          <div
            className="modern-timeline-ruler"
            style={{ width: `${timelineWidth}px` }}
            onMouseDown={handleRulerMouseDown}
          >
            {rulerTicks.map((t) => (
              <div key={t} className="timeline-ruler-tick" style={{ left: `${t * pps}px` }}>
                <span className="timeline-ruler-label">
                  {Math.floor(t / 60)}:{String(Math.floor(t % 60)).padStart(2, '0')}
                </span>
              </div>
            ))}
          </div>

          {/* Draggable Playhead Bar */}
          <div
            className="modern-timeline-playhead"
            style={{ left: `${playhead * pps}px` }}
          >
            <div className="modern-timeline-playhead-cap" />
          </div>

          {/* Track Lanes */}
          {tracks.map((track) => {
            const isTextTrack = track.track_type === 'text';

            return (
              <div
                key={track.track_id}
                className="modern-timeline-lane"
                style={{ width: `${timelineWidth}px` }}
              >
                {/* Text elements for text tracks */}
                {isTextTrack &&
                  (project?.text_elements || []).map((elem) => {
                    const start = Number(elem.timeline_start) || 0;
                    const dur = Math.max(0.2, Number(elem.duration) || 1);
                    const isSelected = elem.element_id === selectedTextId;

                    return (
                      <div
                        key={elem.element_id}
                        className={`modern-timeline-clip track-text ${isSelected ? 'selected' : ''}`}
                        style={{
                          left: `${start * pps}px`,
                          width: `${dur * pps}px`,
                        }}
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelectText?.(elem.element_id);
                          if (playhead < start || playhead >= start + dur) {
                            onPlayheadChange?.(start);
                          }
                        }}
                        onMouseDown={(e) => {
                          e.stopPropagation();
                          onSelectText?.(elem.element_id);
                          if (playhead < start || playhead >= start + dur) {
                            onPlayheadChange?.(start);
                          }
                          setDragState({
                            type: 'move-text',
                            textId: elem.element_id,
                            initialX: e.clientX,
                            initialTimelineStart: start,
                          });
                        }}
                      >
                        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          💬 {elem.text || 'Caption'}
                        </span>

                        {/* End Trim Handle */}
                        <div
                          className="timeline-trim-handle end"
                          onMouseDown={(e) => {
                            e.stopPropagation();
                            setDragState({
                              type: 'trim-end-text',
                              textId: elem.element_id,
                              initialX: e.clientX,
                              initialDuration: dur,
                            });
                          }}
                        />
                      </div>
                    );
                  })}

                {/* Media Clips for Video and Audio tracks */}
                {!isTextTrack &&
                  (project?.clips || [])
                    .filter((c) => c.track_id === track.track_id)
                    .map((clip) => {
                      const start = Number(clip.timeline_start) || 0;
                      const dur = Math.max(0.1, Number(clip.duration) || 1);
                      const isSelected = clip.clip_id === selectedClipId;
                      const asset = (project?.media_pool || []).find((a) => a.source_id === clip.source_id);
                      const streamUrl = asset ? resolveMediaStreamUrl(asset.stream_url || asset.source_id) : '';

                      return (
                        <div
                          key={clip.clip_id}
                          className={`modern-timeline-clip ${track.track_type === 'audio' ? 'track-audio' : ''} ${isSelected ? 'selected' : ''}`}
                          style={{
                            left: `${start * pps}px`,
                            width: `${dur * pps}px`,
                          }}
                          onClick={(e) => {
                            e.stopPropagation();
                            onSelectClip?.(clip.clip_id);
                          }}
                          onMouseDown={(e) => {
                            e.stopPropagation();
                            onSelectClip?.(clip.clip_id);
                            setDragState({
                              type: 'move-clip',
                              clipId: clip.clip_id,
                              initialX: e.clientX,
                              initialTimelineStart: start,
                            });
                          }}
                        >
                          {/* Audio Waveform Canvas directly embedded in clip */}
                          {streamUrl && (
                            <div style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, opacity: 0.35 }}>
                              <WaveformRenderer
                                streamUrl={streamUrl}
                                sourceDuration={asset?.duration_seconds || 30}
                                sourceIn={clip.source_start || clip.source_in || 0}
                                sourceOut={clip.source_end || clip.source_out || 30}
                                width={dur * pps}
                                height={44}
                                color={track.track_type === 'audio' ? '#34d399' : '#a78bfa'}
                              />
                            </div>
                          )}

                          <span style={{ position: 'relative', zIndex: 2, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                            {clip.name || 'Clip'} ({dur.toFixed(1)}s)
                          </span>

                          {/* Start Trim Handle */}
                          <div
                            className="timeline-trim-handle start"
                            onMouseDown={(e) => {
                              e.stopPropagation();
                              setDragState({
                                type: 'trim-start-clip',
                                clipId: clip.clip_id,
                                initialX: e.clientX,
                                initialSourceStart: Number(clip.source_start || clip.source_in || 0),
                              });
                            }}
                          />

                          {/* End Trim Handle */}
                          <div
                            className="timeline-trim-handle end"
                            onMouseDown={(e) => {
                              e.stopPropagation();
                              setDragState({
                                type: 'trim-end-clip',
                                clipId: clip.clip_id,
                                initialX: e.clientX,
                                initialSourceStart: Number(clip.source_start || clip.source_in || 0),
                                initialSourceEnd: Number(clip.source_end || clip.source_out || dur),
                              });
                            }}
                          />
                        </div>
                      );
                    })}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
