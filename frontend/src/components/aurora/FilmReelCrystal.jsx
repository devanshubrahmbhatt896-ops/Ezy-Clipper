import React, { useState, useRef, useEffect } from 'react';

/**
 * FilmReelCrystal
 * Translucent glass-and-chrome faceted 3D crystal element that slowly rotates
 * and reacts to cursor coordinates with gentle perspective tilt.
 * Includes static fallback for reduced-motion and 3D Off mode.
 */
export default function FilmReelCrystal({ size = 160, className = '' }) {
  const [tilt, setTilt] = useState({ x: 0, y: 0 });
  const containerRef = useRef(null);

  useEffect(() => {
    const handleMouseMove = (e) => {
      if (!containerRef.current) return;
      const rect = containerRef.current.getBoundingClientRect();
      const centerX = rect.left + rect.width / 2;
      const centerY = rect.top + rect.height / 2;
      const dx = (e.clientX - centerX) / (window.innerWidth / 2);
      const dy = (e.clientY - centerY) / (window.innerHeight / 2);
      setTilt({
        x: Math.max(-14, Math.min(14, dy * -14)),
        y: Math.max(-14, Math.min(14, dx * 14)),
      });
    };

    window.addEventListener('mousemove', handleMouseMove, { passive: true });
    return () => window.removeEventListener('mousemove', handleMouseMove);
  }, []);

  return (
    <div
      ref={containerRef}
      className={`aurora-crystal-wrapper ${className}`}
      style={{
        width: `${size}px`,
        height: `${size}px`,
        perspective: '800px',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        position: 'relative',
        userSelect: 'none',
      }}
    >
      <div
        className="aurora-crystal-body"
        style={{
          width: `${size * 0.85}px`,
          height: `${size * 0.85}px`,
          transform: `rotateX(${tilt.x}deg) rotateY(${tilt.y}deg)`,
          transition: 'transform 0.15s cubic-bezier(0.2, 0.8, 0.2, 1)',
          position: 'relative',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        {/* Soft under-glow */}
        <div
          style={{
            position: 'absolute',
            inset: '-10px',
            background: 'radial-gradient(circle, rgba(139, 124, 255, 0.35) 0%, rgba(61, 224, 255, 0.2) 40%, transparent 70%)',
            filter: 'blur(20px)',
            borderRadius: '50%',
            pointerEvents: 'none',
          }}
        />

        {/* Faceted Crystal SVG */}
        <svg
          width={size * 0.85}
          height={size * 0.85}
          viewBox="0 0 120 120"
          fill="none"
          xmlns="http://www.w3.org/2000/svg"
          style={{
            filter: 'drop-shadow(0 8px 24px rgba(139, 124, 255, 0.45))',
            animation: 'crystalSpin 24s linear infinite',
            willChange: 'transform',
          }}
        >
          {/* Facets */}
          <polygon
            points="60,8 106,36 106,84 60,112 14,84 14,36"
            stroke="url(#crystalBorder)"
            strokeWidth="1.5"
            fill="url(#crystalFill)"
          />
          <polygon
            points="60,8 60,60 106,36"
            fill="rgba(255, 255, 255, 0.14)"
            stroke="rgba(255, 255, 255, 0.15)"
            strokeWidth="0.75"
          />
          <polygon
            points="106,36 60,60 106,84"
            fill="rgba(61, 224, 255, 0.18)"
            stroke="rgba(61, 224, 255, 0.3)"
            strokeWidth="0.75"
          />
          <polygon
            points="106,84 60,60 60,112"
            fill="rgba(139, 124, 255, 0.22)"
            stroke="rgba(139, 124, 255, 0.3)"
            strokeWidth="0.75"
          />
          <polygon
            points="60,112 60,60 14,84"
            fill="rgba(255, 92, 200, 0.18)"
            stroke="rgba(255, 92, 200, 0.25)"
            strokeWidth="0.75"
          />
          <polygon
            points="14,84 60,60 14,36"
            fill="rgba(61, 224, 255, 0.14)"
            stroke="rgba(61, 224, 255, 0.2)"
            strokeWidth="0.75"
          />
          <polygon
            points="14,36 60,60 60,8"
            fill="rgba(255, 255, 255, 0.2)"
            stroke="rgba(255, 255, 255, 0.25)"
            strokeWidth="0.75"
          />

          {/* Film-reel inner ring aperture */}
          <circle
            cx="60"
            cy="60"
            r="16"
            stroke="url(#auroraCore)"
            strokeWidth="2"
            fill="rgba(7, 8, 12, 0.7)"
          />
          <circle cx="60" cy="48" r="3" fill="#8B7CFF" />
          <circle cx="70" cy="55" r="3" fill="#3DE0FF" />
          <circle cx="70" cy="65" r="3" fill="#FF5CC8" />
          <circle cx="60" cy="72" r="3" fill="#8B7CFF" />
          <circle cx="50" cy="65" r="3" fill="#3DE0FF" />
          <circle cx="50" cy="55" r="3" fill="#FF5CC8" />

          {/* Shimmer / Specular Highlight */}
          <line
            x1="30"
            y1="24"
            x2="90"
            y2="34"
            stroke="rgba(255, 255, 255, 0.6)"
            strokeWidth="1.5"
            strokeLinecap="round"
          />

          {/* Gradients */}
          <defs>
            <linearGradient id="crystalBorder" x1="14" y1="8" x2="106" y2="112" gradientUnits="userSpaceOnUse">
              <stop stopColor="#8B7CFF" />
              <stop offset="0.5" stopColor="#3DE0FF" />
              <stop offset="1" stopColor="#FF5CC8" />
            </linearGradient>
            <linearGradient id="crystalFill" x1="14" y1="8" x2="106" y2="112" gradientUnits="userSpaceOnUse">
              <stop stopColor="rgba(14, 16, 22, 0.7)" />
              <stop offset="1" stopColor="rgba(22, 25, 35, 0.55)" />
            </linearGradient>
            <linearGradient id="auroraCore" x1="44" y1="44" x2="76" y2="76" gradientUnits="userSpaceOnUse">
              <stop stopColor="#8B7CFF" />
              <stop offset="0.5" stopColor="#3DE0FF" />
              <stop offset="1" stopColor="#FF5CC8" />
            </linearGradient>
          </defs>
        </svg>
      </div>

      <style>{`
        @keyframes crystalSpin {
          0% { transform: rotate(0deg); }
          100% { transform: rotate(360deg); }
        }
        [data-3d="off"] .aurora-crystal-body svg,
        [data-motion="reduced"] .aurora-crystal-body svg {
          animation: none !important;
        }
      `}</style>
    </div>
  );
}
