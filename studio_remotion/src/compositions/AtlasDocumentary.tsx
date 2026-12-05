import React from "react";
import {
  AbsoluteFill,
  Audio,
  Easing,
  Img,
  OffthreadVideo,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import type {
  AtlasDocumentaryProps,
  CaptionChunkProp,
  ComparativaProp,
  WordTimingProp,
} from "../types";

const FONT_STACK = "'DejaVu Sans', 'Segoe UI', system-ui, sans-serif";

const WatermarkBadge: React.FC<{ readonly text: string; readonly isLong: boolean }> = ({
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
        fontFamily: FONT_STACK,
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

const CoverFlash: React.FC<{ readonly coverImageSrc: string }> = ({ coverImageSrc }) => {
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

const BrandedOutro: React.FC<{
  readonly watermarkText: string;
  readonly isLong: boolean;
}> = ({ watermarkText, isLong }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const opEnd = Math.max(1, Math.round(0.35 * fps));
  const scEnd = Math.max(1, Math.round(0.45 * fps));
  const opacity = interpolate(frame, [0, opEnd], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.16, 1, 0.3, 1),
  });
  const scale = interpolate(frame, [0, scEnd], [0.94, 1], {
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
        fontFamily: FONT_STACK,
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

const AnimatedAtlasMap: React.FC<{
  readonly mapPlateSrc: string;
  readonly locationLabel: string;
  readonly coordText: string;
  readonly pinXPct: number;
  readonly pinYPct: number;
  readonly isLong: boolean;
  readonly flyInStartFrame: number;
}> = ({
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

  const beaconPop = spring({
    fps,
    frame: Math.max(0, localFrame - Math.round(0.35 * fps)),
    config: { damping: 14, stiffness: 140, mass: 0.8 },
  });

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

      <AbsoluteFill
        style={{
          background:
            "linear-gradient(180deg, rgba(4,10,18,0.68) 0%, rgba(4,10,18,0.06) 26%, rgba(4,10,18,0.08) 72%, rgba(4,10,18,0.74) 100%)",
        }}
      />

      <svg
        width={width}
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        style={{ position: "absolute", inset: 0, pointerEvents: "none" }}
      >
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
            fontFamily: FONT_STACK,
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

const ChapterHeader: React.FC<{
  readonly headline: string;
  readonly subtitle: string;
  readonly isLong: boolean;
}> = ({ headline, subtitle, isLong }) => {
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
        fontFamily: FONT_STACK,
        pointerEvents: "none",
      }}
    >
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

const ArchivalMediaCard: React.FC<{
  readonly mediaSrc: string;
  readonly isVideo: boolean;
  readonly keepVideoAudio: boolean;
  readonly isFullBleedHook: boolean;
  readonly isLong: boolean;
  readonly sceneIndex: number;
  readonly sceneDurationFrames: number;
}> = ({
  mediaSrc,
  isVideo,
  keepVideoAudio,
  isFullBleedHook,
  isLong,
  sceneIndex,
  sceneDurationFrames,
}) => {
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();

  const mediaUrl = mediaSrc ? staticFile(mediaSrc) : "";
  const safeDuration = Math.max(2, sceneDurationFrames);

  const driftScale = interpolate(frame, [0, safeDuration], [1.0, 1.09], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const panSign = sceneIndex % 2 === 0 ? 1 : -1;
  const driftX = interpolate(frame, [0, safeDuration], [-14 * panSign, 14 * panSign], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  if (isFullBleedHook) {
    const fadeStart = Math.max(0, safeDuration - Math.max(1, Math.round(0.35 * fps)));
    const fadeOut = interpolate(frame, [fadeStart, safeDuration], [1, 0.85], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });

    return (
      <AbsoluteFill style={{ backgroundColor: "#040A12", overflow: "hidden", opacity: fadeOut }}>
        {isVideo && mediaUrl ? (
          <OffthreadVideo
            src={mediaUrl}
            muted={!keepVideoAudio}
            volume={keepVideoAudio ? 0.16 : 0}
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
          />
        ) : mediaUrl ? (
          <Img
            src={mediaUrl}
            style={{
              width: "100%",
              height: "100%",
              objectFit: "cover",
              scale: `${driftScale}`,
              translate: `${driftX}px 0px`,
            }}
          />
        ) : null}
        <AbsoluteFill
          style={{
            background:
              "linear-gradient(180deg, rgba(4,10,18,0.62) 0%, rgba(4,10,18,0.08) 32%, rgba(4,10,18,0.12) 72%, rgba(4,10,18,0.68) 100%)",
          }}
        />
      </AbsoluteFill>
    );
  }

  const enter = spring({
    fps,
    frame,
    config: { damping: 16, stiffness: 120, mass: 0.85 },
  });
  const cardScale = interpolate(enter, [0, 1], [0.92, 1.0]);
  const cardY = interpolate(enter, [0, 1], [46, 0]);
  const cardOpacity = interpolate(frame, [0, Math.max(1, Math.round(0.28 * fps))], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const cardW = isLong ? Math.round(width * 0.45) : Math.round(width * 0.86);
  const cardH = isLong ? Math.round(height * 0.56) : Math.round(height * 0.34);
  const cardLeft = isLong ? Math.round(width * 0.5) : Math.round((width - cardW) / 2);
  const cardTop = isLong ? Math.round((height - cardH) * 0.5) : Math.round(height * 0.36);

  return (
    <div
      style={{
        position: "absolute",
        left: cardLeft,
        top: cardTop,
        width: cardW,
        height: cardH,
        borderRadius: 12,
        overflow: "hidden",
        border: "3px solid rgba(255, 212, 71, 0.88)",
        boxShadow: "0 22px 48px rgba(0, 0, 0, 0.65)",
        backgroundColor: "#0A1422",
        opacity: cardOpacity,
        scale: `${cardScale}`,
        translate: `0px ${cardY}px`,
      }}
    >
      {isVideo && mediaUrl ? (
        <OffthreadVideo
          src={mediaUrl}
          muted={!keepVideoAudio}
          volume={keepVideoAudio ? 0.16 : 0}
          style={{ width: "100%", height: "100%", objectFit: "cover" }}
        />
      ) : mediaUrl ? (
        <Img
          src={mediaUrl}
          style={{
            width: "100%",
            height: "100%",
            objectFit: "cover",
            scale: `${driftScale}`,
            translate: `${driftX}px 0px`,
          }}
        />
      ) : null}
    </div>
  );
};

const ComparisonBoard: React.FC<{
  readonly comparativa: ComparativaProp;
  readonly isLong: boolean;
}> = ({ comparativa, isLong }) => {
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
        fontFamily: FONT_STACK,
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
                fontSize: 34,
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

const KineticCaptions: React.FC<{
  readonly captions: readonly CaptionChunkProp[];
  readonly isLong: boolean;
  readonly isFullBleedHook: boolean;
}> = ({ captions, isLong, isFullBleedHook }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const nowSec = frame / fps;

  const safeCaptions: readonly CaptionChunkProp[] = Array.isArray(captions) ? captions : [];

  const activeChunk = safeCaptions.find((c, idx) => {
    const nextStart = idx + 1 < safeCaptions.length ? safeCaptions[idx + 1].startSec : c.endSec + 0.35;
    const holdEnd = Math.min(c.endSec + 0.2, nextStart - 0.01);
    return nowSec >= c.startSec && nowSec <= Math.max(c.endSec, holdEnd);
  });

  if (!activeChunk) {
    return null;
  }

  const chunkWords: readonly WordTimingProp[] = Array.isArray(activeChunk.words) ? activeChunk.words : [];
  const chunkLines: readonly (readonly number[])[] = Array.isArray(activeChunk.lines) ? activeChunk.lines : [];
  if (chunkWords.length === 0 || chunkLines.length === 0) {
    return null;
  }

  let activeWordIdx = 0;
  for (let i = 0; i < chunkWords.length; i++) {
    if (nowSec >= chunkWords[i].startSec) {
      activeWordIdx = i;
    }
  }

  const posStyle: React.CSSProperties = isLong
    ? { bottom: 72, left: 120, right: 120 }
    : isFullBleedHook
      ? { top: 220, left: 72, right: 72 }
      : { bottom: 350, left: 72, right: 72 };

  return (
    <div
      style={{
        position: "absolute",
        ...posStyle,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: 6,
        textAlign: "center",
        fontFamily: FONT_STACK,
        fontWeight: 900,
        fontSize: isLong ? 46 : isFullBleedHook ? 48 : 44,
        lineHeight: 1.18,
        letterSpacing: "0.015em",
        pointerEvents: "none",
      }}
    >
      {chunkLines.map((lineWordIndices: readonly number[], li: number) => (
        <div
          key={li}
          style={{
            display: "flex",
            flexWrap: "nowrap",
            justifyContent: "center",
            gap: 12,
          }}
        >
          {lineWordIndices.map((wi: number) => {
            const w = chunkWords[wi];
            if (!w) return null;
            const isActive = wi === activeWordIdx;
            const isPast = wi < activeWordIdx;
            return (
              <span
                key={wi}
                style={{
                  color: isActive ? "#FFD447" : isPast ? "#FFFFFF" : "#E2E8F0",
                  scale: isActive ? "1.06" : "1",
                  textShadow:
                    "0 4px 0 rgba(0,0,0,0.95), 0 -2px 0 rgba(0,0,0,0.95), 3px 0 0 rgba(0,0,0,0.95), -3px 0 0 rgba(0,0,0,0.95), 0 8px 18px rgba(0,0,0,0.85)",
                }}
              >
                {w.text.toUpperCase()}
              </span>
            );
          })}
        </div>
      ))}
    </div>
  );
};

const BackgroundMusic: React.FC<{
  readonly src: string;
  readonly totalDurationInFrames: number;
}> = ({ src, totalDurationInFrames }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const safeTotal = Math.max(4, totalDurationInFrames);
  const fadeInEnd = Math.min(Math.round(1.0 * fps), Math.max(1, Math.floor(safeTotal * 0.2)));
  const fadeOutStart = Math.max(fadeInEnd + 1, safeTotal - Math.round(2.5 * fps));

  const volume = interpolate(frame, [0, fadeInEnd, fadeOutStart, safeTotal], [0.01, 0.085, 0.085, 0.0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return <Audio src={staticFile(src)} loop volume={volume} />;
};

export const AtlasDocumentary: React.FC<AtlasDocumentaryProps> = (props) => {
  const isLong = props.videoFormat === "long" || props.width > props.height;
  const scenes = Array.isArray(props.scenes) ? props.scenes : [];
  const comparativa = props.comparativa ?? {
    tituloIzq: "EVIDENCIA DOCUMENTADA",
    textoIzq: "Registros históricos y hechos verificables del caso.",
    tituloDer: "INCÓGNITA ABIERTA",
    textoDer: "Elementos clave que siguen alimentando el misterio.",
  };

  const firstMapScene = scenes.find((s) => !s.isFullBleedHook);
  const flyInStartFrame = firstMapScene
    ? Math.max(0, Math.round(firstMapScene.startFrame))
    : Math.max(0, Math.round(props.coverDurationInFrames || 0));

  const lastScene = scenes[scenes.length - 1];
  const contentEndFrame = Math.max(
    1,
    Math.round(
      lastScene
        ? lastScene.startFrame + lastScene.durationInFrames
        : (props.totalDurationInFrames || 240) - (props.outroDurationInFrames || 0),
    ),
  );

  return (
    <AbsoluteFill style={{ backgroundColor: "#040A12" }}>
      <Sequence from={0} durationInFrames={contentEndFrame} name="MapaAtlas">
        <AnimatedAtlasMap
          mapPlateSrc={props.mapPlateSrc || ""}
          locationLabel={props.locationLabel || ""}
          coordText={props.coordText || ""}
          pinXPct={Number.isFinite(props.pinXPct) ? props.pinXPct : 0.5}
          pinYPct={Number.isFinite(props.pinYPct) ? props.pinYPct : 0.23}
          isLong={isLong}
          flyInStartFrame={flyInStartFrame}
        />
      </Sequence>

      {scenes.map((scene) => {
        const sceneFrom = Math.max(0, Math.round(scene.startFrame || 0));
        const sceneDur = Math.max(1, Math.round(scene.durationInFrames || 24));
        return (
          <Sequence
            key={scene.index}
            from={sceneFrom}
            durationInFrames={sceneDur}
            name={`Escena ${scene.index}`}
          >
            {scene.audioSrc ? <Audio src={staticFile(scene.audioSrc)} volume={1.0} /> : null}

            {scene.isComparisonCard ? (
              <>
                <ComparisonBoard comparativa={comparativa} isLong={isLong} />
                <ChapterHeader
                  headline={scene.headline || props.locationLabel || "BALANCE DEL CASO"}
                  subtitle="¿Evidencia o misterio abierto?"
                  isLong={isLong}
                />
              </>
            ) : (
              <>
                <ArchivalMediaCard
                  mediaSrc={scene.mediaSrc || ""}
                  isVideo={Boolean(scene.isVideo)}
                  keepVideoAudio={Boolean(scene.keepVideoAudio)}
                  isFullBleedHook={Boolean(scene.isFullBleedHook)}
                  isLong={isLong}
                  sceneIndex={scene.index}
                  sceneDurationFrames={sceneDur}
                />
                {!scene.isFullBleedHook ? (
                  <ChapterHeader
                    headline={scene.headline || ""}
                    subtitle={scene.subtitle || ""}
                    isLong={isLong}
                  />
                ) : null}
              </>
            )}

            <KineticCaptions
              captions={Array.isArray(scene.captions) ? scene.captions : []}
              isLong={isLong}
              isFullBleedHook={Boolean(scene.isFullBleedHook)}
            />
          </Sequence>
        );
      })}

      {props.bgMusicSrc ? (
        <BackgroundMusic
          src={props.bgMusicSrc}
          totalDurationInFrames={props.totalDurationInFrames}
        />
      ) : null}

      {props.outroDurationInFrames > 0 ? (
        <Sequence
          from={contentEndFrame}
          durationInFrames={Math.max(1, Math.round(props.outroDurationInFrames))}
          name="Outro"
        >
          <BrandedOutro watermarkText={props.watermarkText} isLong={isLong} />
        </Sequence>
      ) : null}

      <WatermarkBadge text={props.watermarkText} isLong={isLong} />

      {props.coverDurationInFrames > 0 && props.coverImageSrc ? (
        <Sequence
          from={0}
          durationInFrames={Math.max(1, Math.round(props.coverDurationInFrames))}
          name="CoverFlash"
        >
          <CoverFlash coverImageSrc={props.coverImageSrc} />
        </Sequence>
      ) : null}
    </AbsoluteFill>
  );
};
