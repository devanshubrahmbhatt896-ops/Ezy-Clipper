import React, { useState } from 'react';
import FilmReelCrystal from './FilmReelCrystal';

/**
 * SplashOnboardingModal
 * First-launch welcome experience introducing Aurora Glass and verifying hardware capabilities.
 */
export default function SplashOnboardingModal({
  isOpen,
  onClose,
  hardwareInfo = null,
  systemCapabilities = null,
  onOpenCreate,
}) {
  const [step, setStep] = useState(0);

  if (!isOpen) return null;

  const isCuda = Boolean(hardwareInfo?.cuda_available);
  const deviceName = hardwareInfo?.device_name || (isCuda ? 'NVIDIA GPU (CUDA)' : 'CPU Processing Mode');
  const isWhisperCached = Boolean(hardwareInfo?.model_cached ?? true);

  const steps = [
    {
      title: 'Welcome to Aurora Glass',
      subtitle: 'The cinematic, depth-driven desktop studio for turning long videos into viral clips.',
      illustration: (
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '16px', margin: '20px 0' }}>
          <FilmReelCrystal size={140} />
          <div
            style={{
              fontFamily: "'Sora', sans-serif",
              fontSize: '20px',
              fontWeight: 700,
              background: 'linear-gradient(135deg, #8B7CFF 0%, #3DE0FF 50%, #FF5CC8 100%)',
              WebkitBackgroundClip: 'text',
              WebkitTextFillColor: 'transparent',
              letterSpacing: '-0.02em',
            }}
          >
            Ezy-Clipper Studio
          </div>
        </div>
      ),
    },
    {
      title: '1. Drop a Video',
      subtitle: 'Drag and drop any local MP4, MOV, MKV, or paste a public link with instant container validation.',
      illustration: (
        <div
          style={{
            width: '100%',
            height: '140px',
            borderRadius: '16px',
            background: 'rgba(22, 25, 35, 0.7)',
            border: '2px dashed rgba(139, 124, 255, 0.4)',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '8px',
            margin: '20px 0',
          }}
        >
          <span className="material-symbols-outlined" style={{ fontSize: '36px', color: '#8B7CFF' }}>
            upload_file
          </span>
          <span style={{ fontSize: '13px', color: '#9AA0B4' }}>
            Up to 1000 MB local media supported
          </span>
        </div>
      ),
    },
    {
      title: '2. AI Finds the Moments',
      subtitle: 'Local faster-whisper transcribes speech offline, while heuristic scoring spots viral hooks, cadence, and topics.',
      illustration: (
        <div
          style={{
            width: '100%',
            height: '140px',
            borderRadius: '16px',
            background: 'rgba(22, 25, 35, 0.7)',
            border: '1px solid rgba(61, 224, 255, 0.3)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-around',
            padding: '0 20px',
            margin: '20px 0',
          }}
        >
          <div style={{ textAlign: 'center' }}>
            <span className="material-symbols-outlined" style={{ fontSize: '28px', color: '#3DE0FF' }}>mic</span>
            <div style={{ fontSize: '11px', color: '#9AA0B4', marginTop: '4px' }}>Whisper</div>
          </div>
          <span style={{ color: 'rgba(255,255,255,0.2)' }}>→</span>
          <div style={{ textAlign: 'center' }}>
            <span className="material-symbols-outlined" style={{ fontSize: '28px', color: '#FFC86B' }}>insights</span>
            <div style={{ fontSize: '11px', color: '#9AA0B4', marginTop: '4px' }}>Scoring</div>
          </div>
          <span style={{ color: 'rgba(255,255,255,0.2)' }}>→</span>
          <div style={{ textAlign: 'center' }}>
            <span className="material-symbols-outlined" style={{ fontSize: '28px', color: '#4DF0B0' }}>smart_display</span>
            <div style={{ fontSize: '11px', color: '#9AA0B4', marginTop: '4px' }}>Ranked Clips</div>
          </div>
        </div>
      ),
    },
    {
      title: '3. Polish and Export',
      subtitle: 'Refine in the professional timeline, customize animated captions, and export at hardware-accelerated speeds.',
      illustration: (
        <div
          style={{
            width: '100%',
            height: '140px',
            borderRadius: '16px',
            background: 'rgba(22, 25, 35, 0.7)',
            border: '1px solid rgba(255, 92, 200, 0.3)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            flexDirection: 'column',
            gap: '10px',
            margin: '20px 0',
          }}
        >
          <div style={{ display: 'flex', gap: '8px' }}>
            <span style={{ padding: '4px 10px', borderRadius: '6px', background: 'rgba(139,124,255,0.2)', color: '#8B7CFF', fontSize: '12px' }}>9:16 Shorts</span>
            <span style={{ padding: '4px 10px', borderRadius: '6px', background: 'rgba(61,224,255,0.2)', color: '#3DE0FF', fontSize: '12px' }}>Word Pop</span>
            <span style={{ padding: '4px 10px', borderRadius: '6px', background: 'rgba(77,240,176,0.2)', color: '#4DF0B0', fontSize: '12px' }}>60 FPS</span>
          </div>
          <span style={{ fontSize: '12px', color: '#9AA0B4' }}>Zero cloud dependencies • 100% private</span>
        </div>
      ),
    },
    {
      title: 'Hardware & Model Readiness',
      subtitle: 'Verifying your local system compute configuration.',
      illustration: (
        <div
          style={{
            width: '100%',
            display: 'flex',
            flexDirection: 'column',
            gap: '10px',
            margin: '20px 0',
          }}
        >
          <div
            style={{
              padding: '12px 16px',
              borderRadius: '14px',
              background: isCuda ? 'rgba(77, 240, 176, 0.08)' : 'rgba(255, 200, 107, 0.08)',
              border: `1px solid ${isCuda ? 'rgba(77, 240, 176, 0.3)' : 'rgba(255, 200, 107, 0.3)'}`,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <span
                className="material-symbols-outlined"
                style={{ color: isCuda ? '#4DF0B0' : '#FFC86B' }}
              >
                {isCuda ? 'speed' : 'tune'}
              </span>
              <div>
                <div style={{ fontSize: '13px', fontWeight: 600, color: '#F4F5F9' }}>
                  {isCuda ? 'Fast Mode Ready' : 'Compatibility Mode'}
                </div>
                <div style={{ fontSize: '11px', color: '#9AA0B4' }}>
                  {deviceName}
                </div>
              </div>
            </div>
            <span
              style={{
                fontFamily: "'JetBrains Mono', monospace",
                fontSize: '11px',
                padding: '2px 8px',
                borderRadius: '6px',
                background: isCuda ? 'rgba(77, 240, 176, 0.15)' : 'rgba(255, 200, 107, 0.15)',
                color: isCuda ? '#4DF0B0' : '#FFC86B',
              }}
            >
              {isCuda ? 'NVENC Active' : 'CPU Safe Mode'}
            </span>
          </div>

          <div
            style={{
              padding: '12px 16px',
              borderRadius: '14px',
              background: 'rgba(22, 25, 35, 0.7)',
              border: '1px solid rgba(255, 255, 255, 0.08)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <span className="material-symbols-outlined" style={{ color: '#8B7CFF' }}>
                record_voice_over
              </span>
              <div>
                <div style={{ fontSize: '13px', fontWeight: 600, color: '#F4F5F9' }}>
                  Whisper Model Weights
                </div>
                <div style={{ fontSize: '11px', color: '#9AA0B4' }}>
                  {isWhisperCached ? 'Cached locally in data/models' : 'Ready for initial run'}
                </div>
              </div>
            </div>
            <span
              style={{
                fontFamily: "'JetBrains Mono', monospace",
                fontSize: '11px',
                color: '#4DF0B0',
              }}
            >
              ✓ Ready
            </span>
          </div>
        </div>
      ),
    },
  ];

  const currentStep = steps[step];
  const isLast = step === steps.length - 1;

  const handleFinish = () => {
    localStorage.setItem('ezy_clipper_onboarded', 'true');
    onClose();
    if (onOpenCreate) onOpenCreate();
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="First Launch Onboarding"
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 250,
        backgroundColor: 'rgba(7, 8, 12, 0.88)',
        backdropFilter: 'blur(32px)',
        WebkitBackdropFilter: 'blur(32px)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '20px',
      }}
    >
      <div
        style={{
          width: '520px',
          maxWidth: '92vw',
          backgroundColor: 'rgba(14, 16, 22, 0.95)',
          backdropFilter: 'blur(40px)',
          WebkitBackdropFilter: 'blur(40px)',
          border: '1px solid rgba(255, 255, 255, 0.12)',
          borderRadius: '28px',
          padding: '32px 36px',
          boxShadow: '0 32px 80px rgba(0, 0, 0, 0.85), 0 0 32px rgba(139, 124, 255, 0.2)',
          display: 'flex',
          flexDirection: 'column',
          position: 'relative',
        }}
      >
        {/* Step Indicator Pills */}
        <div style={{ display: 'flex', gap: '6px', justifyContent: 'center', marginBottom: '24px' }}>
          {steps.map((_, i) => (
            <div
              key={i}
              style={{
                width: i === step ? '24px' : '8px',
                height: '4px',
                borderRadius: '2px',
                backgroundColor: i === step ? '#8B7CFF' : 'rgba(255, 255, 255, 0.15)',
                transition: 'all 0.3s cubic-bezier(0.2, 0.8, 0.2, 1)',
              }}
            />
          ))}
        </div>

        {/* Content */}
        <div style={{ textAlign: 'center' }}>
          <h2
            style={{
              fontFamily: "'Sora', sans-serif",
              fontSize: '22px',
              fontWeight: 700,
              color: '#F4F5F9',
              margin: '0 0 8px 0',
              letterSpacing: '-0.02em',
            }}
          >
            {currentStep.title}
          </h2>
          <p
            style={{
              fontSize: '14px',
              color: '#9AA0B4',
              lineHeight: 1.5,
              margin: 0,
            }}
          >
            {currentStep.subtitle}
          </p>
        </div>

        {/* Dynamic Illustration */}
        {currentStep.illustration}

        {/* Buttons Row */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginTop: '12px' }}>
          <button
            type="button"
            className="aurora-btn-ghost"
            onClick={onClose}
            style={{ padding: '8px 16px', fontSize: '13px' }}
          >
            Skip Tour
          </button>

          <div style={{ display: 'flex', gap: '10px' }}>
            {step > 0 && (
              <button
                type="button"
                className="aurora-btn-ghost"
                onClick={() => setStep((s) => s - 1)}
                style={{ padding: '8px 16px', fontSize: '13px' }}
              >
                Back
              </button>
            )}

            {isLast ? (
              <button
                type="button"
                className="aurora-btn-primary"
                onClick={handleFinish}
              >
                <span>Get Started</span>
                <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>arrow_forward</span>
              </button>
            ) : (
              <button
                type="button"
                className="aurora-btn-primary"
                onClick={() => setStep((s) => s + 1)}
              >
                <span>Next</span>
                <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>arrow_forward</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
