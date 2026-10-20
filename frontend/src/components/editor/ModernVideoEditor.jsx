import React, { useState, useEffect, useCallback, useRef } from 'react';
import './editor.css';
import EditorHeader from './EditorHeader';
import EditorPlaybackControls from './EditorPlaybackControls';
import ModernVideoPlayer from './ModernVideoPlayer';
import ModernTimeline from './ModernTimeline';
import ModernMediaBin from './ModernMediaBin';
import ModernCaptionsPanel from './ModernCaptionsPanel';
import ModernInspector from './ModernInspector';
import ModernExportModal from './ModernExportModal';

import {
  fetchEditorProjects,
  fetchEditorProject,
  createEditorProject,
  saveEditorProject,
  deleteEditorProject,
  fetchCampaignPresets,
  fetchProject,
} from '../../lib/api';

const MAX_HISTORY = 50;

export default function ModernVideoEditor({
  initialProjectId,
  onExitEditor,
  jobs = [],
}) {
  const [project, setProject] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // High-frequency decoupled playback state
  const [playhead, setPlayhead] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const [loop, setLoop] = useState(false);
  const [zoomLevel, setZoomLevel] = useState(1.0);
  const [snapEnabled, setSnapEnabled] = useState(true);

  // Selection state
  const [selectedClipId, setSelectedClipId] = useState(null);
  const [selectedTextId, setSelectedTextId] = useState(null);
  const [activeSidebarTab, setActiveSidebarTab] = useState('media'); // 'media' | 'captions'
  const [campaignPresets, setCampaignPresets] = useState({});

  // Bounded Undo / Redo stacks
  const [undoStack, setUndoStack] = useState([]);
  const [redoStack, setRedoStack] = useState([]);

  // Save states
  const [isSaving, setIsSaving] = useState(false);
  const [isDirty, setIsDirty] = useState(false);
  const [lastSavedTime, setLastSavedTime] = useState(null);

  // Modals
  const [showExportModal, setShowExportModal] = useState(false);
  const [showSwitcherModal, setShowSwitcherModal] = useState(false);
  const [showNewModal, setShowNewModal] = useState(false);
  const [newProjectName, setNewProjectName] = useState('');
  const [newProjectRatio, setNewProjectRatio] = useState('9:16');
  const [allProjects, setAllProjects] = useState([]);

  // Playback timer ref
  const playheadIntervalRef = useRef(null);

  // 1. Initial Project Loading
  useEffect(() => {
    let isMounted = true;
    async function loadInitial() {
      setLoading(true);
      setError(null);
      try {
        let proj;
        if (initialProjectId) {
          try {
            proj = await fetchEditorProject(initialProjectId);
          } catch (fetchErr) {
            // If direct editor fetch failed and initialProjectId starts with 'proj_', check clipping project
            if (typeof initialProjectId === 'string' && initialProjectId.startsWith('proj_')) {
              try {
                const clippingProj = await fetchProject(initialProjectId);
                if (clippingProj) {
                  const editorList = await fetchEditorProjects();
                  const existing = (editorList || []).find(
                    (p) => p.name === clippingProj.name || p.parent_job_id === initialProjectId
                  );
                  if (existing) {
                    proj = await fetchEditorProject(existing.project_id);
                  } else {
                    proj = await createEditorProject({
                      name: clippingProj.name || 'Project Editor',
                      aspectRatio: clippingProj.default_aspect_ratio || '9:16',
                      parentJobId: initialProjectId,
                    });
                  }
                } else {
                  throw fetchErr;
                }
              } catch {
                throw fetchErr;
              }
            } else {
              throw fetchErr;
            }
          }
        } else {
          const list = await fetchEditorProjects();
          if (list && list.length > 0) {
            proj = list[0];
          } else {
            proj = await createEditorProject({ name: 'My First Ezy-Clipper Project', aspectRatio: '9:16' });
          }
        }
        if (isMounted) {
          setProject(proj);
          setPlayhead(Number(proj.playhead_seconds) || 0);
          setSelectedClipId(proj.selected_clip_id || null);
          setSelectedTextId(null);
          setUndoStack([]);
          setRedoStack([]);
          setIsDirty(false);
        }
      } catch (err) {
        if (isMounted) setError(err.message || 'Failed loading video editor project.');
      } finally {
        if (isMounted) setLoading(false);
      }
    }
    loadInitial();
    return () => {
      isMounted = false;
    };
  }, [initialProjectId]);

  // 2. Fetch Campaign Presets
  useEffect(() => {
    fetchCampaignPresets()
      .then((presets) => {
        if (presets && typeof presets === 'object') {
          setCampaignPresets(presets);
        }
      })
      .catch(() => {});
  }, []);

  // Keep playhead ref updated for playback loops
  const playheadRef = useRef(playhead);
  playheadRef.current = playhead;

  // 3. Playback Loop Engine: Hardware media clock coordination with gap-skipping fallback
  useEffect(() => {
    if (!isPlaying) {
      if (playheadIntervalRef.current) {
        clearInterval(playheadIntervalRef.current);
        playheadIntervalRef.current = null;
      }
      return;
    }

    const frameIntervalMs = 1000 / (project?.fps || 30);
    const stepSeconds = 1 / (project?.fps || 30);

    playheadIntervalRef.current = setInterval(() => {
      // Check if an active video clip exists at current playhead
      const cur = playheadRef.current;
      const hasActiveClip = (project?.clips || []).some((c) => {
        const start = Number(c.timeline_start) || 0;
        const dur = Number(c.duration) || 0;
        return cur >= start && cur < start + dur;
      });

      // If active clip exists, the HTML5 video element's media clock drives playback
      if (hasActiveClip) {
        return;
      }

      // Otherwise step through gap or audio-only timeline
      setPlayhead((prev) => {
        let maxEnd = 30;
        if (project?.clips) {
          for (const c of project.clips) {
            const end = (Number(c.timeline_start) || 0) + (Number(c.duration) || 0);
            if (end > maxEnd) maxEnd = end;
          }
        }
        if (project?.text_elements) {
          for (const t of project.text_elements) {
            const end = (Number(t.timeline_start) || 0) + (Number(t.duration) || 0);
            if (end > maxEnd) maxEnd = end;
          }
        }
        if (prev + stepSeconds >= maxEnd) {
          if (loop) return 0;
          setIsPlaying(false);
          return maxEnd;
        }
        return prev + stepSeconds;
      });
    }, frameIntervalMs);

    return () => {
      if (playheadIntervalRef.current) {
        clearInterval(playheadIntervalRef.current);
        playheadIntervalRef.current = null;
      }
    };
  }, [isPlaying, loop, project?.fps, project?.clips, project?.text_elements]);

  // 4. Immutable Project State Mutator with Undo Push
  const pushState = useCallback((newProj) => {
    setProject((prev) => {
      if (!prev) return newProj;
      // Push previous state to undo stack
      setUndoStack((u) => {
        const next = [...u, prev];
        return next.length > MAX_HISTORY ? next.slice(next.length - MAX_HISTORY) : next;
      });
      setRedoStack([]);
      setIsDirty(true);
      return newProj;
    });
  }, []);

  // 5. Undo / Redo Handlers
  const handleUndo = useCallback(() => {
    if (undoStack.length === 0 || !project) return;
    const previous = undoStack[undoStack.length - 1];
    setUndoStack((u) => u.slice(0, u.length - 1));
    setRedoStack((r) => [...r, project]);
    setProject(previous);
    setIsDirty(true);
  }, [undoStack, project]);

  const handleRedo = useCallback(() => {
    if (redoStack.length === 0 || !project) return;
    const next = redoStack[redoStack.length - 1];
    setRedoStack((r) => r.slice(0, r.length - 1));
    setUndoStack((u) => [...u, project]);
    setProject(next);
    setIsDirty(true);
  }, [redoStack, project]);

  // 6. Project Save with Optimistic Concurrency
  const handleSaveProject = async () => {
    if (!project || isSaving) return null;
    setIsSaving(true);
    try {
      const payload = {
        name: project.name,
        aspect_ratio: project.aspect_ratio,
        width: project.width,
        height: project.height,
        fps: project.fps,
        playhead_seconds: playhead,
        selected_clip_id: selectedClipId,
        media_pool: project.media_pool || [],
        tracks: project.tracks || [],
        clips: project.clips || [],
        text_elements: project.text_elements || [],
        version: project.version || 1,
      };

      const resp = await saveEditorProject(project.project_id, payload);
      setProject(resp);
      setIsDirty(false);
      setLastSavedTime(new Date().toLocaleTimeString());
      return resp;
    } catch (err) {
      if (err.status === 409 || err.code === 'VERSION_CONFLICT') {
        alert('Save conflict: project was modified in another session. Reloading latest project.');
        const fresh = await fetchEditorProject(project.project_id);
        setProject(fresh);
        setIsDirty(false);
      } else {
        alert(`Failed to save project: ${err.message}`);
      }
      return null;
    } finally {
      setIsSaving(false);
    }
  };

  // 7. Keyboard Shortcuts (Space, Del, Ctrl+Z, Ctrl+Y, S)
  useEffect(() => {
    const handleKeyDown = (e) => {
      // Ignore if user is typing in an input or textarea
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) return;

      if (e.code === 'Space') {
        e.preventDefault();
        setIsPlaying((p) => !p);
      } else if (e.code === 'KeyM') {
        e.preventDefault();
        setIsMuted((m) => !m);
      } else if (e.code === 'KeyS' && !e.ctrlKey && !e.metaKey) {
        e.preventDefault();
        if (selectedClipId) handleSplitClip(selectedClipId, playhead);
        else if (selectedTextId) handleSplitText(selectedTextId, playhead);
      } else if (e.code === 'Delete' || e.code === 'Backspace') {
        e.preventDefault();
        if (selectedClipId) handleDeleteClip(selectedClipId);
        else if (selectedTextId) handleDeleteText(selectedTextId);
      } else if ((e.ctrlKey || e.metaKey) && e.code === 'KeyZ') {
        e.preventDefault();
        if (e.shiftKey) handleRedo();
        else handleUndo();
      } else if ((e.ctrlKey || e.metaKey) && e.code === 'KeyY') {
        e.preventDefault();
        handleRedo();
      } else if (e.code === 'Home') {
        e.preventDefault();
        setPlayhead(0);
      } else if (e.code === 'Escape') {
        setSelectedClipId(null);
        setSelectedTextId(null);
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [selectedClipId, selectedTextId, playhead, handleUndo, handleRedo]);

  // 8. Clip Actions (Move, Trim, Split, Duplicate, Delete)
  const handleMoveClip = (clipId, newStart) => {
    if (!project?.clips) return;
    const updated = project.clips.map((c) =>
      c.clip_id === clipId ? { ...c, timeline_start: Math.max(0, newStart) } : c
    );
    pushState({ ...project, clips: updated });
  };

  const handleTrimClip = (clipId, { newSourceStart, newSourceEnd }) => {
    if (!project?.clips) return;
    const updated = project.clips.map((c) => {
      if (c.clip_id !== clipId) return c;
      const sStart = newSourceStart !== undefined ? Math.max(0, newSourceStart) : c.source_start;
      const sEnd = newSourceEnd !== undefined ? Math.max(sStart + 0.1, newSourceEnd) : c.source_end;
      const newDur = Math.max(0.1, sEnd - sStart);
      return {
        ...c,
        source_start: sStart,
        source_end: sEnd,
        duration: newDur,
      };
    });
    pushState({ ...project, clips: updated });
  };

  const handleSplitClip = (clipId, splitPointSeconds) => {
    if (!project?.clips) return;
    const clip = project.clips.find((c) => c.clip_id === clipId);
    if (!clip) return;

    const clipStart = Number(clip.timeline_start) || 0;
    const clipDur = Number(clip.duration) || 0;
    const relOffset = splitPointSeconds - clipStart;

    if (relOffset <= 0.1 || relOffset >= clipDur - 0.1) return; // Ignore invalid splits

    const firstDur = relOffset;
    const secondDur = clipDur - relOffset;

    const sourceStart = Number(clip.source_start) || 0;
    const firstEnd = sourceStart + firstDur;

    const firstClip = {
      ...clip,
      duration: firstDur,
      source_end: firstEnd,
    };

    const secondClip = {
      ...clip,
      clip_id: `clip_${Date.now()}_split`,
      timeline_start: clipStart + firstDur,
      duration: secondDur,
      source_start: firstEnd,
      source_end: Number(clip.source_end) || firstEnd + secondDur,
    };

    const updated = project.clips.flatMap((c) => (c.clip_id === clipId ? [firstClip, secondClip] : [c]));
    pushState({ ...project, clips: updated });
    setSelectedClipId(secondClip.clip_id);
  };

  const handleDuplicateClip = (clipId) => {
    if (!project?.clips) return;
    const clip = project.clips.find((c) => c.clip_id === clipId);
    if (!clip) return;

    const dup = {
      ...clip,
      clip_id: `clip_${Date.now()}_dup`,
      timeline_start: (Number(clip.timeline_start) || 0) + (Number(clip.duration) || 0),
    };

    pushState({ ...project, clips: [...project.clips, dup] });
    setSelectedClipId(dup.clip_id);
  };

  const handleDeleteClip = (clipId) => {
    if (!project?.clips) return;
    const updated = project.clips.filter((c) => c.clip_id !== clipId);
    pushState({ ...project, clips: updated });
    setSelectedClipId(null);
  };

  const handleUpdateClip = (clipId, changes) => {
    if (!project?.clips) return;
    const updated = project.clips.map((c) => (c.clip_id === clipId ? { ...c, ...changes } : c));
    pushState({ ...project, clips: updated });
  };

  const handleAddAssetToTimeline = (asset) => {
    if (!project) return;
    const videoTrack = (project.tracks || []).find((t) => t.track_type === 'video') || {
      track_id: 'track_v1',
    };

    let start = 0;
    for (const c of project.clips || []) {
      const end = (Number(c.timeline_start) || 0) + (Number(c.duration) || 0);
      if (end > start) start = end;
    }

    const dur = Number(asset.duration_seconds) || 10;
    const newClip = {
      clip_id: `clip_${Date.now()}`,
      source_id: asset.source_id,
      track_id: videoTrack.track_id,
      name: asset.name || 'Video',
      timeline_start: start,
      duration: dur,
      source_start: 0,
      source_end: dur,
      volume: 1.0,
      muted: false,
      transform: { position_x: 0, position_y: 0, scale: 1.0, rotation: 0, opacity: 1.0 },
      color_adjustments: { brightness: 0, contrast: 1, saturation: 1, highlights: 0, shadows: 0, enabled: true },
      effects: { blur: 0, sharpen: 0, vignette: 0, grayscale: false, sepia: false, fitting_mode: 'fit' },
    };

    pushState({ ...project, clips: [...(project.clips || []), newClip] });
    setSelectedClipId(newClip.clip_id);
  };

  // 9. Text / Caption Actions
  const handleAddText = (atSeconds = 0) => {
    if (!project) return;
    const newText = {
      element_id: `txt_${Date.now()}`,
      element_type: 'caption',
      text: 'New Subtitle',
      timeline_start: atSeconds,
      duration: 3.0,
      track_id: 'track_txt_1',
      font_family: 'Arial',
      font_size: 42,
      font_weight: 'bold',
      color: '#FFFFFF',
      opacity: 1.0,
      background_color: '#000000',
      background_opacity: 0.6,
      outline_color: '#000000',
      outline_width: 2,
      position_x: 0,
      position_y: 200,
      scale: 1.0,
      rotation: 0,
    };

    let updatedTracks = project.tracks || [];
    if (!updatedTracks.some((t) => t.track_id === 'track_txt_1')) {
      updatedTracks = [
        ...updatedTracks,
        { track_id: 'track_txt_1', name: 'Text & Captions', track_type: 'text', z_order: 10 },
      ];
    }

    pushState({
      ...project,
      tracks: updatedTracks,
      text_elements: [...(project.text_elements || []), newText],
    });
    setSelectedTextId(newText.element_id);
    setSelectedClipId(null);
  };

  const handleUpdateText = (elemId, changes) => {
    if (!project?.text_elements) return;
    const updated = project.text_elements.map((t) => (t.element_id === elemId ? { ...t, ...changes } : t));
    pushState({ ...project, text_elements: updated });
  };

  const handleDeleteText = (elemId) => {
    if (!project?.text_elements) return;
    const updated = project.text_elements.filter((t) => t.element_id !== elemId);
    pushState({ ...project, text_elements: updated });
    setSelectedTextId(null);
  };

  const handleSplitText = (elemId, splitPoint) => {
    if (!project?.text_elements) return;
    const elem = project.text_elements.find((t) => t.element_id === elemId);
    if (!elem) return;

    const start = Number(elem.timeline_start) || 0;
    const dur = Number(elem.duration) || 0;
    const relOffset = splitPoint - start;
    if (relOffset <= 0.2 || relOffset >= dur - 0.2) return;

    const first = { ...elem, duration: relOffset };
    const second = {
      ...elem,
      element_id: `txt_${Date.now()}_split`,
      timeline_start: start + relOffset,
      duration: dur - relOffset,
    };

    const updated = project.text_elements.flatMap((t) => (t.element_id === elemId ? [first, second] : [t]));
    pushState({ ...project, text_elements: updated });
    setSelectedTextId(second.element_id);
  };

  const handleDuplicateText = (elemId) => {
    if (!project?.text_elements) return;
    const elem = project.text_elements.find((t) => t.element_id === elemId);
    if (!elem) return;

    const dup = {
      ...elem,
      element_id: `txt_${Date.now()}_dup`,
      timeline_start: (Number(elem.timeline_start) || 0) + (Number(elem.duration) || 0),
    };

    pushState({ ...project, text_elements: [...project.text_elements, dup] });
    setSelectedTextId(dup.element_id);
  };

  // 10. Aspect Ratio Switcher
  const handleAspectRatioChange = (newRatio) => {
    if (!project) return;
    let w = 1080;
    let h = 1920;
    if (newRatio === '16:9') {
      w = 1920;
      h = 1080;
    } else if (newRatio === '1:1') {
      w = 1080;
      h = 1080;
    } else if (newRatio === '4:5') {
      w = 1080;
      h = 1350;
    }
    pushState({ ...project, aspect_ratio: newRatio, width: w, height: h });
  };

  // 11. Project Switcher / New Project Modals
  const loadProjectsList = async () => {
    try {
      const list = await fetchEditorProjects();
      setAllProjects(list || []);
      setShowSwitcherModal(true);
    } catch {
      // ignore
    }
  };

  const handleCreateNewProject = async (e) => {
    e.preventDefault();
    if (!newProjectName.trim()) return;
    try {
      const created = await createEditorProject({
        name: newProjectName.trim(),
        aspectRatio: newProjectRatio,
      });
      setProject(created);
      setPlayhead(0);
      setSelectedClipId(null);
      setSelectedTextId(null);
      setUndoStack([]);
      setRedoStack([]);
      setIsDirty(false);
      setShowNewModal(false);
      setNewProjectName('');
    } catch (err) {
      alert(`Error creating project: ${err.message}`);
    }
  };

  const handleSwitchProject = async (projId) => {
    try {
      const target = await fetchEditorProject(projId);
      setProject(target);
      setPlayhead(0);
      setSelectedClipId(null);
      setSelectedTextId(null);
      setUndoStack([]);
      setRedoStack([]);
      setIsDirty(false);
      setShowSwitcherModal(false);
    } catch (err) {
      alert(`Error switching project: ${err.message}`);
    }
  };

  if (loading) {
    return (
      <div className="modern-editor-root" style={{ alignItems: 'center', justifyContent: 'center' }}>
        <div style={{ color: 'var(--ed-cyan)', fontSize: '15px' }}>Loading Ezy-Clipper Video Editor...</div>
      </div>
    );
  }

  if (error || !project) {
    return (
      <div className="modern-editor-root" style={{ alignItems: 'center', justifyContent: 'center', padding: '24px' }}>
        <div
          style={{
            maxWidth: '520px',
            width: '100%',
            padding: '32px 28px',
            borderRadius: '24px',
            border: '1px solid rgba(255, 107, 122, 0.35)',
            backgroundColor: 'rgba(22, 25, 35, 0.85)',
            boxShadow: '0 8px 32px rgba(0, 0, 0, 0.5)',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            textAlign: 'center',
            gap: '16px',
          }}
        >
          <div
            style={{
              width: '56px',
              height: '56px',
              borderRadius: '16px',
              backgroundColor: 'rgba(255, 107, 122, 0.12)',
              border: '1px solid rgba(255, 107, 122, 0.25)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <span className="material-symbols-outlined" style={{ fontSize: '30px', color: 'var(--ag-coral, #FF6B7A)' }}>
              movie_off
            </span>
          </div>

          <div>
            <h2
              style={{
                margin: '0 0 8px 0',
                fontSize: '20px',
                fontWeight: 700,
                color: 'var(--ag-text-primary, #F4F5F9)',
              }}
            >
              Editor Project Not Found
            </h2>
            <p style={{ margin: 0, fontSize: '13px', color: 'var(--ag-text-secondary, #9AA0B4)', lineHeight: 1.5 }}>
              {error || `The requested project '${initialProjectId}' could not be located in the editor catalog.`}
            </p>
          </div>

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '10px', justifyContent: 'center', marginTop: '8px' }}>
            <button
              type="button"
              className="ed-btn ed-btn-primary"
              onClick={onExitEditor}
              style={{ padding: '8px 18px', fontSize: '13px' }}
            >
              Return to Projects Hub
            </button>
            <button
              type="button"
              className="ed-btn ed-btn-ghost"
              onClick={async () => {
                try {
                  const list = await fetchEditorProjects();
                  setAllProjects(list || []);
                  setShowSwitcherModal(true);
                } catch {
                  setShowSwitcherModal(true);
                }
              }}
              style={{ padding: '8px 18px', fontSize: '13px' }}
            >
              Browse Projects
            </button>
            <button
              type="button"
              className="ed-btn ed-btn-ghost"
              onClick={() => setShowNewModal(true)}
              style={{ padding: '8px 18px', fontSize: '13px' }}
            >
              Create New Project
            </button>
          </div>
        </div>
      </div>
    );
  }

  const selectedClip = (project.clips || []).find((c) => c.clip_id === selectedClipId);
  const selectedTextElem = (project.text_elements || []).find((t) => t.element_id === selectedTextId);
  const activeAsset = selectedClip
    ? (project.media_pool || []).find((a) => a.source_id === selectedClip.source_id)
    : null;

  return (
    <div className="modern-editor-root">
      {/* 1. Header Toolbar */}
      <EditorHeader
        projectName={project.name}
        onNameChange={(name) => pushState({ ...project, name })}
        aspectRatio={project.aspect_ratio}
        onAspectRatioChange={handleAspectRatioChange}
        canUndo={undoStack.length > 0}
        canRedo={redoStack.length > 0}
        onUndo={handleUndo}
        onRedo={handleRedo}
        undoCount={undoStack.length}
        redoCount={redoStack.length}
        isDirty={isDirty}
        isSaving={isSaving}
        lastSavedTime={lastSavedTime}
        onSave={handleSaveProject}
        onOpenExport={() => setShowExportModal(true)}
        onOpenProjectList={loadProjectsList}
        onOpenNewProject={() => setShowNewModal(true)}
        onExit={onExitEditor}
      />

      {/* 2. Main Middle Workspace Grid */}
      <div className="modern-editor-workspace">
        {/* Left Sidebar: Media Bin & Captions */}
        <div className="modern-editor-sidebar-left">
          <div className="modern-editor-tabs-bar">
            <button
              className={`modern-editor-tab-btn ${activeSidebarTab === 'media' ? 'active' : ''}`}
              onClick={() => setActiveSidebarTab('media')}
            >
              📁 Media Bin
            </button>
            <button
              className={`modern-editor-tab-btn ${activeSidebarTab === 'captions' ? 'active' : ''}`}
              onClick={() => setActiveSidebarTab('captions')}
            >
              💬 Captions
            </button>
          </div>

          <div style={{ flex: 1, minHeight: 0 }}>
            {activeSidebarTab === 'media' && (
              <ModernMediaBin
                project={project}
                onAddAssetToTimeline={handleAddAssetToTimeline}
                onMediaPoolUpdated={(media_pool, clips, version) => {
                  setProject((p) => ({
                    ...p,
                    media_pool,
                    clips: clips || p.clips,
                    version: version || p.version,
                  }));
                  setIsDirty(false);
                }}
                jobs={jobs}
              />
            )}

            {activeSidebarTab === 'captions' && (
              <ModernCaptionsPanel
                project={project}
                playhead={playhead}
                onPlayheadChange={(p) => setPlayhead(p)}
                selectedTextId={selectedTextId}
                onSelectText={(id) => {
                  setSelectedTextId(id);
                  setSelectedClipId(null);
                }}
                onAddCaption={handleAddText}
                onUpdateText={handleUpdateText}
                onDeleteText={handleDeleteText}
                onDuplicateText={handleDuplicateText}
                onSplitText={handleSplitText}
                campaignPresets={campaignPresets}
                jobs={jobs}
                onProjectUpdated={(p) => setProject(p)}
              />
            )}
          </div>
        </div>

        {/* Center Stage: Video Viewport + Controls */}
        <div
          className="modern-editor-stage"
          onClick={() => {
            setSelectedClipId(null);
            setSelectedTextId(null);
          }}
        >
          <ModernVideoPlayer
            project={project}
            playhead={playhead}
            onPlayheadChange={(p) => setPlayhead(p)}
            isPlaying={isPlaying}
            onTogglePlay={() => setIsPlaying((p) => !p)}
            selectedClipId={selectedClipId}
            selectedTextId={selectedTextId}
            onSelectClip={(id) => {
              setSelectedClipId(id);
              setSelectedTextId(null);
            }}
            onSelectText={(id) => {
              setSelectedTextId(id);
              setSelectedClipId(null);
            }}
            onUpdateClipTransform={(clipId, changes) => {
              if (selectedClip) {
                handleUpdateClip(clipId, {
                  transform: { ...selectedClip.transform, ...changes },
                });
              }
            }}
            onUpdateTextTransform={(textId, changes) => {
              handleUpdateText(textId, changes);
            }}
            isMuted={isMuted}
            onToggleMute={(m) => setIsMuted(typeof m === 'boolean' ? m : (prev) => !prev)}
          />

          <EditorPlaybackControls
            playhead={playhead}
            duration={
              Math.max(
                30,
                ...(project.clips || []).map((c) => (Number(c.timeline_start) || 0) + (Number(c.duration) || 0))
              )
            }
            isPlaying={isPlaying}
            onTogglePlay={() => setIsPlaying((p) => !p)}
            onSeek={(s) => setPlayhead(s)}
            loop={loop}
            onToggleLoop={() => setLoop((l) => !l)}
            fps={project.fps || 30}
            isMuted={isMuted}
            onToggleMute={() => setIsMuted((m) => !m)}
          />
        </div>

        {/* Right Sidebar: Properties Inspector */}
        <ModernInspector
          selectedClip={selectedClip}
          activeAsset={activeAsset}
          onUpdateClip={handleUpdateClip}
          onTrimClip={handleTrimClip}
          tracks={project.tracks || []}
          selectedTextElement={selectedTextElem}
          onUpdateTextElement={handleUpdateText}
          onDeleteTextElement={handleDeleteText}
          campaignPresets={campaignPresets}
          playhead={playhead}
        />
      </div>

      {/* 3. Bottom Docking Multitrack Timeline */}
      <ModernTimeline
        project={project}
        playhead={playhead}
        onPlayheadChange={(p) => setPlayhead(p)}
        selectedClipId={selectedClipId}
        selectedTextId={selectedTextId}
        onSelectClip={(id) => {
          setSelectedClipId(id);
          setSelectedTextId(null);
        }}
        onSelectText={(id) => {
          setSelectedTextId(id);
          setSelectedClipId(null);
        }}
        onMoveClip={handleMoveClip}
        onTrimClip={handleTrimClip}
        onSplitClip={handleSplitClip}
        onDuplicateClip={handleDuplicateClip}
        onDeleteClip={handleDeleteClip}
        onMoveText={(id, start) => handleUpdateText(id, { timeline_start: start })}
        onTrimText={(id, dur) => handleUpdateText(id, { duration: dur })}
        onSplitText={handleSplitText}
        onDuplicateText={handleDuplicateText}
        onDeleteText={handleDeleteText}
        onAddText={handleAddText}
        zoomLevel={zoomLevel}
        onZoomChange={(z) => setZoomLevel(z)}
        isPlaying={isPlaying}
        onTogglePlay={() => setIsPlaying((p) => !p)}
        snapEnabled={snapEnabled}
        onToggleSnap={() => setSnapEnabled((s) => !s)}
      />

      {/* 4. Export Modal */}
      {showExportModal && (
        <ModernExportModal
          project={project}
          isOpen={showExportModal}
          onClose={() => setShowExportModal(false)}
          onSaveProject={handleSaveProject}
        />
      )}

      {/* 5. Project Switcher Modal */}
      {showSwitcherModal && (
        <div
          style={{
            position: 'fixed',
            top: 0,
            left: 0,
            right: 0,
            bottom: 0,
            backgroundColor: 'rgba(0,0,0,0.7)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
          }}
        >
          <div
            style={{
              backgroundColor: 'var(--ed-bg-surface)',
              border: '1px solid var(--ed-border)',
              borderRadius: 'var(--ed-radius-lg)',
              width: '420px',
              padding: '20px',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '14px' }}>
              <div style={{ fontSize: '15px', fontWeight: 600 }}>Switch Video Project</div>
              <button className="ed-btn ed-btn-ghost" onClick={() => setShowSwitcherModal(false)}>
                ✕
              </button>
            </div>

            <div style={{ maxHeight: '300px', overflowY: 'auto' }}>
              {allProjects.map((p) => (
                <div
                  key={p.project_id}
                  style={{
                    padding: '10px',
                    borderRadius: 'var(--ed-radius-md)',
                    backgroundColor: p.project_id === project?.project_id ? 'var(--ed-bg-hover)' : 'var(--ed-bg-panel)',
                    border: '1px solid var(--ed-border)',
                    marginBottom: '8px',
                    cursor: 'pointer',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                  }}
                  onClick={() => handleSwitchProject(p.project_id)}
                >
                  <div>
                    <div style={{ fontSize: '13px', fontWeight: 600 }}>{p.name}</div>
                    <div style={{ fontSize: '10px', color: 'var(--ed-text-muted)' }}>
                      {p.aspect_ratio} • {(p.clips || []).length} clips
                    </div>
                  </div>
                  {p.project_id === project?.project_id && (
                    <span style={{ fontSize: '11px', color: 'var(--ed-cyan)' }}>Current</span>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* 6. New Project Modal */}
      {showNewModal && (
        <div
          style={{
            position: 'fixed',
            top: 0,
            left: 0,
            right: 0,
            bottom: 0,
            backgroundColor: 'rgba(0,0,0,0.7)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
          }}
        >
          <form
            onSubmit={handleCreateNewProject}
            style={{
              backgroundColor: 'var(--ed-bg-surface)',
              border: '1px solid var(--ed-border)',
              borderRadius: 'var(--ed-radius-lg)',
              width: '380px',
              padding: '20px',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '14px' }}>
              <div style={{ fontSize: '15px', fontWeight: 600 }}>Create New Project</div>
              <button type="button" className="ed-btn ed-btn-ghost" onClick={() => setShowNewModal(false)}>
                ✕
              </button>
            </div>

            <div style={{ marginBottom: '12px' }}>
              <label style={{ fontSize: '11px', color: 'var(--ed-text-secondary)', display: 'block', marginBottom: '4px' }}>
                Project Name
              </label>
              <input
                type="text"
                className="ed-input"
                style={{ width: '100%' }}
                placeholder="e.g. YouTube Shorts Highlights"
                value={newProjectName}
                onChange={(e) => setNewProjectName(e.target.value)}
                autoFocus
                required
              />
            </div>

            <div style={{ marginBottom: '16px' }}>
              <label style={{ fontSize: '11px', color: 'var(--ed-text-secondary)', display: 'block', marginBottom: '4px' }}>
                Aspect Ratio
              </label>
              <select
                className="ed-select"
                style={{ width: '100%' }}
                value={newProjectRatio}
                onChange={(e) => setNewProjectRatio(e.target.value)}
              >
                <option value="9:16">9:16 (Shorts, TikTok, Reels)</option>
                <option value="16:9">16:9 (Landscape YouTube)</option>
                <option value="1:1">1:1 (Square Feed)</option>
                <option value="4:5">4:5 (Portrait Feed)</option>
              </select>
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px' }}>
              <button type="button" className="ed-btn ed-btn-ghost" onClick={() => setShowNewModal(false)}>
                Cancel
              </button>
              <button type="submit" className="ed-btn ed-btn-primary" disabled={!newProjectName.trim()}>
                Create Project
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
