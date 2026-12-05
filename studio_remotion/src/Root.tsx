import React from "react";
import { type CalculateMetadataFunction, Composition } from "remotion";
import { AtlasDocumentary } from "./compositions/AtlasDocumentary";
import type { AtlasDocumentaryProps } from "./types";

const calculateMetadata: CalculateMetadataFunction<AtlasDocumentaryProps> = ({ props }) => ({
  durationInFrames: Math.max(24, Math.round(props.totalDurationInFrames || 240)),
  fps: Math.max(12, Math.round(props.fps || 24)),
  width: Math.max(320, Math.round(props.width || 1080)),
  height: Math.max(320, Math.round(props.height || 1920)),
});

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="AtlasDocumentary"
      component={AtlasDocumentary}
      durationInFrames={240}
      fps={24}
      width={1080}
      height={1920}
      calculateMetadata={calculateMetadata}
      defaultProps={{
        width: 1080,
        height: 1920,
        fps: 24,
        totalDurationInFrames: 240,
        videoFormat: "short",
        visualStyle: "atlas",
        narrativeTone: "tecnico",
        watermarkText: "document_ai",
        title: "El Enigma de Coyame",
        locationLabel: "COYAME, CHIHUAHUA",
        epocaText: "AGOSTO DE 1974",
        coordText: "29.7°N · 105.3°W",
        macroMapPlateSrc: "",
        mapPlateSrc: "",
        macroZoom: 4,
        detailZoom: 10,
        pinXPct: 0.5,
        pinYPct: 0.24,
        coverImageSrc: "",
        coverDurationInFrames: 6,
        outroDurationInFrames: 48,
        bgMusicSrc: "",
        comparativa: {
          tituloIzq: "EVIDENCIA DOCUMENTADA",
          textoIzq: "Archivos de aviación y registros históricos locales.",
          tituloDer: "INCÓGNITA ABIERTA",
          textoDer: "Relatos persistentes que alimentan el misterio desde 1974.",
        },
        scenes: [],
      }}
    />
  );
};
