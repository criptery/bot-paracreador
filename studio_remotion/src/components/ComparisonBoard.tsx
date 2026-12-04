import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import type { ComparativaProp } from "../types";

type Props = {
  readonly comparativa: ComparativaProp;
  readonly isLong: boolean;
};

export const ComparisonBoard: React.FC<Props> = ({ comparativa, isLong }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const leftSpring = spring({
    fps,
    frame,
    config: { damping: 16, stiffness: 120 },
  });
  const rightSpring = spring({
    fps,
    frame: Math.max(0, frame - Math.round(0.32 * fps)),
    config: { damping: 16, stiffness: 120 },
  });

  const boxes = [
    {
      title: (comparativa.tituloIzq || "EVIDENCIA DOCUMENTADA").toUpperCase(),
      body: comparativa.textoIzq || "Registros históricos y hechos verificables del caso.",
      accent: "#38BDF8",
      prog: leftSpring,
    },
    {
      title: (comparativa.tituloDer || "INCÓGNITA ABIERTA").toUpperCase(),
      body: comparativa.textoDer || "Elementos clave que siguen alimentando el misterio.",
      accent: "#FFD447",
      prog: rightSpring,
    },
  ];

  return (
    <AbsoluteFill
      style={{
        backgroundColor: "rgba(5, 12, 22, 0.56)",
        display: "flex",
        flexDirection: isLong ? "row" : "column",
        alignItems: "center",
        justifyContent: "center",
        gap: isLong ? 48 : 30,
        padding: isLong ? "160px 100px 120px" : "240px 76px 390px",
        fontFamily: "'DejaVu Sans', 'Segoe UI', system-ui, sans-serif",
      }}
    >
      {boxes.map((box, idx) => {
        const slideY = interpolate(box.prog, [0, 1], [36, 0]);
        const opacity = interpolate(box.prog, [0, 0.6], [0, 1], { extrapolateRight: "clamp" });
        return (
          <div
            key={idx}
            style={{
              flex: isLong ? 1 : undefined,
              width: isLong ? undefined : "100%",
              minHeight: isLong ? 390 : 250,
              borderRadius: 20,
              backgroundColor: "rgba(8, 18, 32, 0.92)",
              border: `3px solid ${box.accent}`,
              padding: "28px 34px",
              boxShadow: "0 18px 42px rgba(0, 0, 0, 0.6)",
              opacity,
              translate: `0px ${slideY}px`,
            }}
          >
            <div
              style={{
                width: 64,
                height: 6,
                borderRadius: 3,
                backgroundColor: box.accent,
                marginBottom: 16,
              }}
            />
            <div
              style={{
                color: box.accent,
                fontSize: isLong ? 34 : 34,
                fontWeight: 800,
                letterSpacing: "0.03em",
                marginBottom: 16,
              }}
            >
              {box.title}
            </div>
            <div
              style={{
                color: "#F1F5F9",
                fontSize: isLong ? 30 : 32,
                fontWeight: 500,
                lineHeight: 1.35,
              }}
            >
              {box.body}
            </div>
          </div>
        );
      })}
    </AbsoluteFill>
  );
};
