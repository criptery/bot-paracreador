import React from "react";
import {
  AbsoluteFill,
  Audio,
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

const REQUIRED_COMPONENTS: Record<string, unknown> = {
  AbsoluteFill,
  Audio,
  Sequence,
  AnimatedAtlasMap,
  ArchivalMediaCard,
  BrandedOutro,
  CoverFlash,
  WatermarkBadge,
  ChapterHeader,
  ComparisonBoard,
  KineticCaptions,
};

export const AtlasDocumentary: React.FC<AtlasDocumentaryProps> = (props) => {
  for (const [name, comp] of Object.entries(REQUIRED_COMPONENTS)) {
    if (!comp) {
      throw new Error(`AtlasDocumentary: componente '${name}' llegó undefined al renderizar`);
    }
  }
  const isLong = props.videoFormat === "long" || props.width > props.height;
  const scenes = Array.isArray(props.scenes) ? props.scenes : [];
  const comparativa = props.comparativa ?? {
    tituloIzq: "EVIDENCIA DOCUMENTADA",
    textoIzq: "Registros históricos y hechos verificables del caso.",
    tituloDer: "INCÓGNITA ABIERTA",
    textoDer: "Elementos clave que siguen alimentando el misterio.",
  };

  // Locate when the Atlas map first becomes visible so the camera fly-in plays right on cue
  const firstMapScene = scenes.find((s) => !s.isFullBleedHook);
  const flyInStartFrame = firstMapScene ? Math.max(0, Math.round(firstMapScene.startFrame)) : Math.max(0, Math.round(props.coverDurationInFrames || 0));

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
      {/* Continuous animated CartoVerso 3D relief map bed underneath non-hook Atlas scenes */}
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

      {/* Scene timeline: narration audio + full-bleed hook or animated Atlas PiP card / comparison + kinetic captions */}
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
