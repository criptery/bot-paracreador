import React from "react";
import {
  AbsoluteFill,
  Easing,
  Img,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

type Props = {
  readonly mapPlateSrc: string;
  readonly locationLabel: string;
  readonly coordText: string;
  readonly pinXPct: number;
  readonly pinYPct: number;
  readonly isLong: boolean;
  readonly flyInStartFrame: number;
};

export const AnimatedAtlasMap: React.FC<Props> = ({
  mapPlateSrc,
  locationLabel,
  coordText,
  pinXPct,
  pinYPct,
  isLong,
  flyInStartFrame,
}) => {
  const frame = useCurrentFrame();
  const { fps, width, height, durationInFrames } = useVideoConfig();
  const localFrame = Math.max(0, frame - flyInStartFrame);

  const flyEnd = Math.max(1, Math.round(1.6 * fps));
  const pillStart = Math.max(1, Math.round(0.5 * fps));
  const pillEnd = Math.max(pillStart + 1, Math.round(1.1 * fps));

  // Smooth camera fly-in from wider regional overview onto target coordinates, then gentle living drift
  const flyZoom = interpolate(localFrame, [0, flyEnd], [1.32, 1.0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.16, 1, 0.3, 1),
  });
  const driftZoom = interpolate(frame, [0, Math.max(1, durationInFrames)], [1.0, 1.06], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const mapScale = flyZoom * driftZoom;

  const pinX = Math.round(width * pinXPct);
  const pinY = Math.round(height * pinYPct);

  // Lock-on spring for the golden beacon & coordinate pill
  const beaconPop = spring({
    fps,
    frame: Math.max(0, localFrame - Math.round(0.35 * fps)),
    config: { damping: 14, stiffness: 140, mass: 0.8 },
  });

  // Two staggered continuous radar pulse rings (100% deterministic from frame)
  const pulsePeriod = Math.max(2, Math.round(2.2 * fps));
  const p1 = (localFrame % pulsePeriod) / pulsePeriod;
  const p2 = ((localFrame + Math.floor(pulsePeriod / 2)) % pulsePeriod) / pulsePeriod;

  const pillOpacity = interpolate(localFrame, [pillStart, pillEnd], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const pillSlideY = interpolate(localFrame, [pillStart, pillEnd], [14, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.16, 1, 0.3, 1),
  });

  const pillText = `${(locationLabel || "ARCHIVO").toUpperCase().slice(0, 22)}  |  ${coordText || "ARCHIVO GEOGRÁFICO"}`;

  return (
    <AbsoluteFill style={{ backgroundColor: "#061522", overflow: "hidden" }}>
      {/* Animated 3D relief map plate pivoting cleanly around the geocoded pin */}
      <AbsoluteFill
        style={{
          transformOrigin: `${pinXPct * 100}% ${pinYPct * 100}%`,
          scale: `${mapScale}`,
        }}
      >
        {mapPlateSrc ? (
          <Img
            src={staticFile(mapPlateSrc)}
            style={{
              width: "100%",
              height: "100%",
              objectFit: "cover",
            }}
          />
        ) : null}
      </AbsoluteFill>

      {/* Subtle top & bottom documentary vignette for legibility */}
      <AbsoluteFill
        style={{
          background:
            "linear-gradient(180deg, rgba(4,10,18,0.68) 0%, rgba(4,10,18,0.06) 26%, rgba(4,10,18,0.08) 72%, rgba(4,10,18,0.74) 100%)",
        }}
      />

      {/* Crisp SVG animated radar beacon & crosshair locked onto exact coordinates */}
      <svg
        width={width}
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        style={{ position: "absolute", inset: 0, pointerEvents: "none" }}
      >
        {/* Subtle tactical coordinate crosshairs */}
        <line
          x1={pinX - 54 * beaconPop}
          y1={pinY}
          x2={pinX - 16 * beaconPop}
          y2={pinY}
          stroke="rgba(255, 212, 71, 0.72)"
          strokeWidth={2.2}
        />
        <line
          x1={pinX + 16 * beaconPop}
          y1={pinY}
          x2={pinX + 54 * beaconPop}
          y2={pinY}
          stroke="rgba(255, 212, 71, 0.72)"
          strokeWidth={2.2}
        />
        <line
          x1={pinX}
          y1={pinY - 54 * beaconPop}
          x2={pinX}
          y2={pinY - 16 * beaconPop}
          stroke="rgba(255, 212, 71, 0.72)"
          strokeWidth={2.2}
        />
        <line
          x1={pinX}
          y1={pinY + 16 * beaconPop}
          x2={pinX}
          y2={pinY + 54 * beaconPop}
          stroke="rgba(255, 212, 71, 0.72)"
          strokeWidth={2.2}
        />

        {/* Expanding radar sweep rings */}
        <circle
          cx={pinX}
          cy={pinY}
          r={(16 + p1 * 76) * beaconPop}
          fill="none"
          stroke={`rgba(255, 212, 71, ${Math.max(0, 0.65 * (1 - p1))})`}
          strokeWidth={2.5}
        />
        <circle
          cx={pinX}
          cy={pinY}
          r={(16 + p2 * 76) * beaconPop}
          fill="none"
          stroke={`rgba(255, 212, 71, ${Math.max(0, 0.55 * (1 - p2))})`}
          strokeWidth={2}
        />

        {/* Ambient amber halo + glowing pin core */}
        <circle cx={pinX} cy={pinY} r={34 * beaconPop} fill="rgba(255, 196, 54, 0.22)" />
        <circle cx={pinX} cy={pinY} r={19 * beaconPop} fill="rgba(255, 196, 54, 0.45)" />
        <circle
          cx={pinX}
          cy={pinY}
          r={10 * beaconPop}
          fill="#FFE066"
          stroke="#FFFFFF"
          strokeWidth={2.5}
        />
      </svg>

      {/* Floating animated coordinate pill cleanly clear of the PiP card */}
      <div
        style={{
          position: "absolute",
          left: isLong ? Math.max(36, pinX - 240) : 0,
          right: isLong ? undefined : 0,
          top: pinY + 34,
          display: "flex",
          justifyContent: isLong ? "flex-start" : "center",
          opacity: pillOpacity,
          translate: `0px ${pillSlideY}px`,
        }}
      >
        <div
          style={{
            padding: "8px 18px",
            borderRadius: 10,
            backgroundColor: "rgba(10, 22, 36, 0.88)",
            border: "2px solid rgba(255, 212, 71, 0.85)",
            color: "#FFECAA",
            fontFamily: "'DejaVu Sans', 'Segoe UI', system-ui, sans-serif",
            fontWeight: 700,
            fontSize: isLong ? 22 : 24,
            letterSpacing: "0.04em",
            boxShadow: "0 8px 24px rgba(0, 0, 0, 0.45)",
          }}
        >
          {pillText}
        </div>
      </div>
    </AbsoluteFill>
  );
};
