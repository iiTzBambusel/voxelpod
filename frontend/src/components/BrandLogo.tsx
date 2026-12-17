import { useId } from "react";

interface BrandContainerIconProps {
  className?: string;
}

export function BrandContainerIcon({ className = "h-9 w-11" }: BrandContainerIconProps) {
  const uid = useId().replace(/:/g, "");
  const glowId = `vp-glow-${uid}`;
  const roofId = `vp-roof-${uid}`;
  const wallId = `vp-wall-${uid}`;
  const insideId = `vp-inside-${uid}`;

  return (
    <svg
      viewBox="0 0 112 88"
      fill="none"
      aria-hidden="true"
      className={`shrink-0 ${className}`}
    >
      <defs>
        <radialGradient id={glowId} cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#D8B4FE" stopOpacity="0.95" />
          <stop offset="45%" stopColor="#A855F7" stopOpacity="0.55" />
          <stop offset="100%" stopColor="#4C1D95" stopOpacity="0" />
        </radialGradient>
        <linearGradient id={roofId} x1="16" y1="8" x2="84" y2="34" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#C4B5FD" />
          <stop offset="100%" stopColor="#8B5CF6" />
        </linearGradient>
        <linearGradient id={wallId} x1="12" y1="22" x2="48" y2="74" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#8B5CF6" />
          <stop offset="100%" stopColor="#5B21B6" />
        </linearGradient>
        <linearGradient id={insideId} x1="48" y1="24" x2="86" y2="72" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#1E1042" />
          <stop offset="100%" stopColor="#2E1065" />
        </linearGradient>
      </defs>

      {/* Container roof */}
      <polygon
        points="14,22 50,8 88,20 52,35"
        fill={`url(#${roofId})`}
        stroke="#4C1D95"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      {/* Roof ribs */}
      <g stroke="#6D28D9" strokeWidth="1.4" strokeOpacity="0.65">
        <line x1="23" y1="18.5" x2="61" y2="30.5" />
        <line x1="31" y1="15.3" x2="69" y2="27.3" />
        <line x1="39" y1="12.2" x2="77" y2="24.2" />
      </g>

      {/* Left outer corrugated wall */}
      <polygon
        points="14,22 52,35 52,75 14,61"
        fill={`url(#${wallId})`}
        stroke="#4C1D95"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      {/* Side wall ribs */}
      <g stroke="#4C1D95" strokeWidth="1.8" strokeOpacity="0.6">
        <line x1="21" y1="26" x2="21" y2="62" />
        <line x1="28" y1="28.5" x2="28" y2="64.5" />
        <line x1="35" y1="31" x2="35" y2="67" />
        <line x1="42" y1="33.5" x2="42" y2="69.5" />
      </g>

      {/* Dark container interior */}
      <polygon
        points="52,35 88,20 88,60 52,75"
        fill={`url(#${insideId})`}
        stroke="#4C1D95"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />

      {/* Ambient glow inside container */}
      <circle cx="70" cy="48" r="18" fill={`url(#${glowId})`} />

      {/* Left open door (swung forward-left) */}
      <polygon
        points="52,35 37,43 37,81 52,75"
        fill="#7C3AED"
        stroke="#4C1D95"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <polygon
        points="49,39 40,44 40,76 49,72"
        fill="#8B5CF6"
        stroke="#5B21B6"
        strokeWidth="1"
      />

      {/* Right open door (swung out-right) */}
      <polygon
        points="88,20 104,26 104,64 88,60"
        fill="#7C3AED"
        stroke="#4C1D95"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <polygon
        points="91,24 101,28 101,59 91,56"
        fill="#8B5CF6"
        stroke="#5B21B6"
        strokeWidth="1"
      />

      {/* Glowing 3D segmented voxel cube core */}
      <g transform="translate(70 48)">
        <polygon points="0,-14 6.5,-10.2 0,-6.4 -6.5,-10.2" fill="#F5F3FF" />
        <polygon points="-7.6,-9.5 -1.1,-5.7 -7.6,-1.9 -14.1,-5.7" fill="#E9D5FF" />
        <polygon points="7.6,-9.5 14.1,-5.7 7.6,-1.9 1.1,-5.7" fill="#E9D5FF" />
        <polygon points="0,-5 6.5,-1.2 0,2.6 -6.5,-1.2" fill="#FFFFFF" />

        <polygon points="-14.1,-4.2 -7.6,-0.4 -7.6,6.8 -14.1,3" fill="#A855F7" />
        <polygon points="-6.5,0.2 -0.7,3.5 -0.7,10.7 -6.5,7.4" fill="#9333EA" />
        <polygon points="-14.1,4.5 -7.6,8.3 -7.6,15.1 -14.1,11.3" fill="#6D28D9" />
        <polygon points="-6.5,8.9 -0.7,12.2 -0.7,18.6 -6.5,15.3" fill="#7C3AED" />

        <polygon points="14.1,-4.2 7.6,-0.4 7.6,6.8 14.1,3" fill="#C084FC" />
        <polygon points="6.5,0.2 0.7,3.5 0.7,10.7 6.5,7.4" fill="#A855F7" />
        <polygon points="14.1,4.5 7.6,8.3 7.6,15.1 14.1,11.3" fill="#7C3AED" />
        <polygon points="6.5,8.9 0.7,12.2 0.7,18.6 6.5,15.3" fill="#8B5CF6" />
      </g>
    </svg>
  );
}

interface BrandLogoProps {
  size?: "sm" | "md" | "lg";
  showWordmark?: boolean;
  className?: string;
}

const SIZE_MAP = {
  sm: { icon: "h-8 w-10", text: "text-lg" },
  md: { icon: "h-10 w-12", text: "text-2xl" },
  lg: { icon: "h-12 w-15", text: "text-3xl" },
};

export function BrandLogo({
  size = "sm",
  showWordmark = true,
  className = "",
}: BrandLogoProps) {
  const styles = SIZE_MAP[size];
  return (
    <span className={`inline-flex items-center gap-2.5 select-none ${className}`}>
      <BrandContainerIcon className={styles.icon} />
      {showWordmark && (
        <span className={`tracking-tight ${styles.text}`}>
          <span className="font-bold text-vp-text">Voxel</span>
          <span className="font-normal text-vp-accent">Pod</span>
        </span>
      )}
    </span>
  );
}
