import React from "react";
import { Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";

type Props = {
  readonly headline: string;
  readonly subtitle: string;
  readonly isLong: boolean;
};

export const ChapterHeader: React.FC<Props> = ({ headline, subtitle, isLong }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const barEnd = Math.max(1, Math.round(0.4 * fps));
  const titleEnd = Math.max(3, Math.round(0.45 * fps));
  const subStart = Math.max(1, Math.round(0.18 * fps));
  const subEnd = Math.max(subStart + 1, Math.round(0.55 * fps));

  const barWidth = interpolate(frame, [0, barEnd], [0, isLong ? 96 : 86], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.16, 1, 0.3, 1),
  });
  const titleOpacity = interpolate(frame, [2, titleEnd], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const titleSlideX = interpolate(frame, [2, titleEnd], [-22, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.16, 1, 0.3, 1),
  });
  const subOpacity = interpolate(frame, [subStart, subEnd], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <div
      style={{
        position: "absolute",
        left: isLong ? 76 : 62,
        top: isLong ? 52 : 90,
        maxWidth: isLong ? "44%" : "72%",
        fontFamily: "'DejaVu Sans', 'Segoe UI', system-ui, sans-serif",
        pointerEvents: "none",
      }}
    >
      {/* Signature CartoVerso golden bar drawing horizontally */}
      <div
        style={{
          width: barWidth,
          height: 7,
          backgroundColor: "#FFD447",
          borderRadius: 3,
          marginBottom: 14,
          boxShadow: "0 2px 10px rgba(255, 212, 71, 0.4)",
        }}
      />

      <div
        style={{
          color: "#FFD447",
          fontSize: isLong ? 48 : 44,
          fontWeight: 800,
          lineHeight: 1.08,
          letterSpacing: "0.02em",
          textTransform: "uppercase",
          textShadow: "0 3px 12px rgba(0, 0, 0, 0.85)",
          opacity: titleOpacity,
          translate: `${titleSlideX}px 0px`,
        }}
      >
        {(headline || "EXPEDIENTE").slice(0, 30)}
      </div>

      {subtitle ? (
        <div
          style={{
            marginTop: 10,
            color: "#F8FAFC",
            fontSize: isLong ? 30 : 28,
            fontWeight: 700,
            lineHeight: 1.24,
            textShadow: "0 2px 10px rgba(0, 0, 0, 0.9)",
            opacity: subOpacity,
          }}
        >
          {subtitle.slice(0, 68)}
        </div>
      ) : null}
    </div>
  );
};
