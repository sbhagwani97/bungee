import React from 'react';

interface BrandMarkProps {
  size?: number;
  radius?: number;
}

export const BrandMark: React.FC<BrandMarkProps> = ({ size = 24, radius = 7 }) => {
  const iconSize = Math.round(size * 0.62);
  return (
    <div
      style={{
        width: size,
        height: size,
        borderRadius: radius,
        background: 'var(--brand-bg)',
        display: 'inline-flex',
        alignItems: 'center',
        justifyContent: 'center',
        flexShrink: 0,
        boxShadow: 'inset 0 1px 0 rgba(255,255,255,0.18)',
      }}
      aria-hidden="true"
    >
      <svg width={iconSize} height={iconSize} viewBox="0 0 24 24" fill="none">
        <path
          d="M5 5.5v6a7 7 0 0 0 14 0v-6"
          stroke="var(--brand-cord)"
          strokeWidth="2.3"
          strokeLinecap="round"
        />
        <circle cx="5" cy="5.5" r="1.7" fill="var(--brand-node)" />
        <circle cx="19" cy="5.5" r="1.7" fill="var(--brand-node)" />
        <circle cx="12" cy="18.8" r="2.2" fill="var(--brand-node)" />
      </svg>
    </div>
  );
};
