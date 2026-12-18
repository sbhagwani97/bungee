import React, { useEffect, useRef } from 'react';

interface WaveformCanvasProps {
  levels: number[];
  active: boolean;
  width?: number;
  height?: number;
}

export const WaveformCanvas: React.FC<WaveformCanvasProps> = ({
  levels,
  active,
  width = 148,
  height = 24,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const targetRef = useRef<number[]>(levels);
  const smoothRef = useRef<number[]>(new Array(16).fill(0.12));

  useEffect(() => {
    targetRef.current = levels;
  }, [levels]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    ctx.scale(dpr, dpr);

    let rafId = 0;
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    const draw = (time: number) => {
      ctx.clearRect(0, 0, width, height);
      const count = 16;
      const barWidth = 3;
      const gap = (width - count * barWidth) / (count - 1);
      const accent = getComputedStyle(canvas).color || '#38BDF8';

      const targets = targetRef.current;
      const smoothed = smoothRef.current;
      const mid = (count - 1) / 2;

      for (let i = 0; i < count; i++) {
        // Taper outer bars slightly like an audio capsule
        const envelope = 1 - Math.pow((i - mid) / (mid + 1.2), 2) * 0.48;
        const idleRipple = reducedMotion
          ? 0.16
          : 0.12 + 0.08 * Math.sin(time * 0.006 + i * 0.55);
        const raw = active ? Math.max(targets[i] ?? 0.08, idleRipple) : 0.12;
        const desired = Math.min(1, raw * envelope);

        // Fast attack, smooth organic release
        const rate = desired > smoothed[i] ? 0.36 : 0.16;
        smoothed[i] = smoothed[i] + (desired - smoothed[i]) * rate;

        const barH = Math.max(3, smoothed[i] * (height - 2));
        const x = i * (barWidth + gap);
        const y = (height - barH) / 2;

        ctx.fillStyle = accent;
        ctx.globalAlpha = 0.52 + smoothed[i] * 0.48;
        ctx.beginPath();
        ctx.roundRect(x, y, barWidth, barH, 999);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      rafId = requestAnimationFrame(draw);
    };

    rafId = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(rafId);
  }, [active, width, height]);

  return (
    <canvas
      ref={canvasRef}
      style={{ width, height, display: 'block', flexShrink: 0, color: 'var(--accent)' }}
      aria-hidden="true"
    />
  );
};
