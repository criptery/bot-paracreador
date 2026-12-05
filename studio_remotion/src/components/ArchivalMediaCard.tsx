import React from "react";
import { Video } from "@remotion/media";
import {
  AbsoluteFill,
  Img,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

type Props = {
  readonly mediaSrc: string;
  readonly isVideo: boolean;
  readonly keepVideoAudio: boolean;
  readonly isFullBleedHook: boolean;
  readonly isLong: boolean;
  readonly sceneIndex: number;
  readonly sceneDurationFrames: number;
};

export const ArchivalMediaCard: React.FC<Props> = ({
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

  // Smooth subtle internal Ken Burns drift for still images (alternate direction per scene)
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
          <Video
            src={mediaUrl}
            loop
            muted={!keepVideoAudio}
            volume={keepVideoAudio ? 0.16 : 0}
            objectFit="cover"
            onError={() => "fallback"}
            style={{ width: "100%", height: "100%" }}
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
        {/* Subtle cinematic top/bottom dark gradient so upper-third subtitles pop cleanly */}
        <AbsoluteFill
          style={{
            background:
              "linear-gradient(180deg, rgba(4,10,18,0.62) 0%, rgba(4,10,18,0.08) 32%, rgba(4,10,18,0.12) 72%, rgba(4,10,18,0.68) 100%)",
          }}
        />
      </AbsoluteFill>
    );
  }

  // CartoVerso spring-physics gold-bordered PiP archival card (edge-to-edge photo, zero bottom caption bar)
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
        <Video
          src={mediaUrl}
          loop
          muted={!keepVideoAudio}
          volume={keepVideoAudio ? 0.16 : 0}
          objectFit="cover"
          onError={() => "fallback"}
          style={{ width: "100%", height: "100%" }}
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
