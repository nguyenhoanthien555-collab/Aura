interface YunaCrystalCrestProps {
  size?: number;
  paused?: boolean;
}

export function YunaCrystalCrest({ size = 28, paused = false }: YunaCrystalCrestProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      aria-hidden="true"
      style={{ flexShrink: 0 }}
    >
      <defs>
        <linearGradient id="prismaRing" x1="8" y1="8" x2="56" y2="56" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#B79EEB" />
          <stop offset="52%" stopColor="#8AB3DA" />
          <stop offset="100%" stopColor="#D99BBE" />
        </linearGradient>
        <linearGradient id="prismaStar" x1="20" y1="14" x2="44" y2="50" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#F2EEF9" />
          <stop offset="55%" stopColor="#B79EEB" />
          <stop offset="100%" stopColor="#8AB3DA" />
        </linearGradient>
      </defs>

      {/* Outer open orbital ring */}
      <path
        d="M 48 16 A 22 22 0 1 0 52 38"
        stroke={paused ? '#EC6F88' : 'url(#prismaRing)'}
        strokeWidth="2.5"
        strokeLinecap="round"
        opacity="0.92"
      />
      {/* Hairline inner halo */}
      <circle
        cx="32"
        cy="32"
        r="16.5"
        stroke={paused ? '#EC6F88' : '#B79EEB'}
        strokeWidth="0.9"
        strokeDasharray="3 3.5"
        opacity="0.45"
      />
      {/* Faceted 4-point starlight prism */}
      <path
        d="M32 13 L36.6 27.4 L51 32 L36.6 36.6 L32 51 L27.4 36.6 L13 32 L27.4 27.4 Z"
        fill={paused ? 'rgba(236, 111, 136, 0.28)' : 'url(#prismaStar)'}
        fillOpacity="0.9"
        stroke={paused ? '#EC6F88' : '#F2EEF9'}
        strokeWidth="1"
        strokeLinejoin="round"
      />
      {/* Specular glint */}
      <circle cx="48.5" cy="15.5" r="2.1" fill={paused ? '#EC6F88' : '#D99BBE'} />
    </svg>
  );
}
