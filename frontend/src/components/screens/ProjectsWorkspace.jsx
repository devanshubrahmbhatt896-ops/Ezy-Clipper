import React, { useState, useMemo, useRef } from 'react';
import FilmReelCrystal from '../aurora/FilmReelCrystal';

const TINT_PALETTES = [
  { tint: '#2B2652', tint2: '#463F85' },
  { tint: '#1E3138', tint2: '#34505A' },
  { tint: '#3A2630', tint2: '#5C3C4A' },
  { tint: '#22332B', tint2: '#3A5648' },
  { tint: '#2E2342', tint2: '#4D3B6C' },
  { tint: '#35281E', tint2: '#584333' },
];

export default function ProjectsWorkspace({
  projects = [],
  activeProject,
  onSelectProject,
  onOpenInEditor,
  onCreateNewProject,
  onOpenImport,
  onRenameProject,
  onDeleteProject,
  activeJobId,
  jobStatus,
  onCancelJob,
  searchQuery = '',
}) {
  const [tab, setTab] = useState('all'); // 'all' | 'processing' | 'completed' | 'drafts'
  const [isQuickDragOver, setIsQuickDragOver] = useState(false);
  const quickDropInputRef = useRef(null);

  const isJobActive = Boolean(
    activeJobId &&
    jobStatus &&
    !['completed', 'failed', 'cancelled'].includes(jobStatus.status)
  );

  // Time of day greeting
  const greeting = useMemo(() => {
    const hour = new Date().getHours();
    const name = activeProject?.name || 'Creator';
    if (hour < 12) return `Good morning, ${name}`;
    if (hour < 17) return `Good afternoon, ${name}`;
    return `Good evening, ${name}`;
  }, [activeProject?.name]);

  const formatTime = (ts) => {
    if (!ts) return 'Recently';
    try {
      const d = new Date(ts);
      return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    } catch {
      return 'Recently';
    }
  };

  const getProjectStatus = (proj) => {
    if (
      proj.status === 'processing' ||
      (proj.jobs && proj.jobs.some((j) => ['queued', 'validating', 'transcribing', 'selecting', 'rendering'].includes(j.status)))
    ) {
      return 'Processing';
    }
    if (proj.status === 'completed' || proj.clips_count > 0) {
      return 'Completed';
    }
    return 'Draft';
  };

  const getStatusColor = (status) => {
    if (status === 'Processing') return { color: 'var(--ag-cyan)', bg: 'rgba(61, 224, 255, 0.12)' };
    if (status === 'Completed') return { color: 'var(--ag-mint)', bg: 'rgba(77, 240, 176, 0.12)' };
    return { color: 'var(--ag-amber)', bg: 'rgba(255, 200, 107, 0.12)' };
  };

  const counts = useMemo(() => {
    let processing = 0;
    let completed = 0;
    let drafts = 0;
    projects.forEach((p) => {
      const st = getProjectStatus(p);
      if (st === 'Processing') processing++;
      else if (st === 'Completed') completed++;
      else drafts++;
    });
    return { all: projects.length, processing, completed, drafts };
  }, [projects]);

  const tabsDefs = [
    { key: 'all', label: 'All', count: counts.all },
    { key: 'processing', label: 'Processing', count: counts.processing },
    { key: 'completed', label: 'Completed', count: counts.completed },
    { key: 'drafts', label: 'Drafts', count: counts.drafts },
  ];

  const activeTabIndex = Math.max(0, tabsDefs.findIndex((d) => d.key === tab));

  const filteredProjects = useMemo(() => {
    const q = (searchQuery || '').trim().toLowerCase();
    return projects.filter((proj) => {
      if (q) {
        const matchesName = (proj.name || '').toLowerCase().includes(q);
        const matchesId = (proj.project_id || proj.id || '').toString().toLowerCase().includes(q);
        if (!matchesName && !matchesId) return false;
      }
      const st = getProjectStatus(proj);
      if (tab === 'processing') return st === 'Processing';
      if (tab === 'completed') return st === 'Completed';
      if (tab === 'drafts') return st === 'Draft';
      return true;
    });
  }, [projects, searchQuery, tab]);

  // Most recent project for "Continue where you left off"
  const recentProject = projects && projects.length > 0 ? projects[0] : null;

  const handleQuickDrop = (e) => {
    e.preventDefault();
    setIsQuickDragOver(false);
    if (e.dataTransfer?.files?.length > 0) {
      if (onOpenImport) onOpenImport();
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '32px', width: '100%', padding: '8px 4px 40px' }}>
      {/* 1. Hero Strip with Film-Reel Crystal */}
      <section
        className="aurora-panel"
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '28px 36px',
          borderRadius: '28px',
          background: 'linear-gradient(135deg, rgba(22, 25, 35, 0.75) 0%, rgba(14, 16, 22, 0.85) 100%)',
          position: 'relative',
          overflow: 'hidden',
        }}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', maxWidth: '600px', zIndex: 2 }}>
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: '8px' }}>
            <span
              style={{
                fontFamily: "var(--ag-font-mono)",
                fontSize: '11px',
                textTransform: 'uppercase',
                letterSpacing: '0.08em',
                color: 'var(--ag-violet)',
                backgroundColor: 'rgba(139, 124, 255, 0.12)',
                padding: '3px 10px',
                borderRadius: '9999px',
                border: '1px solid rgba(139, 124, 255, 0.25)',
              }}
            >
              Creative Studio Hub
            </span>
          </div>

          <h1
            style={{
              margin: 0,
              fontFamily: "var(--ag-font-display)",
              fontWeight: 700,
              fontSize: '36px',
              letterSpacing: '-0.02em',
              color: 'var(--ag-text-primary)',
              lineHeight: 1.15,
            }}
          >
            {greeting}
          </h1>

          <p style={{ margin: 0, fontSize: '14px', color: 'var(--ag-text-secondary)', lineHeight: 1.5 }}>
            {projects.length} studio projects active • {counts.completed} clips finalized with zero cloud dependencies.
          </p>

          <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginTop: '8px' }}>
            <button
              type="button"
              className="aurora-btn-primary"
              onClick={onCreateNewProject}
            >
              <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>add</span>
              <span>New Project</span>
            </button>

            <button
              type="button"
              className="aurora-btn-ghost"
              onClick={onOpenImport}
            >
              <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>upload</span>
              <span>Import Video</span>
            </button>
          </div>
        </div>

        {/* 3D Film-Reel Crystal Element (Right) */}
        <div style={{ zIndex: 2, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <FilmReelCrystal size={150} />
        </div>
      </section>

      {/* 2. Quick Drop Bar */}
      <section
        onDragOver={(e) => { e.preventDefault(); setIsQuickDragOver(true); }}
        onDragLeave={() => setIsQuickDragOver(false)}
        onDrop={handleQuickDrop}
        onClick={() => onOpenImport && onOpenImport()}
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          gap: '14px',
          padding: isQuickDragOver ? '28px 20px' : '18px 20px',
          borderRadius: '20px',
          backgroundColor: isQuickDragOver ? 'rgba(139, 124, 255, 0.12)' : 'rgba(22, 25, 35, 0.5)',
          border: `1.5px dashed ${isQuickDragOver ? 'var(--ag-violet)' : 'rgba(255, 255, 255, 0.12)'}`,
          boxShadow: isQuickDragOver ? '0 0 24px rgba(139, 124, 255, 0.3)' : 'none',
          cursor: 'pointer',
          transition: 'all 0.25s cubic-bezier(0.2, 0.8, 0.2, 1)',
        }}
      >
        <span
          className="material-symbols-outlined"
          style={{
            fontSize: '24px',
            color: isQuickDragOver ? 'var(--ag-violet)' : 'var(--ag-cyan)',
            animation: isQuickDragOver ? 'bob 1s ease infinite' : 'none',
          }}
        >
          cloud_upload
        </span>
        <span
          style={{
            fontFamily: "var(--ag-font-ui)",
            fontSize: '14px',
            fontWeight: 500,
            color: isQuickDragOver ? 'var(--ag-text-primary)' : 'var(--ag-text-secondary)',
          }}
        >
          {isQuickDragOver ? 'Drop your video to start clipping' : 'Drop a video here to start (or click to browse)'}
        </span>
        <input
          ref={quickDropInputRef}
          type="file"
          accept=".mp4,.mov,.webm,.mkv"
          style={{ display: 'none' }}
          onChange={() => onOpenImport && onOpenImport()}
        />
      </section>

      {/* 3. Continue Where You Left Off Card */}
      {recentProject && (
        <section style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          <div
            style={{
              fontFamily: "var(--ag-font-mono)",
              fontSize: '11px',
              textTransform: 'uppercase',
              letterSpacing: '0.08em',
              color: 'var(--ag-text-muted)',
            }}
          >
            Continue Where You Left Off
          </div>

          <div
            className="aurora-panel aurora-tilt-card"
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              padding: '20px 24px',
              borderRadius: '20px',
              gap: '20px',
              cursor: 'pointer',
            }}
            onClick={() => {
              if (onOpenInEditor) onOpenInEditor(recentProject.id || recentProject.project_id);
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '18px', minWidth: 0 }}>
              <div
                style={{
                  width: '90px',
                  height: '56px',
                  borderRadius: '12px',
                  background: 'linear-gradient(135deg, #2B2652 0%, #463F85 100%)',
                  border: '1px solid rgba(255, 255, 255, 0.12)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  flexShrink: 0,
                  boxShadow: '0 4px 14px rgba(0,0,0,0.4)',
                }}
              >
                <span className="material-symbols-outlined" style={{ color: 'var(--ag-violet)', fontSize: '24px' }}>
                  movie
                </span>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', minWidth: 0 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <span
                    style={{
                      fontFamily: "var(--ag-font-display)",
                      fontSize: '16px',
                      fontWeight: 600,
                      color: 'var(--ag-text-primary)',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {recentProject.name}
                  </span>
                  <span
                    style={{
                      fontFamily: "var(--ag-font-mono)",
                      fontSize: '10px',
                      padding: '2px 8px',
                      borderRadius: '6px',
                      backgroundColor: getStatusColor(getProjectStatus(recentProject)).bg,
                      color: getStatusColor(getProjectStatus(recentProject)).color,
                    }}
                  >
                    {getProjectStatus(recentProject)}
                  </span>
                </div>
                <span style={{ fontSize: '12px', color: 'var(--ag-text-muted)' }}>
                  Last edited {formatTime(recentProject.updated_at || recentProject.created_at)} • {recentProject.clips_count || recentProject.media_pool?.length || 0} media assets
                </span>
              </div>
            </div>

            <button
              type="button"
              className="aurora-btn-primary"
              onClick={(e) => {
                e.stopPropagation();
                if (onOpenInEditor) onOpenInEditor(recentProject.id || recentProject.project_id);
              }}
              style={{ padding: '8px 18px', fontSize: '13px' }}
            >
              <span>Resume Project</span>
              <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>play_arrow</span>
            </button>
          </div>
        </section>
      )}

      {/* 4. All Projects Grid with Segmented Pill Filter */}
      <section style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '16px' }}>
          <div>
            <h2
              style={{
                margin: 0,
                fontFamily: "var(--ag-font-display)",
                fontSize: '22px',
                fontWeight: 600,
                color: 'var(--ag-text-primary)',
              }}
            >
              All Projects
            </h2>
            <span style={{ fontSize: '13px', color: 'var(--ag-text-secondary)' }}>
              {filteredProjects.length} projects found
            </span>
          </div>

          {/* Segmented Filter Pills */}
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
            {/* Sliding Pill Indicator */}
            <div
              style={{
                position: 'absolute',
                top: '4px',
                bottom: '4px',
                width: `${100 / tabsDefs.length}%`,
                left: `${(activeTabIndex * 100) / tabsDefs.length}%`,
                borderRadius: '10px',
                background: 'rgba(139, 124, 255, 0.16)',
                border: '1px solid rgba(139, 124, 255, 0.3)',
                boxShadow: '0 2px 8px rgba(0,0,0,0.25)',
                transition: 'left 0.25s cubic-bezier(0.2, 0.8, 0.2, 1)',
                pointerEvents: 'none',
              }}
            />

            {tabsDefs.map((t) => (
              <button
                key={t.key}
                type="button"
                onClick={() => setTab(t.key)}
                style={{
                  position: 'relative',
                  zIndex: 2,
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                  padding: '7px 16px',
                  border: 0,
                  background: 'transparent',
                  color: tab === t.key ? 'var(--ag-text-primary)' : 'var(--ag-text-secondary)',
                  fontFamily: "var(--ag-font-ui)",
                  fontSize: '13px',
                  fontWeight: tab === t.key ? 600 : 500,
                  cursor: 'pointer',
                  borderRadius: '10px',
                  transition: 'color 0.2s',
                }}
              >
                <span>{t.label}</span>
                <span
                  style={{
                    fontFamily: "var(--ag-font-mono)",
                    fontSize: '11px',
                    color: tab === t.key ? 'var(--ag-violet)' : 'var(--ag-text-muted)',
                  }}
                >
                  {t.count}
                </span>
              </button>
            ))}
          </div>
        </div>

        {/* Projects Cards Grid */}
        {filteredProjects.length === 0 ? (
          <div
            className="aurora-panel"
            style={{
              padding: '60px 20px',
              textAlign: 'center',
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              gap: '16px',
            }}
          >
            <FilmReelCrystal size={110} />
            <h3 style={{ margin: 0, fontFamily: "var(--ag-font-display)", fontSize: '18px', color: '#F4F5F9' }}>
              No projects in this view
            </h3>
            <p style={{ margin: 0, fontSize: '13px', color: '#9AA0B4', maxWidth: '380px' }}>
              Start by creating a new project or dropping a video into the studio.
            </p>
            <button
              type="button"
              className="aurora-btn-primary"
              onClick={onCreateNewProject}
              style={{ marginTop: '8px' }}
            >
              Create New Project
            </button>
          </div>
        ) : (
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))',
              gap: '18px',
            }}
          >
            {filteredProjects.map((proj, idx) => {
              const pal = TINT_PALETTES[idx % TINT_PALETTES.length];
              const status = getProjectStatus(proj);
              const statusColors = getStatusColor(status);

              return (
                <div
                  key={proj.id || proj.project_id || idx}
                  className="aurora-panel aurora-tilt-card"
                  style={{
                    padding: '16px',
                    borderRadius: '20px',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '12px',
                    cursor: 'pointer',
                    position: 'relative',
                  }}
                  onClick={() => {
                    if (onOpenInEditor) onOpenInEditor(proj.id || proj.project_id);
                  }}
                >
                  {/* Thumbnail / Gradient Frame */}
                  <div
                    style={{
                      width: '100%',
                      height: '140px',
                      borderRadius: '14px',
                      background: `linear-gradient(135deg, ${pal.tint} 0%, ${pal.tint2} 100%)`,
                      border: '1px solid rgba(255, 255, 255, 0.08)',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      position: 'relative',
                      overflow: 'hidden',
                    }}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '36px', color: 'rgba(255,255,255,0.3)' }}>
                      play_circle
                    </span>

                    <span
                      style={{
                        position: 'absolute',
                        top: '10px',
                        right: '10px',
                        fontFamily: "var(--ag-font-mono)",
                        fontSize: '10px',
                        fontWeight: 600,
                        padding: '3px 8px',
                        borderRadius: '6px',
                        backgroundColor: statusColors.bg,
                        color: statusColors.color,
                        backdropFilter: 'blur(8px)',
                      }}
                    >
                      {status}
                    </span>
                  </div>

                  {/* Metadata */}
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '3px' }}>
                    <div
                      style={{
                        fontFamily: "var(--ag-font-display)",
                        fontSize: '15px',
                        fontWeight: 600,
                        color: 'var(--ag-text-primary)',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {proj.name}
                    </div>
                    <div style={{ fontSize: '12px', color: 'var(--ag-text-muted)' }}>
                      Edited {formatTime(proj.updated_at || proj.created_at)}
                    </div>
                  </div>

                  {/* Hover Quick Actions */}
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      borderTop: '1px solid rgba(255, 255, 255, 0.06)',
                      paddingTop: '10px',
                      marginTop: 'auto',
                    }}
                  >
                    <span
                      style={{
                        fontSize: '11px',
                        fontFamily: "var(--ag-font-mono)",
                        color: 'var(--ag-text-secondary)',
                      }}
                    >
                      {proj.clips_count || proj.media_pool?.length || 0} clips
                    </span>

                    <div style={{ display: 'flex', gap: '4px' }}>
                      <button
                        type="button"
                        title="Rename Project"
                        onClick={(e) => {
                          e.stopPropagation();
                          if (onRenameProject) onRenameProject(proj);
                        }}
                        style={{
                          background: 'transparent',
                          border: 0,
                          color: 'var(--ag-text-muted)',
                          padding: '4px',
                          cursor: 'pointer',
                          display: 'flex',
                        }}
                      >
                        <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>edit</span>
                      </button>

                      <button
                        type="button"
                        title="Delete Project"
                        onClick={(e) => {
                          e.stopPropagation();
                          if (onDeleteProject) onDeleteProject(proj);
                        }}
                        style={{
                          background: 'transparent',
                          border: 0,
                          color: 'var(--ag-coral)',
                          padding: '4px',
                          cursor: 'pointer',
                          display: 'flex',
                        }}
                      >
                        <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>delete</span>
                      </button>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
