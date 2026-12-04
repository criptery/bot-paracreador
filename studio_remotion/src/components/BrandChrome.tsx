import React from "react";
import { AbsoluteFill, Easing, Img, interpolate, staticFile, useCurrentFrame, useVideoConfig } from "remotion";

export const WatermarkBadge: React.FC<{ readonly text: string; readonly isLong: boolean }> = ({
  text,
  isLong,
}) => {
  if (!text) return null;
  return (
    <div
      style={{
        position: "absolute",
        top: isLong ? 34 : 52,
        right: isLong ? 48 : 44,
        padding: "8px 18px",
        borderRadius: 10,
        backgroundColor: "rgba(8, 16, 28, 0.72)",
        border: "2px solid rgba(120, 210, 255, 0.5)",
        color: "#E8F6FF",
        fontFamily: "'DejaVu Sans', 'Segoe UI', system-ui, sans-serif",
        fontWeight: 700,
        fontSize: isLong ? 22 : 24,
        letterSpacing: "0.04em",
        pointerEvents: "none",
      }}
    >
      {text}
    </div>
  );
};

export const CoverFlash: React.FC<{ readonly coverImageSrc: string }> = ({ coverImageSrc }) => {
  if (!coverImageSrc) return null;
  return (
    <AbsoluteFill style={{ backgroundColor: "#040A12" }}>
      <Img
        src={staticFile(coverImageSrc)}
        style={{ width: "100%", height: "100%", objectFit: "cover" }}
      />
    </AbsoluteFill>
  );
};

export const BrandedOutro: React.FC<{
  readonly watermarkText: string;
  readonly isLong: boolean;
}> = ({ watermarkText, isLong }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const opacity = interpolate(frame, [0, Math.round(0.35 * fps)], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.16, 1, 0.3, 1),
  });
  const scale = interpolate(frame, [0, Math.round(0.45 * fps)], [0.94, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.16, 1, 0.3, 1),
  });

  return (
    <AbsoluteFill
      style={{
        background: "radial-gradient(circle at 50% 45%, #12243A 0%, #07101C 72%, #03070D 100%)",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        gap: 24,
        fontFamily: "'DejaVu Sans', 'Segoe UI', system-ui, sans-serif",
        opacity,
        scale: `${scale}`,
      }}
    >
      <div
        style={{
          color: "#67E8F9",
          fontSize: isLong ? 74 : 68,
          fontWeight: 900,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
        }}
      >
        {watermarkText || "DOCUMENT_AI"}
      </div>
      <div
        style={{
          color: "#E2E8F0",
          fontSize: isLong ? 34 : 32,
          fontWeight: 600,
        }}
      >
        ¡GRACIAS POR VER!
      </div>
      <div
        style={{
          marginTop: 14,
          color: "#FFD447",
          fontSize: isLong ? 28 : 26,
          fontWeight: 800,
          letterSpacing: "0.07em",
        }}
      >
        {isLong ? "SUSCRÍBETE · COMENTA · COMPARTE" : "COMENTA · GUARDA · COMPARTE · SÍGUEME"}
      </div>
    </AbsoluteFill>
  );
};
