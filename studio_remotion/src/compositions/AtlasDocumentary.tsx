import React from "react";
import { Audio } from "@remotion/media";
import {
  AbsoluteFill,
  Sequence,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { AnimatedAtlasMap } from "../components/AnimatedAtlasMap";
import { ArchivalMediaCard } from "../components/ArchivalMediaCard";
import { BrandedOutro, CoverFlash, WatermarkBadge } from "../components/BrandChrome";
import { ChapterHeader } from "../components/ChapterHeader";
import { ComparisonBoard } from "../components/ComparisonBoard";
import { KineticCaptions } from "../components/KineticCaptions";
import type { AtlasDocumentaryProps } from "../types";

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

  // Locate when the Atlas map first becomes visible so the camera fly-in plays right on cue
  const firstMapScene = props.scenes.find((s) => !s.isFullBleedHook);
  const flyInStartFrame = firstMapScene ? firstMapScene.startFrame : props.coverDurationInFrames;

  const lastScene = props.scenes[props.scenes.length - 1];
  const contentEndFrame = Math.max(
    1,
    lastScene
      ? lastScene.startFrame + lastScene.durationInFrames
      : props.totalDurationInFrames - props.outroDurationInFrames,
  );

  return (
    <AbsoluteFill style={{ backgroundColor: "#040A12" }}>
      {/* Continuous animated CartoVerso 3D relief map bed underneath non-hook Atlas scenes */}
      <Sequence from={0} durationInFrames={contentEndFrame} name="MapaAtlas">
        <AnimatedAtlasMap
          mapPlateSrc={props.mapPlateSrc}
          locationLabel={props.locationLabel}
          coordText={props.coordText}
          pinXPct={props.pinXPct}
          pinYPct={props.pinYPct}
          isLong={isLong}
          flyInStartFrame={flyInStartFrame}
        />
      </Sequence>

      {/* Scene timeline: narration audio + full-bleed hook or animated Atlas PiP card / comparison + kinetic captions */}
      {props.scenes.map((scene) => (
        <Sequence
          key={scene.index}
          from={scene.startFrame}
          durationInFrames={scene.durationInFrames}
          name={`Escena ${scene.index}`}
        >
          {scene.audioSrc ? <Audio src={staticFile(scene.audioSrc)} volume={1.0} /> : null}

          {scene.isComparisonCard ? (
            <>
              <ComparisonBoard comparativa={props.comparativa} isLong={isLong} />
              <ChapterHeader
                headline={scene.headline || props.locationLabel || "BALANCE DEL CASO"}
                subtitle="¿Evidencia o misterio abierto?"
                isLong={isLong}
              />
            </>
          ) : (
            <>
              <ArchivalMediaCard
                mediaSrc={scene.mediaSrc}
                isVideo={scene.isVideo}
                keepVideoAudio={scene.keepVideoAudio}
                isFullBleedHook={scene.isFullBleedHook}
                isLong={isLong}
                sceneIndex={scene.index}
                sceneDurationFrames={scene.durationInFrames}
              />
              {!scene.isFullBleedHook ? (
                <ChapterHeader
                  headline={scene.headline}
                  subtitle={scene.subtitle}
                  isLong={isLong}
                />
              ) : null}
            </>
          )}

          <KineticCaptions
            captions={scene.captions}
            isLong={isLong}
            isFullBleedHook={scene.isFullBleedHook}
          />
        </Sequence>
      ))}

      {/* Subtle ambient background music with smooth fade-out */}
      {props.bgMusicSrc ? (
        <BackgroundMusic
          src={props.bgMusicSrc}
          totalDurationInFrames={props.totalDurationInFrames}
        />
      ) : null}

      {/* Branded 2.0s outro */}
      {props.outroDurationInFrames > 0 ? (
        <Sequence
          from={contentEndFrame}
          durationInFrames={props.outroDurationInFrames}
          name="Outro"
        >
          <BrandedOutro watermarkText={props.watermarkText} isLong={isLong} />
        </Sequence>
      ) : null}

      {/* Persistent watermark badge */}
      <WatermarkBadge text={props.watermarkText} isLong={isLong} />

      {/* Frame 0 viral cover flash (0.25s on Shorts) */}
      {props.coverDurationInFrames > 0 && props.coverImageSrc ? (
        <Sequence from={0} durationInFrames={props.coverDurationInFrames} name="CoverFlash">
          <CoverFlash coverImageSrc={props.coverImageSrc} />
        </Sequence>
      ) : null}
    </AbsoluteFill>
  );
};
