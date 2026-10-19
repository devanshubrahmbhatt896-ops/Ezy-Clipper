import React, { useEffect, useRef, useState } from 'react';

// Global cache for decoded audio peaks: sourceUrl -> Float32Array of normalized peaks (0.0 to 1.0)
const PEAKS_CACHE = new Map();
const PENDING_DECODES = new Map();

let sharedAudioContext = null;

function getAudioContext() {
  if (!sharedAudioContext && typeof window !== 'undefined') {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (AudioCtx) {
      sharedAudioContext = new AudioCtx();
    }
  }
  return sharedAudioContext;
}

/**
 * Extracts normalized peak data from an audio buffer.
 * Downsamples to ~500 peaks total to keep memory footprint minimal (< 2KB per asset).
 */
function extractPeaks(audioBuffer, numPeaks = 500) {
  const channelData = audioBuffer.getChannelData(0);
  const totalSamples = channelData.length;
  const blockSize = Math.max(1, Math.floor(totalSamples / numPeaks));
  const peaks = new Float32Array(numPeaks);

  for (let i = 0; i < numPeaks; i++) {
    const start = i * blockSize;
    const end = Math.min(start + blockSize, totalSamples);
    let max = 0;
    for (let j = start; j < end; j++) {
      const val = Math.abs(channelData[j]);
      if (val > max) max = val;
    }
    peaks[i] = Math.min(1.0, max * 1.2); // slight boost for visual clarity
  }
  return peaks;
}

/**
 * Asynchronously loads and decodes audio peaks for a given media stream URL.
 * Uses HTTP range request to fetch only audio header / initial megabytes if needed,
 * or full audio track for accurate whole-file peaks.
 */
export async function getMediaPeaks(streamUrl, totalDuration = 30) {
  if (!streamUrl) return null;
  if (PEAKS_CACHE.has(streamUrl)) {
    return PEAKS_CACHE.get(streamUrl);
  }
  if (PENDING_DECODES.has(streamUrl)) {
    return PENDING_DECODES.get(streamUrl);
  }

  const decodePromise = (async () => {
    try {
      const ctx = getAudioContext();
      if (!ctx) return null;

      // Fetch the audio bytes. For local-first Clipper AI, backend streams via HTTP 206
      const response = await fetch(streamUrl);
      if (!response.ok) return null;

      const arrayBuffer = await response.arrayBuffer();
      const audioBuffer = await ctx.decodeAudioData(arrayBuffer);
      const peaks = extractPeaks(audioBuffer, 500);
      PEAKS_CACHE.set(streamUrl, peaks);
      return peaks;
    } catch {
      // In silent videos, unsupported codecs, or decoding failures, generate a quiet fallback
      const fallback = new Float32Array(100).fill(0.05);
      PEAKS_CACHE.set(streamUrl, fallback);
      return fallback;
    } finally {
      PENDING_DECODES.delete(streamUrl);
    }
  })();

  PENDING_DECODES.set(streamUrl, decodePromise);
  return decodePromise;
}

export default function WaveformRenderer({
  streamUrl,
  sourceDuration = 30,
  sourceIn = 0,
  sourceOut = 30,
  width = 200,
  height = 40,
  color = '#8b5cf6',
  backgroundColor = 'transparent',
}) {
  const canvasRef = useRef(null);
  const [peaks, setPeaks] = useState(() => PEAKS_CACHE.get(streamUrl) || null);

  useEffect(() => {
    let isMounted = true;
    if (!streamUrl) return;

    if (PEAKS_CACHE.has(streamUrl)) {
      setPeaks(PEAKS_CACHE.get(streamUrl));
      return;
    }

    getMediaPeaks(streamUrl, sourceDuration).then((p) => {
      if (isMounted && p) setPeaks(p);
    });

    return () => {
      isMounted = false;
    };
  }, [streamUrl, sourceDuration]);

  // Draw waveform bars onto canvas whenever peaks, dimensions, or trim points change
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const w = Math.max(10, Math.floor(width));
    const h = Math.max(10, Math.floor(height));

    canvas.width = w;
    canvas.height = h;

    ctx.clearRect(0, 0, w, h);
    if (backgroundColor && backgroundColor !== 'transparent') {
      ctx.fillStyle = backgroundColor;
      ctx.fillRect(0, 0, w, h);
    }

    if (!peaks || peaks.length === 0) {
      // Draw subtle centerline when loading or no audio
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.15)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, h / 2);
      ctx.lineTo(w, h / 2);
      ctx.stroke();
      return;
    }

    const totalLen = peaks.length;
    const dur = Math.max(0.1, Number(sourceDuration) || 1);
    const startFrac = Math.max(0, Math.min(1, (Number(sourceIn) || 0) / dur));
    const endFrac = Math.max(startFrac + 0.01, Math.min(1, (Number(sourceOut) || dur) / dur));

    const startIndex = Math.floor(startFrac * totalLen);
    const endIndex = Math.min(totalLen, Math.ceil(endFrac * totalLen));
    const sliceLen = Math.max(1, endIndex - startIndex);

    const barWidth = 2;
    const gap = 1;
    const step = barWidth + gap;
    const numBars = Math.floor(w / step);

    ctx.fillStyle = color;

    for (let i = 0; i < numBars; i++) {
      const sampleFrac = i / numBars;
      const peakIdx = Math.min(totalLen - 1, startIndex + Math.floor(sampleFrac * sliceLen));
      const val = peaks[peakIdx] || 0.05;

      const barHeight = Math.max(2, Math.floor(val * (h - 4)));
      const x = i * step;
      const y = Math.floor((h - barHeight) / 2);

      ctx.fillRect(x, y, barWidth, barHeight);
    }
  }, [peaks, sourceIn, sourceOut, sourceDuration, width, height, color, backgroundColor]);

  return (
    <canvas
      ref={canvasRef}
      style={{
        display: 'block',
        width: `${width}px`,
        height: `${height}px`,
        pointerEvents: 'none',
      }}
    />
  );
}
