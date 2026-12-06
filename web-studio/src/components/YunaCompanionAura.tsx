import { useEffect, useState } from 'react';
import type { AffectState } from '../types/yuna';

interface YunaCompanionAuraProps {
  affect: AffectState;
  mood: string;
  killActive: boolean;
  inFocusMode: boolean;
  inVoiceCall: boolean;
}

function clamp(v: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, v));
}

export function YunaCompanionAura({
  affect,
  mood,
  killActive,
  inFocusMode,
  inVoiceCall,
}: YunaCompanionAuraProps) {
  const [blink, setBlink] = useState(false);
  const [phase, setPhase] = useState(0);

  useEffect(() => {
    let blinkTimeout: number | undefined;
    const blinkInterval = window.setInterval(() => {
      setBlink(true);
      blinkTimeout = window.setTimeout(() => setBlink(false), 140);
    }, 4400);

    const animInterval = window.setInterval(() => {
      setPhase((p) => (p + 0.08) % (Math.PI * 2));
    }, 60);

    return () => {
      window.clearInterval(blinkInterval);
      window.clearInterval(animInterval);
      if (blinkTimeout !== undefined) window.clearTimeout(blinkTimeout);
    };
  }, []);

  const pleasure = clamp(affect.pad.pleasure, -1, 1);
  const arousal = clamp(affect.pad.arousal, -1, 1);
  const dominance = clamp(affect.pad.dominance, -1, 1);

  const breatheY = Math.sin(phase) * (killActive ? 0.5 : 1.9 + Math.max(0, arousal) * 1.3);
  const auraRadius = 88 + Math.sin(phase * 0.9) * (3 + Math.max(0, arousal) * 5) + dominance * 6;

  const primaryAura = killActive
    ? '#EC6F88'
    : mood === 'curious'
      ? '#8AB3DA'
      : mood === 'teasing' || mood === 'happy'
        ? '#D99BBE'
        : '#B79EEB';

  const secondaryAura = killActive ? '#8C3548' : mood === 'focused' ? '#7AD0A7' : '#8AB3DA';

  const smileOffset = killActive ? -1.8 : 1.2 + pleasure * 3.8;
  const mouthD = `M 143 132.5 Q 150 ${132.5 + smileOffset} 157 132.5`;
  const browLift = mood === 'curious' ? -2.0 : mood === 'sleepy' ? 1.4 : -pleasure * 1.1;
  const eyesClosed = blink || mood === 'sleepy' || killActive;

  return (
    <div style={{ position: 'relative', width: '100%', maxWidth: 340, margin: '0 auto' }}>
      <svg
        viewBox="36 30 228 210"
        width="100%"
        height="234"
        role="img"
        aria-label={`Yuna companion aura in ${mood} mood`}
      >
        <defs>
          <radialGradient id="yunaAuraGlow" cx="50%" cy="48%" r="50%">
            <stop offset="0%" stopColor={primaryAura} stopOpacity="0.34" />
            <stop offset="56%" stopColor={secondaryAura} stopOpacity="0.14" />
            <stop offset="100%" stopColor="#1E1B29" stopOpacity="0" />
          </radialGradient>
          <linearGradient id="hairGrad" x1="100" y1="45" x2="195" y2="215" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#E6DDF8" />
            <stop offset="42%" stopColor="#B8A3E8" />
            <stop offset="100%" stopColor="#6D5C9B" />
          </linearGradient>
          <linearGradient id="hairShadow" x1="115" y1="55" x2="190" y2="210" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#7C68AE" />
            <stop offset="100%" stopColor="#433768" />
          </linearGradient>
          <linearGradient id="coatGrad" x1="110" y1="160" x2="190" y2="240" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#352F4B" />
            <stop offset="100%" stopColor="#211C2E" />
          </linearGradient>
          <linearGradient id="irisGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#382A5C" />
            <stop offset="42%" stopColor="#7A62B8" />
            <stop offset="82%" stopColor="#A990E8" />
            <stop offset="100%" stopColor="#8AB3DA" />
          </linearGradient>
        </defs>

        {/* Reactive Aurora Field */}
        <circle cx="150" cy="120" r={auraRadius} fill="url(#yunaAuraGlow)" />

        {/* Orbital telemetry rings */}
        <ellipse
          cx="150"
          cy="126"
          rx="102"
          ry="36"
          transform={`rotate(${-11 + Math.sin(phase * 0.4) * 1.4} 150 126)`}
          stroke={primaryAura}
          strokeWidth="0.9"
          strokeOpacity="0.34"
          strokeDasharray="4 6"
          fill="none"
        />
        <ellipse
          cx="150"
          cy="126"
          rx="92"
          ry="30"
          transform={`rotate(${13 - Math.cos(phase * 0.4) * 1.4} 150 126)`}
          stroke={secondaryAura}
          strokeWidth="0.8"
          strokeOpacity="0.28"
          fill="none"
        />

        {/* Floating crystal motes */}
        <circle
          cx={66 + Math.sin(phase * 0.8) * 4}
          cy={86 + Math.cos(phase * 0.9) * 5}
          r="2.2"
          fill="#D99BBE"
          opacity="0.78"
        />
        <circle
          cx={234 + Math.cos(phase * 0.7) * 4}
          cy={80 + Math.sin(phase * 0.85) * 5}
          r="2.3"
          fill="#8AB3DA"
          opacity="0.78"
        />
        <path
          d="M236 138 L238.4 142.8 L243.2 145.2 L238.4 147.6 L236 152.4 L233.6 147.6 L228.8 145.2 L233.6 142.8 Z"
          fill="#B79EEB"
          opacity={0.48 + Math.sin(phase) * 0.25}
        />

        {/* Character Group (refined Japanese anime bust, youthful 19-22yo) */}
        <g transform={`translate(0 ${breatheY.toFixed(2)})`}>
          {/* Back Hair Flow */}
          <path
            d="M 103 92 C 92 124, 90 168, 99 206 C 114 214, 186 214, 201 206 C 210 168, 208 124, 197 92 C 188 60, 170 48, 150 48 C 130 48, 112 60, 103 92 Z"
            fill="url(#hairShadow)"
            stroke="#362C4E"
            strokeWidth="1.1"
          />

          {/* Shoulders & Modern Collar Jacket */}
          <path
            d="M 96 238 C 99 201, 116 177, 136 170 L 164 170 C 184 177, 201 201, 204 238 Z"
            fill="url(#coatGrad)"
            stroke="#594D77"
            strokeWidth="1.15"
          />
          <path
            d="M 136 170 L 150 198 L 164 170 L 158 167 L 150 183 L 142 167 Z"
            fill="#EDE7F7"
            stroke="#7A6B9D"
            strokeWidth="0.95"
          />
          <path
            d="M 143 185 L 150 190 L 157 185 L 154 195 L 150 191 L 146 195 Z"
            fill="#D99BBE"
            stroke="#946280"
            strokeWidth="0.85"
          />

          {/* Slender Neck & Delicate Chin Shadow */}
          <path
            d="M 142 144 L 142 171 Q 150 176 158 171 L 158 144 Z"
            fill="#FCEEE8"
            stroke="#92757C"
            strokeWidth="0.95"
          />
          <path d="M 142 146 Q 150 155 158 146 L 158 153 Q 150 160 142 153 Z" fill="#ECC9C2" opacity="0.7" />

          {/* Youthful Oval-Heart Face Contour */}
          <path
            d="M 118 96 C 117 119, 123 135, 136 145 C 142 150, 146 152, 150 152 C 154 152, 158 150, 164 145 C 177 135, 183 119, 182 96 C 181 74, 167 63, 150 63 C 133 63, 119 74, 118 96 Z"
            fill="#FFF2EC"
            stroke="#8B6E75"
            strokeWidth="1.1"
          />

          {/* Subtle Blush */}
          <ellipse cx="129.5" cy="123" rx="6.8" ry="2.6" fill="#E89CB6" opacity={0.28 + Math.max(0, pleasure) * 0.22} />
          <ellipse cx="170.5" cy="123" rx="6.8" ry="2.6" fill="#E89CB6" opacity={0.28 + Math.max(0, pleasure) * 0.22} />

          {/* Expressive Anime Eyes */}
          {eyesClosed ? (
            <g stroke="#4E3F63" strokeWidth="1.5" strokeLinecap="round" fill="none">
              <path d="M 124 112 Q 132 115.5 139.5 112" />
              <path d="M 160.5 112 Q 168 115.5 176 112" />
            </g>
          ) : (
            <g>
              {/* Left Eye */}
              <path d="M 124 111 Q 132 103.5 139.5 110.5 Q 139 117.5 132 117.5 Q 125 117.5 124 111 Z" fill="#FFFFFF" />
              <ellipse cx="132.4" cy="111.5" rx="4.5" ry="5.6" fill="url(#irisGrad)" />
              <ellipse cx="132.4" cy="112.2" rx="2.1" ry="2.6" fill="#221936" />
              <circle cx="130.5" cy="108.8" r="1.55" fill="#FFFFFF" />
              <circle cx="134.2" cy="114.4" r="0.85" fill="#F2EEF9" opacity="0.9" />
              <path
                d="M 122.8 110.5 Q 131.5 102.6 140.2 109.6"
                stroke="#35284A"
                strokeWidth="1.85"
                strokeLinecap="round"
                fill="none"
              />
              <path
                d="M 127 117.4 Q 132 118.2 137 117.4"
                stroke="#8F7796"
                strokeWidth="0.75"
                strokeLinecap="round"
                fill="none"
              />

              {/* Right Eye */}
              <path d="M 160.5 110.5 Q 168 103.5 176 111 Q 175 117.5 168 117.5 Q 161 117.5 160.5 110.5 Z" fill="#FFFFFF" />
              <ellipse cx="167.6" cy="111.5" rx="4.5" ry="5.6" fill="url(#irisGrad)" />
              <ellipse cx="167.6" cy="112.2" rx="2.1" ry="2.6" fill="#221936" />
              <circle cx="165.7" cy="108.8" r="1.55" fill="#FFFFFF" />
              <circle cx="169.4" cy="114.4" r="0.85" fill="#F2EEF9" opacity="0.9" />
              <path
                d="M 159.8 109.6 Q 168.5 102.6 177.2 110.5"
                stroke="#35284A"
                strokeWidth="1.85"
                strokeLinecap="round"
                fill="none"
              />
              <path
                d="M 163 117.4 Q 168 118.2 173 117.4"
                stroke="#8F7796"
                strokeWidth="0.75"
                strokeLinecap="round"
                fill="none"
              />
            </g>
          )}

          {/* Delicate Eyebrows */}
          <path
            d={`M 124.5 ${99.5 + browLift} Q 132 ${97 + browLift} 139 ${99.5 + browLift}`}
            stroke="#655387"
            strokeWidth="1.15"
            strokeLinecap="round"
            fill="none"
          />
          <path
            d={`M 161 ${99.5 + browLift} Q 168 ${97 + browLift} 175.5 ${99.5 + browLift}`}
            stroke="#655387"
            strokeWidth="1.15"
            strokeLinecap="round"
            fill="none"
          />

          {/* Subtle Nose & Mouth */}
          <path d="M 149.6 121.5 L 150.2 123.3" stroke="#B68B88" strokeWidth="0.95" strokeLinecap="round" />
          <path d={mouthD} stroke="#A86D74" strokeWidth="1.3" strokeLinecap="round" fill="none" />

          {/* Swept Layered Anime Bangs & Side Locks */}
          <path
            d="M 108 98 C 107 64, 127 47, 150 47 C 173 47, 193 64, 192 98 C 196 130, 197 166, 189 194 C 181 176, 181 144, 180 112 C 177 101, 173 95, 169 107 C 166 92, 160 88, 154 108 C 150 93, 145 92, 141 109 C 136 93, 131 94, 127 107 C 124 96, 121 102, 120 113 C 119 144, 119 176, 111 194 C 103 166, 104 130, 108 98 Z"
            fill="url(#hairGrad)"
            stroke="#463765"
            strokeWidth="1.1"
            strokeLinejoin="round"
          />

          {/* Soft Strand Lines & Specular Hair Highlight */}
          <path
            d="M 127 74 Q 150 66 173 74"
            stroke="#F2EEF9"
            strokeWidth="1.5"
            strokeOpacity="0.48"
            strokeLinecap="round"
            fill="none"
          />
          <path d="M 141 72 Q 139 90 141 106" stroke="#8570B8" strokeWidth="0.8" strokeOpacity="0.55" fill="none" />
          <path d="M 159 72 Q 161 90 157 105" stroke="#8570B8" strokeWidth="0.8" strokeOpacity="0.55" fill="none" />

          {/* PRISMA Crystal Hairpin */}
          <g transform="translate(177 88) rotate(18)">
            <path
              d="M 0 -6.8 L 2.1 -2.1 L 6.8 0 L 2.1 2.1 L 0 6.8 L -2.1 2.1 L -6.8 0 L -2.1 -2.1 Z"
              fill={killActive ? '#EC6F88' : '#8AB3DA'}
              stroke="#F2EEF9"
              strokeWidth="0.8"
            />
          </g>
        </g>

        {/* Voice / Focus status pills */}
        {inVoiceCall && (
          <g transform="translate(46 210)">
            <rect width="74" height="20" rx="10" fill="rgba(122, 208, 167, 0.16)" stroke="rgba(122, 208, 167, 0.45)" />
            <text x="37" y="13.5" textAnchor="middle" fill="#7AD0A7" fontSize="9.5" fontFamily="JetBrains Mono, monospace">
              VOICE LIVE
            </text>
          </g>
        )}
        {inFocusMode && (
          <g transform="translate(180 210)">
            <rect width="74" height="20" rx="10" fill="rgba(138, 179, 218, 0.16)" stroke="rgba(138, 179, 218, 0.45)" />
            <text x="37" y="13.5" textAnchor="middle" fill="#8AB3DA" fontSize="9.5" fontFamily="JetBrains Mono, monospace">
              FOCUS ON
            </text>
          </g>
        )}
      </svg>
    </div>
  );
}
