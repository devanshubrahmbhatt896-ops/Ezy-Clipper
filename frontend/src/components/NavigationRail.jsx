import React, { useState } from 'react';

/**
 * Aurora Floating Dock
 * Slim floating vertical glass dock (72px collapsed, expands to 236px on hover or pin).
 * Houses all primary application workspaces with glowing sliding active indicator.
 */
export default function NavigationRail({
  activeTab,
  onSelectTab,
  projectsCount = 0,
  activeJobId = null,
  jobStatus = null,
  storageStats = null,
  hardwareInfo = null,
  onOpenStorageCleanup,
  onOpenCUDASetup,
  activeProject = null,
}) {
  const [isPinned, setIsPinned] = useState(false);

  const isJobActive = Boolean(
    activeJobId &&
    jobStatus &&
    !['completed', 'failed', 'cancelled'].includes(jobStatus.status)
  );

  const formatGb = (bytes) => {
    if (!bytes) return '0 GB';
    const gb = bytes / (1024 * 1024 * 1024);
    if (gb < 0.1) return '< 0.1 GB';
    return `${gb.toFixed(1)} GB`;
  };

  const usedBytes = storageStats?.total_bytes || 0;
  const usedPercent = Math.min(100, Math.max(3, Math.round((usedBytes / (50 * 1024 * 1024 * 1024)) * 100)));
  const isCuda = Boolean(hardwareInfo?.cuda_available);

  const navItems = [
    {
      id: 'projects',
      label: 'Projects Hub',
      icon: (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
          <rect x="3" y="3" width="7" height="7" rx="2" />
          <rect x="14" y="3" width="7" height="7" rx="2" />
          <rect x="3" y="14" width="7" height="7" rx="2" />
          <rect x="14" y="14" width="7" height="7" rx="2" />
        </svg>
      ),
      badge: projectsCount > 0 ? projectsCount : null,
    },
    {
      id: 'create',
      label: 'Create Clips',
      icon: (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
          <rect x="3" y="3" width="18" height="18" rx="5" />
          <path d="M12 8v8M8 12h8" />
        </svg>
      ),
    },
    {
      id: 'processing',
      label: 'Processing',
      icon: (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83" />
        </svg>
      ),
      isPulse: isJobActive,
    },
    {
      id: 'generation',
      label: 'AI Results',
      icon: (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z" />
          <path d="M19 17v4M17 19h4" />
        </svg>
      ),
    },
    {
      id: 'editor',
      label: 'Video Editor',
      icon: (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
          <rect x="3" y="5" width="18" height="14" rx="3" />
          <path d="M8 5v14M16 5v14M3 10h5M3 14h5M16 10h5M16 14h5" />
        </svg>
      ),
      tag: 'NLE',
    },
    {
      id: 'captions',
      label: 'Caption Studio',
      icon: (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
          <rect x="3" y="5" width="18" height="14" rx="3" />
          <path d="M7 11h4M13 11h4M7 15h2M11 15h6" />
        </svg>
      ),
    },
    {
      id: 'export',
      label: 'Export Center',
      icon: (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 15V4M8 8l4-4 4 4" />
          <path d="M4 14v4a2 2 0 002 2h12a2 2 0 002-2v-4" />
        </svg>
      ),
    },
  ];

  return (
    <aside
      className={`aurora-dock ${isPinned ? 'pinned' : ''}`}
      aria-label="Application Navigation Dock"
    >
      {/* Brand Icon Header */}
      <div
        style={{
          width: '100%',
          display: 'flex',
          alignItems: 'center',
          gap: '12px',
          padding: '0 4px 18px',
          borderBottom: '1px solid rgba(255, 255, 255, 0.07)',
          marginBottom: '10px',
        }}
      >
        <div
          style={{
            width: '42px',
            height: '42px',
            borderRadius: '14px',
            background: 'var(--ag-gradient-aurora)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: 'var(--ag-glow-aurora)',
            flexShrink: 0,
            cursor: 'pointer',
          }}
          onClick={() => onSelectTab('projects')}
          title="Ezy-Clipper — Aurora Glass Studio"
        >
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#07080C" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
            <polygon points="5 3 19 12 5 21 5 3" />
          </svg>
        </div>

        <div className="aurora-dock-label" style={{ display: 'flex', flexDirection: 'column' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <span
              style={{
                fontFamily: "var(--ag-font-display)",
                fontWeight: 700,
                fontSize: '16px',
                color: 'var(--ag-text-primary)',
                letterSpacing: '-0.02em',
                lineHeight: 1.1,
              }}
            >
              Ezy-Clipper
            </span>
            <button
              type="button"
              onClick={() => setIsPinned(!isPinned)}
              title={isPinned ? 'Unpin dock' : 'Pin dock expanded'}
              style={{
                background: 'transparent',
                border: 0,
                color: isPinned ? 'var(--ag-violet)' : 'var(--ag-text-muted)',
                cursor: 'pointer',
                padding: '2px',
                display: 'flex',
                alignItems: 'center',
              }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: '15px' }}>
                {isPinned ? 'keep' : 'keep_off'}
              </span>
            </button>
          </div>
          <span
            style={{
              fontFamily: "var(--ag-font-mono)",
              fontSize: '10px',
              color: 'var(--ag-cyan)',
              letterSpacing: '0.04em',
            }}
          >
            Aurora Glass v0.2.0
          </span>
        </div>
      </div>

      {/* Main Workspace Navigation Items */}
      <nav
        style={{
          width: '100%',
          display: 'flex',
          flexDirection: 'column',
          gap: '6px',
          flex: 1,
        }}
      >
        {navItems.map((item) => {
          const isActive =
            activeTab === item.id ||
            (item.id === 'create' && activeTab === 'new') ||
            (item.id === 'generation' && activeTab === 'results');

          return (
            <button
              key={item.id}
              type="button"
              className={`aurora-dock-nav-item ${isActive ? 'active' : ''}`}
              onClick={() => onSelectTab(item.id)}
              title={item.label}
              style={{
                justifyContent: 'flex-start',
              }}
            >
              <div
                className="aurora-dock-icon"
                style={{
                  color: isActive
                    ? 'var(--ag-violet)'
                    : item.isPulse
                    ? 'var(--ag-cyan)'
                    : 'inherit',
                  position: 'relative',
                }}
              >
                {item.icon}
                {item.isPulse && (
                  <span
                    style={{
                      position: 'absolute',
                      top: '-2px',
                      right: '-2px',
                      width: '7px',
                      height: '7px',
                      borderRadius: '50%',
                      background: 'var(--ag-cyan)',
                      boxShadow: '0 0 8px var(--ag-cyan)',
                      animation: 'pulse 1.8s infinite',
                    }}
                  />
                )}
              </div>

              <span className="aurora-dock-label" style={{ flex: 1, textAlign: 'left' }}>
                {item.label}
              </span>

              {item.badge != null && (
                <span
                  className="aurora-dock-label"
                  style={{
                    fontFamily: "var(--ag-font-mono)",
                    fontSize: '11px',
                    color: 'var(--ag-violet)',
                    background: 'rgba(139, 124, 255, 0.15)',
                    padding: '1px 6px',
                    borderRadius: '6px',
                  }}
                >
                  {item.badge}
                </span>
              )}

              {item.tag && (
                <span
                  className="aurora-dock-label"
                  style={{
                    fontFamily: "var(--ag-font-mono)",
                    fontSize: '10px',
                    color: 'var(--ag-cyan)',
                    background: 'rgba(61, 224, 255, 0.12)',
                    padding: '1px 5px',
                    borderRadius: '5px',
                  }}
                >
                  {item.tag}
                </span>
              )}

              {item.isPulse && (
                <span
                  className="aurora-dock-label"
                  style={{
                    fontFamily: "var(--ag-font-mono)",
                    fontSize: '10px',
                    color: 'var(--ag-cyan)',
                    background: 'rgba(61, 224, 255, 0.15)',
                    padding: '1px 6px',
                    borderRadius: '6px',
                    fontWeight: 600,
                  }}
                >
                  LIVE
                </span>
              )}
            </button>
          );
        })}
      </nav>

      {/* Settings Navigation Item (Bottom) */}
      <div
        style={{
          width: '100%',
          display: 'flex',
          flexDirection: 'column',
          gap: '8px',
          borderTop: '1px solid rgba(255, 255, 255, 0.07)',
          paddingTop: '12px',
          marginTop: 'auto',
        }}
      >
        <button
          type="button"
          className={`aurora-dock-nav-item ${activeTab === 'settings' ? 'active' : ''}`}
          onClick={() => onSelectTab('settings')}
          title="Settings & Storage"
        >
          <div className="aurora-dock-icon">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="12" r="3" />
              <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
            </svg>
          </div>
          <span className="aurora-dock-label" style={{ flex: 1, textAlign: 'left' }}>
            Settings &amp; Storage
          </span>
        </button>

        {/* Disk Cache Indicator Capsule */}
        <div
          onClick={onOpenStorageCleanup}
          title={`Disk Cache: ${formatGb(usedBytes)} used. Click to safely clean temporary assets.`}
          style={{
            width: '100%',
            padding: '8px 10px',
            borderRadius: '12px',
            background: 'rgba(255, 255, 255, 0.03)',
            border: '1px solid rgba(255, 255, 255, 0.06)',
            cursor: 'pointer',
            display: 'flex',
            flexDirection: 'column',
            gap: '6px',
            boxSizing: 'border-box',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <span
              className="material-symbols-outlined"
              style={{ fontSize: '16px', color: 'var(--ag-text-muted)' }}
            >
              folder_zip
            </span>
            <span
              className="aurora-dock-label"
              style={{
                fontFamily: "var(--ag-font-mono)",
                fontSize: '11px',
                color: 'var(--ag-text-primary)',
              }}
            >
              {formatGb(usedBytes)}
            </span>
          </div>
          <div
            style={{
              height: '3px',
              width: '100%',
              borderRadius: '2px',
              backgroundColor: 'rgba(255, 255, 255, 0.08)',
              overflow: 'hidden',
            }}
          >
            <div
              style={{
                width: `${usedPercent}%`,
                height: '100%',
                borderRadius: '2px',
                background: 'var(--ag-gradient-aurora)',
                transition: 'width 0.3s ease',
              }}
            />
          </div>
        </div>

        {/* Hardware Status Capsule */}
        <div
          onClick={onOpenCUDASetup}
          title={isCuda ? 'NVIDIA GPU Acceleration Active (NVENC / CUDA)' : 'CPU Mode (Safe Software Fallback)'}
          style={{
            width: '100%',
            display: 'flex',
            alignItems: 'center',
            gap: '8px',
            padding: '6px 10px',
            borderRadius: '10px',
            background: isCuda ? 'rgba(77, 240, 176, 0.08)' : 'rgba(255, 200, 107, 0.08)',
            border: `1px solid ${isCuda ? 'rgba(77, 240, 176, 0.25)' : 'rgba(255, 200, 107, 0.25)'}`,
            cursor: 'pointer',
            boxSizing: 'border-box',
          }}
        >
          <i
            style={{
              width: '7px',
              height: '7px',
              borderRadius: '50%',
              backgroundColor: isCuda ? 'var(--ag-mint)' : 'var(--ag-amber)',
              boxShadow: `0 0 8px ${isCuda ? 'var(--ag-mint)' : 'var(--ag-amber)'}`,
              flexShrink: 0,
            }}
          />
          <span
            className="aurora-dock-label"
            style={{
              fontFamily: "var(--ag-font-mono)",
              fontSize: '10px',
              fontWeight: 600,
              color: isCuda ? 'var(--ag-mint)' : 'var(--ag-amber)',
              letterSpacing: '0.04em',
            }}
          >
            {isCuda ? 'GPU ACCELERATED' : 'CPU FALLBACK'}
          </span>
        </div>
      </div>
    </aside>
  );
}
