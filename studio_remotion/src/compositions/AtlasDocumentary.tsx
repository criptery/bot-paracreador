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
  VisualStyleProp,
  WordTimingProp,
} from "../types";

const FONT_STACK = "'DejaVu Sans', 'Segoe UI', system-ui, sans-serif";
const MONO_STACK = "'DejaVu Sans Mono', 'Consolas', monospace";

type SeamState = {
  readonly opacity: number;
  readonly scale: number;
  readonly tx: number;
  readonly blurPx: number;
  readonly flashOpacity: number;
  readonly veilOpacity: number;
};

const computeSceneSeam = (
  frame: number,
  sceneDur: number,
  fps: number,
  isFirstScene: boolean,
  isLastScene: boolean,
  visualStyle: VisualStyleProp,
  narrativeTone: "tecnico" | "mistico",
): SeamState => {
  const isPixel = visualStyle === "retro16" || visualStyle === "pokemon";
  const isMistico = narrativeTone === "mistico";

  const enterFrames = Math.max(4, Math.round((isMistico ? 0.52 : 0.36) * fps));
  const exitFrames = Math.max(4, Math.round((isMistico ? 0.42 : 0.30) * fps));
  const exitStart = Math.max(enterFrames + 1, sceneDur - exitFrames);

  let opacity = 1;
  let scale = 1;
  let tx = 0;
  let blurPx = 0;
  let flashOpacity = 0;
  let veilOpacity = 0;

  if (!isFirstScene && frame < enterFrames) {
    const p = Math.max(0, Math.min(1, frame / Math.max(1, enterFrames)));
    if (isPixel) {
      const stepped = Math.round(p * 6) / 6;
      if (isMistico) {
        opacity = interpolate(stepped, [0, 1], [0.15, 1]);
        veilOpacity = 1 - stepped;
      } else {
        tx = Math.round((1 - stepped) * 96);
        opacity = stepped < 0.15 ? 0.4 : 1;
        flashOpacity = frame < 2 ? 0.18 : 0;
      }
    } else if (isMistico) {
      // Forward Z-axis Zoom-Through + Rack-Focus clearing (Z sign > 0 matching outgoing push)
      const eased = Easing.bezier(0.16, 1, 0.3, 1)(p);
      scale = interpolate(eased, [0, 1], [0.89, 1.0]);
      opacity = interpolate(p, [0, 0.65], [0.22, 1], { extrapolateRight: "clamp" });
      blurPx = interpolate(eased, [0, 1], [8, 0]);
      veilOpacity = interpolate(p, [0, 1], [0.46, 0]);
    } else {
      // Tecnico: Cut-the-Curve leftward velocity-matched arrival + crisp documentary shutter pulse
      const eased = Easing.bezier(0.16, 1, 0.3, 1)(p);
      tx = interpolate(eased, [0, 1], [108, 0]);
      opacity = interpolate(p, [0, 0.45], [0.35, 1], { extrapolateRight: "clamp" });
      flashOpacity = frame < 4 ? interpolate(frame, [0, 4], [0.20, 0], { extrapolateRight: "clamp" }) : 0;
    }
  } else if (!isLastScene && frame >= exitStart) {
    const p = Math.max(0, Math.min(1, (frame - exitStart) / Math.max(1, sceneDur - exitStart)));
    if (isPixel) {
      const stepped = Math.round(p * 6) / 6;
      if (isMistico) {
        opacity = interpolate(stepped, [0, 1], [1, 0.18]);
        veilOpacity = stepped * 0.85;
      } else {
        tx = -Math.round(stepped * 96);
        opacity = interpolate(stepped, [0, 1], [1, 0.35]);
      }
    } else if (isMistico) {
      // Forward Z-axis push into mist (matches incoming 0.89 -> 1.0 forward vector)
      const eased = Easing.bezier(0.65, 0, 1, 1)(p);
      scale = interpolate(eased, [0, 1], [1.0, 1.14]);
      opacity = interpolate(p, [0, 1], [1, 0.20]);
      veilOpacity = interpolate(p, [0, 1], [0, 0.42]);
    } else {
      // Tecnico: Cut-the-Curve leftward acceleration into cut
      const eased = Easing.bezier(0.7, 0, 1, 1)(p);
      tx = interpolate(eased, [0, 1], [0, -108]);
      opacity = interpolate(p, [0, 1], [1, 0.28]);
    }
  }

  return { opacity, scale, tx, blurPx, flashOpacity, veilOpacity };
};

const WatermarkBadge: React.FC<{
  readonly text: string;
  readonly isLong: boolean;
  readonly visualStyle: VisualStyleProp;
}> = ({ text, isLong, visualStyle }) => {
  if (!text) return null;
  const isPixel = visualStyle === "retro16" || visualStyle === "pokemon";
  return (
    <div
      style={{
        position: "absolute",
        top: isLong ? 34 : 52,
        right: isLong ? 48 : 44,
        padding: "8px 18px",
        borderRadius: isPixel ? 4 : 10,
        backgroundColor: "rgba(8, 16, 28, 0.76)",
        border: isPixel
          ? "3px solid rgba(255, 212, 71, 0.82)"
          : "2px solid rgba(120, 210, 255, 0.5)",
        color: "#E8F6FF",
        fontFamily: isPixel ? MONO_STACK : FONT_STACK,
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
  readonly narrativeTone: "tecnico" | "mistico";
}> = ({ watermarkText, isLong, narrativeTone }) => {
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

  const bgGrad =
    narrativeTone === "mistico"
      ? "radial-gradient(circle at 50% 45%, #23163C 0%, #0C091A 72%, #04030A 100%)"
      : "radial-gradient(circle at 50% 45%, #12243A 0%, #07101C 72%, #03070D 100%)";

  return (
    <AbsoluteFill
      style={{
        background: bgGrad,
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
          color: narrativeTone === "mistico" ? "#FDE047" : "#67E8F9",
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
  readonly macroMapPlateSrc: string;
  readonly mapPlateSrc: string;
  readonly locationLabel: string;
  readonly coordText: string;
  readonly detailZoom: number;
  readonly pinXPct: number;
  readonly pinYPct: number;
  readonly isLong: boolean;
  readonly flyInStartFrame: number;
  readonly reZoomStartFrame: number;
}> = ({
  macroMapPlateSrc,
  mapPlateSrc,
  locationLabel,
  coordText,
  detailZoom,
  pinXPct,
  pinYPct,
  isLong,
  flyInStartFrame,
  reZoomStartFrame,
}) => {
  const frame = useCurrentFrame();
  const { fps, width, height, durationInFrames } = useVideoConfig();
  const localFrame = Math.max(0, frame - flyInStartFrame);

  const flyEnd = Math.max(2, Math.round(1.45 * fps));
  const crossStart = Math.max(1, Math.round(0.38 * fps));
  const crossEnd = Math.max(crossStart + 1, Math.round(1.25 * fps));
  const pillStart = Math.max(1, Math.round(0.45 * fps));
  const pillEnd = Math.max(pillStart + 1, Math.round(1.05 * fps));

  const initialDive = interpolate(localFrame, [0, flyEnd], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.22, 1, 0.36, 1),
  });

  let midDip = 0;
  if (reZoomStartFrame > flyInStartFrame + flyEnd) {
    const rf = frame - reZoomStartFrame;
    const rHalf = Math.max(2, Math.round(0.55 * fps));
    const rEnd = Math.max(rHalf + 2, Math.round(1.25 * fps));
    if (rf >= 0 && rf <= rEnd) {
      midDip = interpolate(rf, [0, rHalf, rEnd], [0, 0.85, 0], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      });
    }
  }

  const macroScale = interpolate(initialDive, [0, 1], [1.02, 2.75]) * (1 - 0.32 * midDip);
  const baseDetailOpacity = macroMapPlateSrc
    ? interpolate(localFrame, [crossStart, crossEnd], [0, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      })
    : 1;
  const detailOpacity = Math.max(0, Math.min(1, baseDetailOpacity * (1 - 0.82 * midDip)));

  const driftZoom = interpolate(frame, [0, Math.max(1, durationInFrames)], [1.0, 1.09], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const detailDiveScale = interpolate(initialDive, [0, 1], [0.64, 1.0]) * (1 - 0.14 * midDip);
  const detailScale = detailDiveScale * driftZoom;
  const driftPanX = Math.sin(frame / Math.max(1, fps * 3.2)) * 10;

  const pinX = Math.round(width * pinXPct);
  const pinY = Math.round(height * pinYPct);

  const beaconPop = spring({
    fps,
    frame: Math.max(0, localFrame - Math.round(0.25 * fps)),
    config: { damping: 14, stiffness: 140, mass: 0.8 },
  });

  const pulsePeriod = Math.max(2, Math.round(2.0 * fps));
  const p1 = (localFrame % pulsePeriod) / pulsePeriod;
  const p2 = ((localFrame + Math.floor(pulsePeriod / 2)) % pulsePeriod) / pulsePeriod;
  const radarAngleDeg = (frame * 2.8) % 360;

  const pillOpacity = interpolate(localFrame, [pillStart, pillEnd], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const pillSlideY = interpolate(localFrame, [pillStart, pillEnd], [14, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.16, 1, 0.3, 1),
  });

  const isSatelliteLocked = detailOpacity > 0.65;
  const modeTag = isSatelliteLocked ? `SATÉLITE Z${detailZoom}` : "VISTA CONTINENTAL";
  const cleanLoc = (locationLabel || "ARCHIVO").toUpperCase().slice(0, 30);
  const pillText = `${cleanLoc}  |  ${coordText || "ARCHIVO GEOGRÁFICO"}`;
  const bracketGap = Math.round(interpolate(initialDive, [0, 1], [68, 28]) + 18 * midDip);

  return (
    <AbsoluteFill style={{ backgroundColor: "#061522", overflow: "hidden" }}>
      {macroMapPlateSrc ? (
        <AbsoluteFill
          style={{
            transformOrigin: `${pinXPct * 100}% ${pinYPct * 100}%`,
            scale: `${macroScale}`,
          }}
        >
          <Img
            src={staticFile(macroMapPlateSrc)}
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
          />
        </AbsoluteFill>
      ) : null}

      {mapPlateSrc ? (
        <AbsoluteFill
          style={{
            transformOrigin: `${pinXPct * 100}% ${pinYPct * 100}%`,
            scale: `${detailScale}`,
            translate: `${driftPanX}px 0px`,
            opacity: detailOpacity,
          }}
        >
          <Img
            src={staticFile(mapPlateSrc)}
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
          />
        </AbsoluteFill>
      ) : null}

      <AbsoluteFill
        style={{
          background:
            "linear-gradient(180deg, rgba(4,10,18,0.72) 0%, rgba(4,10,18,0.08) 24%, rgba(4,10,18,0.10) 70%, rgba(4,10,18,0.78) 100%)",
        }}
      />

      <svg
        width={width}
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        style={{ position: "absolute", inset: 0, pointerEvents: "none" }}
      >
        <defs>
          <radialGradient id="radarConeGrad" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="rgba(255, 212, 71, 0.34)" />
            <stop offset="70%" stopColor="rgba(56, 189, 248, 0.12)" />
            <stop offset="100%" stopColor="rgba(56, 189, 248, 0.0)" />
          </radialGradient>
        </defs>

        <circle
          cx={pinX}
          cy={pinY}
          r={96 * beaconPop}
          fill="none"
          stroke="rgba(103, 232, 249, 0.28)"
          strokeWidth={1.6}
          strokeDasharray="6 8"
        />

        <g transform={`translate(${pinX}, ${pinY}) rotate(${radarAngleDeg})`}>
          <path
            d={`M 0 0 L ${-34 * beaconPop} ${-92 * beaconPop} A ${98 * beaconPop} ${98 * beaconPop} 0 0 1 ${34 * beaconPop} ${-92 * beaconPop} Z`}
            fill="url(#radarConeGrad)"
          />
          <line
            x1={0}
            y1={0}
            x2={0}
            y2={-96 * beaconPop}
            stroke="rgba(255, 224, 102, 0.65)"
            strokeWidth={2}
          />
        </g>

        {[
          [-1, -1],
          [1, -1],
          [-1, 1],
          [1, 1],
        ].map(([sx, sy], bi) => (
          <path
            key={bi}
            d={`M ${pinX + sx * bracketGap} ${pinY + sy * (bracketGap - 12)} L ${pinX + sx * bracketGap} ${pinY + sy * bracketGap} L ${pinX + sx * (bracketGap - 12)} ${pinY + sy * bracketGap}`}
            fill="none"
            stroke="rgba(255, 212, 71, 0.85)"
            strokeWidth={2.6}
          />
        ))}

        <line x1={pinX - 58 * beaconPop} y1={pinY} x2={pinX - 16 * beaconPop} y2={pinY} stroke="rgba(255, 212, 71, 0.72)" strokeWidth={2} />
        <line x1={pinX + 16 * beaconPop} y1={pinY} x2={pinX + 58 * beaconPop} y2={pinY} stroke="rgba(255, 212, 71, 0.72)" strokeWidth={2} />
        <line x1={pinX} y1={pinY - 58 * beaconPop} x2={pinX} y2={pinY - 16 * beaconPop} stroke="rgba(255, 212, 71, 0.72)" strokeWidth={2} />
        <line x1={pinX} y1={pinY + 16 * beaconPop} x2={pinX} y2={pinY + 58 * beaconPop} stroke="rgba(255, 212, 71, 0.72)" strokeWidth={2} />

        <circle
          cx={pinX}
          cy={pinY}
          r={(16 + p1 * 82) * beaconPop}
          fill="none"
          stroke={`rgba(255, 212, 71, ${Math.max(0, 0.68 * (1 - p1))})`}
          strokeWidth={2.5}
        />
        <circle
          cx={pinX}
          cy={pinY}
          r={(16 + p2 * 82) * beaconPop}
          fill="none"
          stroke={`rgba(56, 189, 248, ${Math.max(0, 0.52 * (1 - p2))})`}
          strokeWidth={2}
        />

        <circle cx={pinX} cy={pinY} r={32 * beaconPop} fill="rgba(255, 196, 54, 0.22)" />
        <circle cx={pinX} cy={pinY} r={17 * beaconPop} fill="rgba(255, 196, 54, 0.48)" />
        <circle cx={pinX} cy={pinY} r={9.5 * beaconPop} fill="#FFE066" stroke="#FFFFFF" strokeWidth={2.5} />
      </svg>

      <div
        style={{
          position: "absolute",
          left: isLong ? Math.max(28, pinX - 270) : 24,
          right: isLong ? undefined : 24,
          top: pinY + 42,
          display: "flex",
          flexDirection: "column",
          alignItems: isLong ? "flex-start" : "center",
          gap: 6,
          opacity: pillOpacity,
          translate: `0px ${pillSlideY}px`,
          pointerEvents: "none",
        }}
      >
        <div
          style={{
            padding: "8px 18px",
            borderRadius: 10,
            backgroundColor: "rgba(8, 18, 32, 0.90)",
            border: "2px solid rgba(255, 212, 71, 0.88)",
            color: "#FFECAA",
            fontFamily: FONT_STACK,
            fontWeight: 700,
            fontSize: isLong ? 21 : 22,
            letterSpacing: "0.035em",
            boxShadow: "0 8px 24px rgba(0, 0, 0, 0.55)",
            whiteSpace: "nowrap",
          }}
        >
          {pillText}
        </div>
        <div
          style={{
            padding: "3px 12px",
            borderRadius: 6,
            backgroundColor: "rgba(6, 22, 38, 0.82)",
            border: "1px solid rgba(103, 232, 249, 0.45)",
            color: "#67E8F9",
            fontFamily: FONT_STACK,
            fontWeight: 700,
            fontSize: 16,
            letterSpacing: "0.09em",
          }}
        >
          {modeTag}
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
  readonly enterDelayFrames: number;
  readonly narrativeTone: "tecnico" | "mistico";
}> = ({
  mediaSrc,
  isVideo,
  keepVideoAudio,
  isFullBleedHook,
  isLong,
  sceneIndex,
  sceneDurationFrames,
  enterDelayFrames,
  narrativeTone,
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
    const seam = computeSceneSeam(frame, safeDuration, fps, true, false, "atlas", narrativeTone);
    return (
      <AbsoluteFill
        style={{
          backgroundColor: "#040A12",
          overflow: "hidden",
          opacity: seam.opacity,
          scale: `${seam.scale}`,
          translate: `${seam.tx}px 0px`,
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
        <AbsoluteFill
          style={{
            background:
              "linear-gradient(180deg, rgba(4,10,18,0.62) 0%, rgba(4,10,18,0.08) 32%, rgba(4,10,18,0.12) 72%, rgba(4,10,18,0.68) 100%)",
          }}
        />
      </AbsoluteFill>
    );
  }

  const delayedFrame = frame - Math.max(0, enterDelayFrames);
  if (delayedFrame < 0) {
    return null;
  }

  const enter = spring({
    fps,
    frame: delayedFrame,
    config: narrativeTone === "mistico"
      ? { damping: 22, stiffness: 88, mass: 1.0 }
      : { damping: 16, stiffness: 135, mass: 0.82 },
  });
  const cardScale = interpolate(enter, [0, 1], [narrativeTone === "mistico" ? 0.90 : 0.94, 1.0]);
  const cardX = narrativeTone === "tecnico" ? interpolate(enter, [0, 1], [54, 0]) : 0;
  const cardY = narrativeTone === "mistico" ? interpolate(enter, [0, 1], [44, 0]) : interpolate(enter, [0, 1], [18, 0]);
  const cardOpacity = interpolate(delayedFrame, [0, Math.max(1, Math.round(0.28 * fps))], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const cardW = isLong ? Math.round(width * 0.45) : Math.round(width * 0.86);
  const cardH = isLong ? Math.round(height * 0.56) : Math.round(height * 0.32);
  const cardLeft = isLong ? Math.round(width * 0.5) : Math.round((width - cardW) / 2);
  const cardTop = isLong ? Math.round((height - cardH) * 0.5) : Math.round(height * 0.38);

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
        translate: `${cardX}px ${cardY}px`,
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

const FullFrameDocumentaryStage: React.FC<{
  readonly mediaSrc: string;
  readonly isVideo: boolean;
  readonly keepVideoAudio: boolean;
  readonly isLandscapePhoto: boolean;
  readonly isContextMap: boolean;
  readonly isFirstScene: boolean;
  readonly isLastScene: boolean;
  readonly showActBadge: boolean;
  readonly actHeadline: string;
  readonly epocaText: string;
  readonly locationLabel: string;
  readonly visualStyle: VisualStyleProp;
  readonly narrativeTone: "tecnico" | "mistico";
  readonly isLong: boolean;
  readonly sceneIndex: number;
  readonly sceneDurationFrames: number;
}> = ({
  mediaSrc,
  isVideo,
  keepVideoAudio,
  isLandscapePhoto,
  isContextMap,
  isFirstScene,
  isLastScene,
  showActBadge,
  actHeadline,
  epocaText,
  locationLabel,
  visualStyle,
  narrativeTone,
  isLong,
  sceneIndex,
  sceneDurationFrames,
}) => {
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();

  const mediaUrl = mediaSrc ? staticFile(mediaSrc) : "";
  const safeDuration = Math.max(2, sceneDurationFrames);
  const isPixel = visualStyle === "retro16" || visualStyle === "pokemon";

  // Stepped 8fps frame quantization for authentic retro16 / pokemon hardware feel
  const camFrame = isPixel ? Math.floor(frame / 3) * 3 : frame;
  const moveVariant = sceneIndex % 4;

  const camScale = isContextMap
    ? interpolate(camFrame, [0, safeDuration], [1.0, 1.08], { extrapolateRight: "clamp" })
    : moveVariant === 1
      ? interpolate(camFrame, [0, safeDuration], [1.11, 1.01], { extrapolateRight: "clamp" })
      : interpolate(camFrame, [0, safeDuration], [1.01, 1.10], { extrapolateRight: "clamp" });

  const panRange = isPixel ? 12 : isContextMap ? 0 : 18;
  const camX =
    moveVariant === 0 || moveVariant === 2
      ? interpolate(camFrame, [0, safeDuration], [-panRange, panRange], { extrapolateRight: "clamp" })
      : interpolate(camFrame, [0, safeDuration], [panRange, -panRange], { extrapolateRight: "clamp" });
  const camY =
    moveVariant < 2
      ? interpolate(camFrame, [0, safeDuration], [-8, 8], { extrapolateRight: "clamp" })
      : interpolate(camFrame, [0, safeDuration], [8, -8], { extrapolateRight: "clamp" });

  const seam = computeSceneSeam(
    frame,
    safeDuration,
    fps,
    isFirstScene,
    isLastScene,
    visualStyle,
    narrativeTone,
  );

  const imgStyle: React.CSSProperties = {
    width: "100%",
    height: "100%",
    objectFit: "cover",
    imageRendering: isPixel ? "pixelated" : undefined,
    scale: `${camScale}`,
    translate: `${camX}px ${camY}px`,
  };

  // Optional understated act/location badge on narrative transitions (auto-hides after 2.7s)
  const badgeEnd = Math.min(safeDuration - 4, Math.round(2.7 * fps));
  const shouldRenderBadge = showActBadge && badgeEnd > 14 && frame <= badgeEnd && !isContextMap;
  const badgeOpacity = shouldRenderBadge
    ? interpolate(
        frame,
        [4, 12, Math.max(13, badgeEnd - 8), Math.max(14, badgeEnd)],
        [0, 1, 1, 0],
        { extrapolateLeft: "clamp", extrapolateRight: "clamp" },
      )
    : 0;
  const badgeSlideX = shouldRenderBadge
    ? interpolate(frame, [4, 14], [-26, 0], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
        easing: Easing.bezier(0.16, 1, 0.3, 1),
      })
    : 0;

  const badgeTitle = (actHeadline || locationLabel || "EXPEDIENTE").toUpperCase().slice(0, 28);
  const badgeSub = (epocaText || locationLabel || "").toUpperCase().slice(0, 30);

  return (
    <AbsoluteFill style={{ backgroundColor: "#040810", overflow: "hidden" }}>
      <AbsoluteFill
        style={{
          opacity: seam.opacity,
          scale: `${seam.scale}`,
          translate: `${seam.tx}px 0px`,
          filter: seam.blurPx > 0.25 && !isVideo ? `blur(${seam.blurPx.toFixed(1)}px)` : undefined,
        }}
      >
        {/* Mode 'real' Parallax Archival Plate for landscape historical Wikipedia photos on 9:16 */}
        {visualStyle === "real" && isLandscapePhoto && !isLong && !isVideo && mediaUrl ? (
          <AbsoluteFill style={{ backgroundColor: "#060B14" }}>
            <Img
              src={mediaUrl}
              style={{
                width: "100%",
                height: "100%",
                objectFit: "cover",
                filter: "blur(20px) brightness(0.36) saturate(0.85)",
                scale: "1.16",
                translate: `${-camX * 0.7}px 0px`,
              }}
            />
            <div
              style={{
                position: "absolute",
                left: Math.round(width * 0.055),
                width: Math.round(width * 0.89),
                top: Math.round(height * 0.33),
                height: Math.round(height * 0.36),
                borderRadius: 10,
                overflow: "hidden",
                border: "2px solid rgba(226, 232, 240, 0.75)",
                boxShadow: "0 24px 56px rgba(0, 0, 0, 0.78)",
                backgroundColor: "#0B111E",
                scale: `${interpolate(camFrame, [0, safeDuration], [0.98, 1.03], { extrapolateRight: "clamp" })}`,
                translate: `${camX * 0.4}px 0px`,
              }}
            >
              <Img
                src={mediaUrl}
                style={{ width: "100%", height: "100%", objectFit: "cover" }}
              />
            </div>
          </AbsoluteFill>
        ) : isVideo && mediaUrl ? (
          <OffthreadVideo
            src={mediaUrl}
            muted={!keepVideoAudio}
            volume={keepVideoAudio ? 0.16 : 0}
            style={{
              width: "100%",
              height: "100%",
              objectFit: "cover",
              imageRendering: isPixel ? "pixelated" : undefined,
            }}
          />
        ) : mediaUrl ? (
          <Img src={mediaUrl} style={imgStyle} />
        ) : null}

        {/* Per-style atmospheric overlays */}
        {visualStyle === "retro16" ? (
          <AbsoluteFill
            style={{
              background:
                "repeating-linear-gradient(0deg, rgba(0,0,0,0.20) 0px, rgba(0,0,0,0.20) 2px, rgba(0,0,0,0) 2px, rgba(0,0,0,0) 5px)",
              boxShadow: "inset 0 0 110px rgba(0,0,0,0.68)",
              pointerEvents: "none",
            }}
          />
        ) : visualStyle === "pokemon" ? (
          <AbsoluteFill
            style={{
              background:
                "linear-gradient(180deg, rgba(8,14,26,0.38) 0%, rgba(8,14,26,0.0) 22%, rgba(8,14,26,0.08) 68%, rgba(8,14,26,0.55) 100%)",
              pointerEvents: "none",
            }}
          />
        ) : (
          <AbsoluteFill
            style={{
              background:
                narrativeTone === "mistico"
                  ? "radial-gradient(circle at 50% 42%, rgba(20,12,38,0.04) 35%, rgba(6,6,18,0.68) 100%)"
                  : "linear-gradient(180deg, rgba(4,10,18,0.58) 0%, rgba(4,10,18,0.05) 28%, rgba(4,10,18,0.08) 70%, rgba(4,10,18,0.68) 100%)",
              pointerEvents: "none",
            }}
          />
        )}

        {/* Mode 'real' subtle archival viewfinder corner marks */}
        {visualStyle === "real" ? (
          <svg
            width={width}
            height={height}
            viewBox={`0 0 ${width} ${height}`}
            style={{ position: "absolute", inset: 0, pointerEvents: "none", opacity: 0.48 }}
          >
            <path d="M 46 86 L 46 52 L 80 52" fill="none" stroke="#E2E8F0" strokeWidth={2.5} />
            <path d={`M ${width - 80} 52 L ${width - 46} 52 L ${width - 46} 86`} fill="none" stroke="#E2E8F0" strokeWidth={2.5} />
            <path d={`M 46 ${height - 86} L 46 ${height - 52} L 80 ${height - 52}`} fill="none" stroke="#E2E8F0" strokeWidth={2.5} />
            <path d={`M ${width - 80} ${height - 52} L ${width - 46} ${height - 52} L ${width - 46} ${height - 86}`} fill="none" stroke="#E2E8F0" strokeWidth={2.5} />
          </svg>
        ) : null}

        {/* Understated Act / Route / Dossier badge on key beats */}
        {shouldRenderBadge ? (
          <div
            style={{
              position: "absolute",
              left: isLong ? 64 : 52,
              top: isLong ? 46 : 64,
              padding: visualStyle === "pokemon" ? "10px 20px" : "9px 18px",
              borderRadius: isPixel ? 4 : 8,
              backgroundColor:
                visualStyle === "pokemon"
                  ? "rgba(248, 250, 252, 0.94)"
                  : "rgba(8, 16, 28, 0.82)",
              border:
                visualStyle === "pokemon"
                  ? "4px solid #1E293B"
                  : `2px solid ${narrativeTone === "mistico" ? "rgba(255,212,71,0.8)" : "rgba(103,232,249,0.75)"}`,
              color: visualStyle === "pokemon" ? "#0F172A" : "#F8FAFC",
              fontFamily: isPixel ? MONO_STACK : FONT_STACK,
              opacity: badgeOpacity,
              translate: `${badgeSlideX}px 0px`,
              boxShadow: "0 8px 24px rgba(0,0,0,0.45)",
              pointerEvents: "none",
            }}
          >
            <div
              style={{
                fontSize: isLong ? 22 : 23,
                fontWeight: 800,
                letterSpacing: "0.05em",
                color:
                  visualStyle === "pokemon"
                    ? "#0F172A"
                    : narrativeTone === "mistico"
                      ? "#FFD447"
                      : "#67E8F9",
              }}
            >
              {visualStyle === "pokemon" ? `▶ ${badgeTitle}` : badgeTitle}
            </div>
            {badgeSub && badgeSub !== badgeTitle && visualStyle !== "pokemon" ? (
              <div
                style={{
                  marginTop: 3,
                  fontSize: 17,
                  fontWeight: 600,
                  color: "#CBD5E1",
                  letterSpacing: "0.06em",
                }}
              >
                {badgeSub}
              </div>
            ) : null}
          </div>
        ) : null}
      </AbsoluteFill>

      {/* Tone-specific seam overlays: optical shutter flash ('tecnico') or twilight mist veil ('mistico') */}
      {seam.flashOpacity > 0.01 ? (
        <AbsoluteFill
          style={{
            backgroundColor: "#E0F2FE",
            opacity: seam.flashOpacity,
            pointerEvents: "none",
          }}
        />
      ) : null}
      {seam.veilOpacity > 0.01 ? (
        <AbsoluteFill
          style={{
            background: "radial-gradient(circle at 50% 50%, rgba(18, 10, 36, 0.72), rgba(4, 4, 12, 0.96))",
            opacity: seam.veilOpacity,
            pointerEvents: "none",
          }}
        />
      ) : null}
    </AbsoluteFill>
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
  readonly visualStyle: VisualStyleProp;
  readonly narrativeTone: "tecnico" | "mistico";
}> = ({ captions, isLong, isFullBleedHook, visualStyle, narrativeTone }) => {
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

  const isAtlas = visualStyle === "atlas";
  const isPokemon = visualStyle === "pokemon";
  const isRetro = visualStyle === "retro16";

  // Dedicated Pokémon GBA RPG Dialogue Box mode!
  if (isPokemon) {
    const bounceY = Math.floor(frame / 8) % 2 === 0 ? 0 : 4;
    return (
      <div
        style={{
          position: "absolute",
          bottom: isLong ? 54 : 310,
          left: isLong ? 140 : 52,
          right: isLong ? 140 : 52,
          padding: "22px 28px 24px",
          backgroundColor: "rgba(15, 23, 42, 0.93)",
          border: "5px solid #F8FAFC",
          outline: "4px solid #38BDF8",
          borderRadius: 8,
          boxShadow: "0 14px 32px rgba(0,0,0,0.75)",
          fontFamily: MONO_STACK,
          fontWeight: 800,
          fontSize: isLong ? 38 : 38,
          lineHeight: 1.26,
          pointerEvents: "none",
        }}
      >
        <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 8 }}>
          {chunkLines.map((lineWordIndices: readonly number[], li: number) => (
            <div key={li} style={{ display: "flex", flexWrap: "nowrap", justifyContent: "center", gap: 12 }}>
              {lineWordIndices.map((wi: number) => {
                const w = chunkWords[wi];
                if (!w) return null;
                const isActive = wi === activeWordIdx;
                return (
                  <span
                    key={wi}
                    style={{
                      color: isActive ? "#FDE047" : "#F8FAFC",
                      textShadow: "3px 3px 0 #020617",
                    }}
                  >
                    {w.text.toUpperCase()}
                  </span>
                );
              })}
            </div>
          ))}
        </div>
        <div
          style={{
            position: "absolute",
            right: 16,
            bottom: 10,
            color: "#FDE047",
            fontSize: 22,
            translate: `0px ${bounceY}px`,
          }}
        >
          ▼
        </div>
      </div>
    );
  }

  // Safe placement: upper third on full-bleed 9:16 (cinematic/real/retro16 or Atlas Scene 1), lower lane under Atlas PiP
  const useUpperThird = !isLong && (!isAtlas || isFullBleedHook);
  const posStyle: React.CSSProperties = isLong
    ? { bottom: 72, left: 120, right: 120 }
    : useUpperThird
      ? { top: 220, left: 72, right: 72 }
      : { bottom: 350, left: 72, right: 72 };

  const activeColor = narrativeTone === "tecnico" && !isAtlas ? "#67E8F9" : "#FFD447";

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
        fontFamily: isRetro ? MONO_STACK : FONT_STACK,
        fontWeight: 900,
        fontSize: isLong ? 46 : useUpperThird ? 48 : 44,
        lineHeight: 1.18,
        letterSpacing: isRetro ? "0.03em" : "0.015em",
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
                  color: isActive ? activeColor : isPast ? "#FFFFFF" : "#E2E8F0",
                  scale: isActive && !isRetro ? "1.06" : "1",
                  textShadow: isRetro
                    ? "4px 4px 0 #000000, -2px -2px 0 #000000"
                    : "0 4px 0 rgba(0,0,0,0.95), 0 -2px 0 rgba(0,0,0,0.95), 3px 0 0 rgba(0,0,0,0.95), -3px 0 0 rgba(0,0,0,0.95), 0 8px 18px rgba(0,0,0,0.85)",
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
  const activeStyle: VisualStyleProp = props.visualStyle || "atlas";
  const activeTone: "tecnico" | "mistico" = props.narrativeTone === "mistico" ? "mistico" : "tecnico";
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

  const midMapScene = scenes.length >= 6 ? scenes[4] : undefined;
  const reZoomStartFrame =
    midMapScene && !midMapScene.isComparisonCard && !midMapScene.isFullBleedHook
      ? Math.max(0, Math.round(midMapScene.startFrame))
      : -1;
  const compFps = Math.max(12, Math.round(props.fps || 24));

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
      {activeStyle === "atlas" ? (
        <Sequence from={0} durationInFrames={contentEndFrame} name="MapaAtlas">
          <AnimatedAtlasMap
            macroMapPlateSrc={props.macroMapPlateSrc || ""}
            mapPlateSrc={props.mapPlateSrc || ""}
            locationLabel={props.locationLabel || ""}
            coordText={props.coordText || ""}
            detailZoom={Math.max(4, Math.round(props.detailZoom || 10))}
            pinXPct={Number.isFinite(props.pinXPct) ? props.pinXPct : 0.5}
            pinYPct={Number.isFinite(props.pinYPct) ? props.pinYPct : 0.24}
            isLong={isLong}
            flyInStartFrame={flyInStartFrame}
            reZoomStartFrame={reZoomStartFrame}
          />
        </Sequence>
      ) : null}

      {scenes.map((scene, arrIdx) => {
        const sceneFrom = Math.max(0, Math.round(scene.startFrame || 0));
        const sceneDur = Math.max(1, Math.round(scene.durationInFrames || 24));
        const isFirstMapBeat = firstMapScene ? scene.index === firstMapScene.index : false;
        const isMidMapBeat = midMapScene ? arrIdx === 4 && reZoomStartFrame > 0 : false;
        const enterDelayFrames = isFirstMapBeat
          ? Math.min(Math.floor(sceneDur * 0.42), Math.round(1.35 * compFps))
          : isMidMapBeat
            ? Math.min(Math.floor(sceneDur * 0.35), Math.round(1.05 * compFps))
            : 0;
        const showActBadge = arrIdx === 1 || arrIdx === 4 || arrIdx === 7;

        return (
          <Sequence
            key={scene.index}
            from={sceneFrom}
            durationInFrames={sceneDur}
            name={`Escena ${scene.index}`}
          >
            {scene.audioSrc ? <Audio src={staticFile(scene.audioSrc)} volume={1.0} /> : null}

            {activeStyle === "atlas" ? (
              scene.isComparisonCard ? (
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
                    enterDelayFrames={enterDelayFrames}
                    narrativeTone={activeTone}
                  />
                  {!scene.isFullBleedHook ? (
                    <ChapterHeader
                      headline={scene.headline || ""}
                      subtitle={scene.subtitle || ""}
                      isLong={isLong}
                    />
                  ) : null}
                </>
              )
            ) : (
              <FullFrameDocumentaryStage
                mediaSrc={scene.mediaSrc || ""}
                isVideo={Boolean(scene.isVideo)}
                keepVideoAudio={Boolean(scene.keepVideoAudio)}
                isLandscapePhoto={Boolean(scene.isLandscapePhoto)}
                isContextMap={Boolean(scene.isContextMap)}
                isFirstScene={arrIdx === 0}
                isLastScene={arrIdx === scenes.length - 1}
                showActBadge={showActBadge}
                actHeadline={scene.headline || ""}
                epocaText={props.epocaText || ""}
                locationLabel={props.locationLabel || ""}
                visualStyle={activeStyle}
                narrativeTone={activeTone}
                isLong={isLong}
                sceneIndex={scene.index}
                sceneDurationFrames={sceneDur}
              />
            )}

            <KineticCaptions
              captions={Array.isArray(scene.captions) ? scene.captions : []}
              isLong={isLong}
              isFullBleedHook={Boolean(scene.isFullBleedHook)}
              visualStyle={activeStyle}
              narrativeTone={activeTone}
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
          <BrandedOutro
            watermarkText={props.watermarkText}
            isLong={isLong}
            narrativeTone={activeTone}
          />
        </Sequence>
      ) : null}

      <WatermarkBadge
        text={props.watermarkText}
        isLong={isLong}
        visualStyle={activeStyle}
      />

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
