import React from 'react';

/**
 * Aurora Transparent Top Bar
 * Top navigation chrome featuring project breadcrumb, centered Ctrl+K command palette trigger,
 * real hardware diagnostics capsule, and primary studio actions.
 */
export default function ApplicationHeader({
  activeProject,
  hardwareInfo,
  onNewProject,
  onImportMedia,
  onOpenSettings,
  onOpenCommandPalette,
  searchQuery = '',
  onSearchChange,
}) {
  const isCuda = Boolean(hardwareInfo?.cuda_available);
  const hardwareLabel = isCuda
    ? (hardwareInfo?.device_name ? `CUDA • ${hardwareInfo.device_name}` : 'NVIDIA RTX (NVENC)')
    : 'CPU libx264';

  const hardwareTooltip = isCuda
    ? 'Hardware acceleration enabled: NVIDIA NVENC hardware encoder active with libx264 fallback'
    : 'Software encoding active: libx264 CPU fallback running safely';

  return (
    <header
      style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        gap: '16px',
        width: '100%',
        padding: '12px 20px',
        boxSizing: 'border-box',
        borderBottom: '1px solid var(--ag-glass-border)',
        backgroundColor: 'rgba(14, 16, 22, 0.45)',
        backdropFilter: 'blur(20px)',
        WebkitBackdropFilter: 'blur(20px)',
      }}
    >
      {/* Left: Breadcrumbs & Current Project Name */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', minWidth: '160px' }}>
        <span
          style={{
            fontFamily: "var(--ag-font-ui)",
            fontSize: '13px',
            color: 'var(--ag-text-muted)',
            fontWeight: 500,
          }}
        >
          Studio
        </span>
        <span style={{ color: 'rgba(255, 255, 255, 0.2)', fontSize: '13px' }}>/</span>
        <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
          <span
            className="material-symbols-outlined"
            style={{ fontSize: '16px', color: 'var(--ag-violet)' }}
          >
            movie
          </span>
          <span
            style={{
              fontFamily: "var(--ag-font-display)",
              fontSize: '14px',
              fontWeight: 600,
              color: 'var(--ag-text-primary)',
              maxWidth: '180px',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {activeProject?.name || 'Quick Session'}
          </span>
        </div>
      </div>

      {/* Center: Command Palette Trigger Pill (Ctrl+K) */}
      <button
        type="button"
        onClick={onOpenCommandPalette}
        title="Open Command Palette (Ctrl+K)"
        style={{
          flex: '0 1 360px',
          height: '38px',
          display: 'flex',
          alignItems: 'center',
          gap: '10px',
          padding: '0 14px',
          borderRadius: '9999px',
          backgroundColor: 'rgba(22, 25, 35, 0.75)',
          border: '1px solid rgba(255, 255, 255, 0.08)',
          boxShadow: 'inset 0 1px 0 rgba(255, 255, 255, 0.05)',
          cursor: 'pointer',
          color: 'var(--ag-text-secondary)',
          transition: 'all 0.2s cubic-bezier(0.2, 0.8, 0.2, 1)',
        }}
        onMouseEnter={(e) => {
          e.currentTarget.style.borderColor = 'rgba(139, 124, 255, 0.35)';
          e.currentTarget.style.backgroundColor = 'rgba(22, 25, 35, 0.95)';
        }}
        onMouseLeave={(e) => {
          e.currentTarget.style.borderColor = 'rgba(255, 255, 255, 0.08)';
          e.currentTarget.style.backgroundColor = 'rgba(22, 25, 35, 0.75)';
        }}
      >
        <span
          className="material-symbols-outlined"
          style={{ fontSize: '18px', color: 'var(--ag-violet)' }}
        >
          search
        </span>
        <span
          style={{
            flex: 1,
            textAlign: 'left',
            fontFamily: "var(--ag-font-ui)",
            fontSize: '13px',
            color: 'var(--ag-text-secondary)',
          }}
        >
          Type a command, search projects...
        </span>
        <kbd
          style={{
            fontFamily: "var(--ag-font-mono)",
            fontSize: '11px',
            color: 'var(--ag-text-muted)',
            backgroundColor: 'rgba(255, 255, 255, 0.06)',
            border: '1px solid rgba(255, 255, 255, 0.1)',
            borderRadius: '6px',
            padding: '2px 7px',
          }}
        >
          Ctrl K
        </kbd>
      </button>

      {/* Right: Hardware Telemetry Capsule & Quick Actions */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
        {/* Hardware Status Capsule */}
        <span
          title={hardwareTooltip}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '8px',
            height: '34px',
            padding: '0 12px',
            borderRadius: '9999px',
            backgroundColor: isCuda ? 'rgba(77, 240, 176, 0.08)' : 'rgba(255, 200, 107, 0.08)',
            border: `1px solid ${isCuda ? 'rgba(77, 240, 176, 0.25)' : 'rgba(255, 200, 107, 0.25)'}`,
            fontFamily: "var(--ag-font-mono)",
            fontSize: '12px',
            color: isCuda ? 'var(--ag-mint)' : 'var(--ag-amber)',
            userSelect: 'none',
          }}
        >
          <i
            style={{
              width: '7px',
              height: '7px',
              borderRadius: '50%',
              backgroundColor: isCuda ? 'var(--ag-mint)' : 'var(--ag-amber)',
              boxShadow: `0 0 8px ${isCuda ? 'var(--ag-mint)' : 'var(--ag-amber)'}`,
              animation: 'pulse 2.4s ease-in-out infinite',
            }}
          />
          <span style={{ maxWidth: '160px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {hardwareLabel}
          </span>
        </span>

        {/* Import Media Button */}
        <button
          type="button"
          className="aurora-btn-ghost"
          onClick={onImportMedia}
          style={{ height: '36px', padding: '0 14px', fontSize: '13px' }}
        >
          <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
            upload
          </span>
          <span>Import</span>
        </button>

        {/* New Project Primary Action */}
        <button
          type="button"
          className="aurora-btn-primary"
          onClick={onNewProject}
          style={{ height: '36px', padding: '0 16px', fontSize: '13px' }}
        >
          <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
            add
          </span>
          <span>New Project</span>
        </button>
      </div>
    </header>
  );
}
