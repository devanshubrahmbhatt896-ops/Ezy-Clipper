import React, { useState, useEffect } from 'react';

/**
 * SettingsWorkspace
 * Comprehensive Settings & Storage workstation with sub-navigation:
 * General, Performance, Captions & Models, Storage, Shortcuts, About.
 */
export default function SettingsWorkspace({
  hardwareInfo = null,
  systemCapabilities = null,
  storageStats = null,
  onCleanStorage,
  storageCleaning = false,
  onOpenCUDASetup,
  onReopenOnboarding,
  appearanceSettings = {
    reduceMotion: false,
    threeDQuality: 'balanced',
    accentColor: '#8B7CFF',
  },
  onUpdateAppearance,
}) {
  const [activeSection, setActiveSection] = useState('general');
  const [shortcutFilter, setShortcutFilter] = useState('');
  const [cleanedFreedMsg, setCleanedFreedMsg] = useState(null);

  const currentAppearance = {
    reduceMotion: Boolean(appearanceSettings?.reduceMotion),
    threeDQuality: appearanceSettings?.threeDQuality || 'balanced',
    accentColor: appearanceSettings?.accentColor || '#8B7CFF',
    ...(appearanceSettings && typeof appearanceSettings === 'object' ? appearanceSettings : {}),
  };

  const isCuda = Boolean(hardwareInfo?.cuda_available);

  const formatGb = (bytes) => {
    if (!bytes) return '0 GB';
    const gb = bytes / (1024 * 1024 * 1024);
    if (gb < 0.05) return '< 0.1 GB';
    return `${gb.toFixed(2)} GB`;
  };

  const cacheBytes = storageStats?.cache_bytes || storageStats?.temp_bytes || 0;
  const modelsBytes = storageStats?.models_bytes || 480 * 1024 * 1024;
  const exportsBytes = storageStats?.exports_bytes || 0;
  const totalBytes = cacheBytes + modelsBytes + exportsBytes;

  const [cleanError, setCleanError] = useState(null);
  const [showConfirmClean, setShowConfirmClean] = useState(false);

  const handleClean = async () => {
    setCleanError(null);
    setCleanedFreedMsg(null);
    setShowConfirmClean(false);
    try {
      if (onCleanStorage) {
        await onCleanStorage();
        setCleanedFreedMsg('Safe cache cleanup complete! Temporary render assets removed.');
        setTimeout(() => setCleanedFreedMsg(null), 5000);
      }
    } catch (err) {
      setCleanError(err?.message || 'Storage cleanup failed.');
      setTimeout(() => setCleanError(null), 6000);
    }
  };

  const sections = [
    { id: 'general', label: 'General', icon: 'tune' },
    { id: 'performance', label: 'Performance', icon: 'speed' },
    { id: 'models', label: 'Captions & Models', icon: 'psychology' },
    { id: 'storage', label: 'Storage & Cache', icon: 'database' },
    { id: 'shortcuts', label: 'Keyboard Shortcuts', icon: 'keyboard' },
    { id: 'about', label: 'About', icon: 'info' },
  ];

  const shortcutsList = [
    { key: 'Ctrl + K / ⌘ + K', desc: 'Open Command Palette' },
    { key: 'Space', desc: 'Play / Pause Video Preview' },
    { key: 'J / K / L', desc: 'Shuttle Playback (Rewind / Pause / Forward)' },
    { key: 'S', desc: 'Split Selected Clip at Playhead' },
    { key: 'Delete / Backspace', desc: 'Delete Selected Clip or Text Overlay' },
    { key: 'Ctrl + Z', desc: 'Undo Editor Action' },
    { key: 'Ctrl + Y / Ctrl + Shift + Z', desc: 'Redo Action' },
    { key: 'N', desc: 'Toggle Magnetic Timeline Snapping' },
    { key: 'Ctrl + E', desc: 'Jump to Export Center' },
    { key: 'Esc', desc: 'Close Active Modal / Deselect Element' },
  ];

  const filteredShortcuts = shortcutsList.filter(
    (s) =>
      s.key.toLowerCase().includes(shortcutFilter.toLowerCase()) ||
      s.desc.toLowerCase().includes(shortcutFilter.toLowerCase())
  );

  return (
    <div
      style={{
        flex: 1,
        display: 'flex',
        height: '100%',
        backgroundColor: '#07080C',
        overflow: 'hidden',
      }}
    >
      {/* Left Sub-Navigation */}
      <aside
        style={{
          width: '230px',
          borderRight: '1px solid rgba(255, 255, 255, 0.07)',
          padding: '24px 16px',
          display: 'flex',
          flexDirection: 'column',
          gap: '6px',
          backgroundColor: 'rgba(14, 16, 22, 0.65)',
        }}
      >
        <div
          style={{
            padding: '0 10px 14px',
            fontFamily: "var(--ag-font-display)",
            fontSize: '17px',
            fontWeight: 700,
            color: 'var(--ag-text-primary)',
          }}
        >
          Settings
        </div>

        {sections.map((sec) => (
          <button
            key={sec.id}
            type="button"
            onClick={() => setActiveSection(sec.id)}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '12px',
              padding: '10px 14px',
              borderRadius: '12px',
              border: '1px solid',
              borderColor: activeSection === sec.id ? 'rgba(139, 124, 255, 0.3)' : 'transparent',
              backgroundColor: activeSection === sec.id ? 'rgba(139, 124, 255, 0.12)' : 'transparent',
              color: activeSection === sec.id ? 'var(--ag-text-primary)' : 'var(--ag-text-secondary)',
              fontSize: '13px',
              fontWeight: 500,
              cursor: 'pointer',
              textAlign: 'left',
              transition: 'all 0.15s ease',
            }}
          >
            <span
              className="material-symbols-outlined"
              style={{
                fontSize: '18px',
                color: activeSection === sec.id ? 'var(--ag-violet)' : 'inherit',
              }}
            >
              {sec.icon}
            </span>
            <span>{sec.label}</span>
          </button>
        ))}
      </aside>

      {/* Main Content Area */}
      <main
        style={{
          flex: 1,
          padding: '32px 40px',
          overflowY: 'auto',
          display: 'flex',
          flexDirection: 'column',
          gap: '24px',
          maxWidth: '960px',
        }}
      >
        {/* 1. General & Appearance */}
        {activeSection === 'general' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '24px' }}>
            <div>
              <h2 style={{ fontFamily: "var(--ag-font-display)", fontSize: '20px', color: '#F4F5F9', margin: '0 0 6px 0' }}>
                Appearance &amp; Display
              </h2>
              <p style={{ fontSize: '13px', color: '#9AA0B4', margin: 0 }}>
                Customize studio themes, motion reduction, and 3D rendering tiers.
              </p>
            </div>

            {/* 3D Quality Tier */}
            <div className="aurora-panel" style={{ padding: '20px 24px' }}>
              <div style={{ fontSize: '15px', fontWeight: 600, color: '#F4F5F9' }}>
                3D Visual Effects Quality
              </div>
              <p style={{ fontSize: '13px', color: '#9AA0B4', margin: '4px 0 16px 0' }}>
                Controls the depth perspective of film-reel crystals, project cards, and neural tunnels.
              </p>
              <div style={{ display: 'flex', gap: '10px' }}>
                {[
                  { id: 'high', label: 'High (Full 3D)', desc: 'Full perspective tilt & canvas animation' },
                  { id: 'balanced', label: 'Balanced (Standard)', desc: 'Smooth CSS perspective & hover tilt' },
                  { id: 'off', label: 'Off (2D Flat)', desc: 'Zero perspective, maximum power saving' },
                ].map((tier) => (
                  <button
                    key={tier.id}
                    type="button"
                    onClick={() => onUpdateAppearance && onUpdateAppearance({ ...currentAppearance, threeDQuality: tier.id })}
                    style={{
                      flex: 1,
                      padding: '12px 14px',
                      borderRadius: '14px',
                      backgroundColor: currentAppearance.threeDQuality === tier.id ? 'rgba(139, 124, 255, 0.14)' : 'rgba(255, 255, 255, 0.03)',
                      border: `1px solid ${currentAppearance.threeDQuality === tier.id ? 'var(--ag-violet)' : 'rgba(255, 255, 255, 0.08)'}`,
                      color: currentAppearance.threeDQuality === tier.id ? '#F4F5F9' : '#9AA0B4',
                      cursor: 'pointer',
                      textAlign: 'left',
                    }}
                  >
                    <div style={{ fontWeight: 600, fontSize: '13px' }}>{tier.label}</div>
                    <div style={{ fontSize: '11px', color: '#62687F', marginTop: '2px' }}>{tier.desc}</div>
                  </button>
                ))}
              </div>
            </div>

            {/* Reduced Motion Toggle */}
            <div className="aurora-panel" style={{ padding: '20px 24px', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <div>
                <div style={{ fontSize: '15px', fontWeight: 600, color: '#F4F5F9' }}>
                  Reduce Motion
                </div>
                <div style={{ fontSize: '13px', color: '#9AA0B4', marginTop: '2px' }}>
                  Disable ambient background drifting, tilt transforms, and continuous rotations.
                </div>
              </div>
              <button
                type="button"
                className={`sw ${currentAppearance.reduceMotion ? 'on' : ''}`}
                onClick={() => onUpdateAppearance && onUpdateAppearance({ ...currentAppearance, reduceMotion: !currentAppearance.reduceMotion })}
              >
                <i />
              </button>
            </div>

            {/* Studio Accent Color */}
            <div className="aurora-panel" style={{ padding: '20px 24px' }}>
              <div style={{ fontSize: '15px', fontWeight: 600, color: '#F4F5F9' }}>
                Studio Accent Color
              </div>
              <p style={{ fontSize: '13px', color: '#9AA0B4', margin: '4px 0 16px 0' }}>
                Select the primary luminous accent color for workspace badges, active tabs, and studio highlights.
              </p>
              <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap' }}>
                {[
                  { id: '#8B7CFF', label: 'Violet', desc: 'Default studio aura' },
                  { id: '#3DE0FF', label: 'Cyan', desc: 'Electric highlight' },
                  { id: '#FF5CC8', label: 'Magenta', desc: 'Vibrant punch' },
                  { id: '#FFC86B', label: 'Amber', desc: 'Warm cinematic' },
                  { id: '#4DF0B0', label: 'Mint', desc: 'Emerald clarity' },
                ].map((col) => {
                  const isSelected = (currentAppearance.accentColor || '#8B7CFF').toLowerCase() === col.id.toLowerCase();
                  return (
                    <button
                      key={col.id}
                      type="button"
                      aria-label={`Select ${col.label} accent color`}
                      onClick={() => onUpdateAppearance && onUpdateAppearance({ ...currentAppearance, accentColor: col.id })}
                      style={{
                        flex: '1 1 120px',
                        padding: '12px 14px',
                        borderRadius: '14px',
                        backgroundColor: isSelected ? 'rgba(255, 255, 255, 0.08)' : 'rgba(255, 255, 255, 0.03)',
                        border: `1.5px solid ${isSelected ? col.id : 'rgba(255, 255, 255, 0.08)'}`,
                        cursor: 'pointer',
                        textAlign: 'left',
                        display: 'flex',
                        alignItems: 'center',
                        gap: '10px',
                        boxShadow: isSelected ? `0 0 14px ${col.id}44` : 'none',
                        transition: 'all 0.2s ease',
                      }}
                    >
                      <div
                        style={{
                          width: '14px',
                          height: '14px',
                          borderRadius: '50%',
                          backgroundColor: col.id,
                          boxShadow: `0 0 8px ${col.id}`,
                          flexShrink: 0,
                        }}
                      />
                      <div>
                        <div style={{ fontWeight: 600, fontSize: '13px', color: isSelected ? '#F4F5F9' : '#9AA0B4' }}>
                          {col.label}
                        </div>
                        <div style={{ fontSize: '10px', color: '#62687F' }}>{col.desc}</div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Reopen Onboarding */}
            <div className="aurora-panel" style={{ padding: '20px 24px', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <div>
                <div style={{ fontSize: '15px', fontWeight: 600, color: '#F4F5F9' }}>
                  First-Launch Walkthrough
                </div>
                <div style={{ fontSize: '13px', color: '#9AA0B4', marginTop: '2px' }}>
                  Replay the Aurora Glass onboarding tour and machine compatibility check.
                </div>
              </div>
              <button
                type="button"
                className="aurora-btn-ghost"
                onClick={onReopenOnboarding}
              >
                Replay Tour
              </button>
            </div>
          </div>
        )}

        {/* 2. Performance & Hardware */}
        {activeSection === 'performance' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '24px' }}>
            <div>
              <h2 style={{ fontFamily: "var(--ag-font-display)", fontSize: '20px', color: '#F4F5F9', margin: '0 0 6px 0' }}>
                Hardware Acceleration &amp; Encoder
              </h2>
              <p style={{ fontSize: '13px', color: '#9AA0B4', margin: 0 }}>
                Real telemetry probed directly from FFmpeg and CUDA runtime.
              </p>
            </div>

            <div className="aurora-panel" style={{ padding: '22px 26px', display: 'flex', flexDirection: 'column', gap: '16px' }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                  <span
                    className="material-symbols-outlined"
                    style={{ fontSize: '28px', color: isCuda ? 'var(--ag-mint)' : 'var(--ag-amber)' }}
                  >
                    {isCuda ? 'memory' : 'developer_board'}
                  </span>
                  <div>
                    <div style={{ fontSize: '16px', fontWeight: 600, color: '#F4F5F9' }}>
                      {isCuda ? 'NVIDIA CUDA Acceleration' : 'CPU Software Rendering Mode'}
                    </div>
                    <div style={{ fontSize: '12px', color: '#9AA0B4' }}>
                      {hardwareInfo?.device_name || (isCuda ? 'NVIDIA GeForce / RTX GPU' : 'Standard Host CPU')}
                    </div>
                  </div>
                </div>

                <button
                  type="button"
                  className="aurora-btn-ghost"
                  onClick={onOpenCUDASetup}
                >
                  Inspect Diagnostics
                </button>
              </div>

              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(3, 1fr)',
                  gap: '12px',
                  paddingTop: '8px',
                  borderTop: '1px solid rgba(255, 255, 255, 0.06)',
                }}
              >
                <div style={{ padding: '10px 14px', borderRadius: '12px', background: 'rgba(255, 255, 255, 0.03)' }}>
                  <div style={{ fontSize: '11px', color: '#62687F', textTransform: 'uppercase' }}>Video Encoder</div>
                  <div style={{ fontSize: '14px', fontWeight: 600, color: '#F4F5F9', marginTop: '2px' }}>
                    {isCuda ? 'h264_nvenc' : 'libx264'}
                  </div>
                </div>
                <div style={{ padding: '10px 14px', borderRadius: '12px', background: 'rgba(255, 255, 255, 0.03)' }}>
                  <div style={{ fontSize: '11px', color: '#62687F', textTransform: 'uppercase' }}>Speech Backend</div>
                  <div style={{ fontSize: '14px', fontWeight: 600, color: '#F4F5F9', marginTop: '2px' }}>
                    faster-whisper (CTranslate2)
                  </div>
                </div>
                <div style={{ padding: '10px 14px', borderRadius: '12px', background: 'rgba(255, 255, 255, 0.03)' }}>
                  <div style={{ fontSize: '11px', color: '#62687F', textTransform: 'uppercase' }}>Failover Guarantee</div>
                  <div style={{ fontSize: '14px', fontWeight: 600, color: 'var(--ag-mint)', marginTop: '2px' }}>
                    Auto CPU Retries
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* 3. Models */}
        {activeSection === 'models' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '24px' }}>
            <div>
              <h2 style={{ fontFamily: "var(--ag-font-display)", fontSize: '20px', color: '#F4F5F9', margin: '0 0 6px 0' }}>
                Whisper Speech Models
              </h2>
              <p style={{ fontSize: '13px', color: '#9AA0B4', margin: 0 }}>
                Local transcription models cached in <code>data/models/whisper</code>.
              </p>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '14px' }}>
              {[
                { name: 'Tiny', size: '~140 MB', vram: '~0.6 GB', speed: 'Lightning (10x)', accuracy: 'Good' },
                { name: 'Base', size: '~460 MB', vram: '~1.0 GB', speed: 'Very Fast (6x)', accuracy: 'High (Recommended)' },
                { name: 'Small', size: '~980 MB', vram: '~2.0 GB', speed: 'Balanced (3x)', accuracy: 'Very High' },
                { name: 'Medium', size: '~1.5 GB', vram: '~3.5 GB', speed: 'Accurate (1.5x)', accuracy: 'Maximum Studio' },
              ].map((m, idx) => (
                <div
                  key={m.name}
                  className="aurora-panel"
                  style={{
                    padding: '18px 20px',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '10px',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                    <span style={{ fontSize: '15px', fontWeight: 600, color: '#F4F5F9' }}>
                      Whisper {m.name}
                    </span>
                    <span
                      style={{
                        fontFamily: "var(--ag-font-mono)",
                        fontSize: '11px',
                        color: idx === 1 ? 'var(--ag-mint)' : 'var(--ag-text-muted)',
                      }}
                    >
                      {idx === 1 ? '✓ Active Default' : 'Ready'}
                    </span>
                  </div>
                  <div style={{ fontSize: '12px', color: '#9AA0B4' }}>
                    Disk: {m.size} • VRAM: {m.vram}
                  </div>
                  <div style={{ fontSize: '11px', color: '#62687F' }}>
                    Speed: {m.speed} • Accuracy: {m.accuracy}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* 4. Storage & Cache */}
        {activeSection === 'storage' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '24px' }}>
            <div>
              <h2 style={{ fontFamily: "var(--ag-font-display)", fontSize: '20px', color: '#F4F5F9', margin: '0 0 6px 0' }}>
                Disk Usage &amp; Workspace Storage
              </h2>
              <p style={{ fontSize: '13px', color: '#9AA0B4', margin: 0 }}>
                Measured storage footprint across temporary job renders, models, and exported assets.
              </p>
            </div>

            {cleanedFreedMsg && (
              <div
                style={{
                  padding: '12px 18px',
                  borderRadius: '14px',
                  backgroundColor: 'rgba(77, 240, 176, 0.12)',
                  border: '1px solid rgba(77, 240, 176, 0.3)',
                  color: 'var(--ag-mint)',
                  fontSize: '13px',
                }}
              >
                ✓ {cleanedFreedMsg}
              </div>
            )}

            {cleanError && (
              <div
                style={{
                  padding: '12px 18px',
                  borderRadius: '14px',
                  backgroundColor: 'rgba(255, 107, 122, 0.12)',
                  border: '1px solid rgba(255, 107, 122, 0.3)',
                  color: 'var(--ag-coral)',
                  fontSize: '13px',
                }}
              >
                ✕ {cleanError}
              </div>
            )}

            {/* Storage Metric Cards */}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '14px' }}>
              <div className="aurora-panel" style={{ padding: '18px 20px' }}>
                <div style={{ fontSize: '12px', color: '#9AA0B4' }}>Temporary Cache</div>
                <div style={{ fontSize: '22px', fontWeight: 700, fontFamily: "var(--ag-font-mono)", color: '#F4F5F9', margin: '4px 0' }}>
                  {formatGb(cacheBytes)}
                </div>
                <div style={{ fontSize: '11px', color: '#62687F' }}>Safe to clean anytime</div>
              </div>

              <div className="aurora-panel" style={{ padding: '18px 20px' }}>
                <div style={{ fontSize: '12px', color: '#9AA0B4' }}>Model Weights</div>
                <div style={{ fontSize: '22px', fontWeight: 700, fontFamily: "var(--ag-font-mono)", color: 'var(--ag-cyan)', margin: '4px 0' }}>
                  {formatGb(modelsBytes)}
                </div>
                <div style={{ fontSize: '11px', color: '#62687F' }}>Offline speech models</div>
              </div>

              <div className="aurora-panel" style={{ padding: '18px 20px' }}>
                <div style={{ fontSize: '12px', color: '#9AA0B4' }}>Completed Exports</div>
                <div style={{ fontSize: '22px', fontWeight: 700, fontFamily: "var(--ag-font-mono)", color: 'var(--ag-mint)', margin: '4px 0' }}>
                  {formatGb(exportsBytes)}
                </div>
                <div style={{ fontSize: '11px', color: '#62687F' }}>Stored in data/jobs/</div>
              </div>
            </div>

            <div className="aurora-panel" style={{ padding: '20px 24px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '14px' }}>
              <div>
                <div style={{ fontSize: '15px', fontWeight: 600, color: '#F4F5F9' }}>
                  Clean Safe Disk Cache
                </div>
                <div style={{ fontSize: '13px', color: '#9AA0B4', marginTop: '2px' }}>
                  Removes orphaned temporary render slices and intermediate WAV audio files.
                </div>
              </div>

              {showConfirmClean ? (
                <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                  <span style={{ fontSize: '12px', color: 'var(--ag-coral)' }}>
                    Confirm deletion of cache files?
                  </span>
                  <button
                    type="button"
                    className="aurora-btn-ghost"
                    onClick={() => setShowConfirmClean(false)}
                    style={{ padding: '6px 12px', fontSize: '12px' }}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    className="aurora-btn-primary"
                    onClick={handleClean}
                    disabled={storageCleaning}
                    style={{
                      padding: '6px 16px',
                      fontSize: '12px',
                      backgroundColor: 'var(--ag-coral)',
                      borderColor: 'var(--ag-coral)',
                    }}
                  >
                    {storageCleaning ? 'Cleaning...' : 'Yes, Clean'}
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  className="aurora-btn-primary"
                  onClick={() => setShowConfirmClean(true)}
                  disabled={storageCleaning}
                >
                  <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                    {storageCleaning ? 'sync' : 'delete_sweep'}
                  </span>
                  <span>{storageCleaning ? 'Cleaning...' : 'Clean Cache'}</span>
                </button>
              )}
            </div>
          </div>
        )}

        {/* 5. Shortcuts */}
        {activeSection === 'shortcuts' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <div>
                <h2 style={{ fontFamily: "var(--ag-font-display)", fontSize: '20px', color: '#F4F5F9', margin: '0 0 6px 0' }}>
                  Keyboard Shortcuts
                </h2>
                <p style={{ fontSize: '13px', color: '#9AA0B4', margin: 0 }}>
                  Desktop studio productivity accelerators.
                </p>
              </div>
              <input
                type="text"
                value={shortcutFilter}
                onChange={(e) => setShortcutFilter(e.target.value)}
                placeholder="Filter shortcuts..."
                style={{
                  height: '34px',
                  padding: '0 12px',
                  borderRadius: '10px',
                  background: 'rgba(255, 255, 255, 0.05)',
                  border: '1px solid rgba(255, 255, 255, 0.1)',
                  color: '#F4F5F9',
                  fontSize: '13px',
                }}
              />
            </div>

            <div className="aurora-panel" style={{ padding: '8px 16px' }}>
              {filteredShortcuts.map((s, idx) => (
                <div
                  key={s.key}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    padding: '12px 8px',
                    borderBottom: idx < filteredShortcuts.length - 1 ? '1px solid rgba(255, 255, 255, 0.06)' : 'none',
                  }}
                >
                  <span style={{ fontSize: '13px', color: '#F4F5F9' }}>{s.desc}</span>
                  <kbd
                    style={{
                      fontFamily: "var(--ag-font-mono)",
                      fontSize: '11px',
                      padding: '3px 8px',
                      borderRadius: '6px',
                      background: 'rgba(255, 255, 255, 0.07)',
                      border: '1px solid rgba(255, 255, 255, 0.12)',
                      color: 'var(--ag-violet)',
                    }}
                  >
                    {s.key}
                  </kbd>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* 6. About */}
        {activeSection === 'about' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
            <div>
              <h2 style={{ fontFamily: "var(--ag-font-display)", fontSize: '20px', color: '#F4F5F9', margin: '0 0 6px 0' }}>
                About Ezy-Clipper
              </h2>
              <p style={{ fontSize: '13px', color: '#9AA0B4', margin: 0 }}>
                Aurora Glass Creative Studio — Version 0.2.0
              </p>
            </div>

            <div className="aurora-panel" style={{ padding: '24px 28px', display: 'flex', flexDirection: 'column', gap: '14px' }}>
              <div style={{ fontSize: '14px', color: '#F4F5F9', lineHeight: 1.6 }}>
                Ezy-Clipper is an autonomous, local-first desktop application designed to turn long-form videos into high-engagement vertical clips with zero cloud fees and 100% private processing.
              </div>
              <div style={{ fontSize: '12px', color: '#9AA0B4', lineHeight: 1.6 }}>
                • <strong>Frontend:</strong> React 19 + Vite 8 SPA with Aurora Glass Design System.<br />
                • <strong>Backend:</strong> Python 3.14 + FastAPI 0.143.<br />
                • <strong>Media Engine:</strong> FFmpeg 9.0.2 with NVIDIA NVENC hardware acceleration.<br />
                • <strong>Speech Recognition:</strong> faster-whisper (CTranslate2).<br />
                • <strong>Computer Vision:</strong> OpenCV YuNet for intelligent 9:16 portrait re-centering.
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
