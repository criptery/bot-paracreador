export type WordTimingProp = {
  readonly text: string;
  readonly startSec: number;
  readonly endSec: number;
};

export type CaptionChunkProp = {
  readonly startSec: number;
  readonly endSec: number;
  readonly words: readonly WordTimingProp[];
  readonly lines: readonly (readonly number[])[];
};

export type ComparativaProp = {
  readonly tituloIzq: string;
  readonly textoIzq: string;
  readonly tituloDer: string;
  readonly textoDer: string;
};

export type VisualStyleProp = "atlas" | "cinematic" | "real" | "retro16" | "pokemon";

export type CountryMapProp = {
  readonly countryName: string;
  readonly locationLabel: string;
  readonly coordText: string;
  readonly epocaText: string;
  readonly pinX: number;
  readonly pinY: number;
  readonly borderSvgPaths: readonly string[];
  readonly arrowStartX: number;
  readonly arrowStartY: number;
  readonly arrowCtrlX: number;
  readonly arrowCtrlY: number;
};

export type AtlasSceneProp = {
  readonly index: number;
  readonly startFrame: number;
  readonly durationInFrames: number;
  readonly headline: string;
  readonly subtitle: string;
  readonly audioSrc: string;
  readonly mediaSrc: string;
  readonly secondaryMediaSrc?: string;
  readonly isVideo: boolean;
  readonly keepVideoAudio: boolean;
  readonly isFullBleedHook: boolean;
  readonly isComparisonCard: boolean;
  readonly isLandscapePhoto?: boolean;
  readonly isContextMap?: boolean;
  readonly countryMap?: CountryMapProp;
  readonly captions: readonly CaptionChunkProp[];
};

export type AtlasDocumentaryProps = {
  readonly width: number;
  readonly height: number;
  readonly fps: number;
  readonly totalDurationInFrames: number;
  readonly videoFormat: "short" | "long";
  readonly visualStyle?: VisualStyleProp;
  readonly narrativeTone: "tecnico" | "mistico";
  readonly watermarkText: string;
  readonly title: string;
  readonly locationLabel: string;
  readonly epocaText?: string;
  readonly coordText: string;
  readonly macroMapPlateSrc?: string;
  readonly mapPlateSrc: string;
  readonly macroZoom?: number;
  readonly detailZoom?: number;
  readonly pinXPct: number;
  readonly pinYPct: number;
  readonly coverImageSrc: string;
  readonly coverDurationInFrames: number;
  readonly outroDurationInFrames: number;
  readonly bgMusicSrc: string;
  readonly comparativa: ComparativaProp;
  readonly scenes: readonly AtlasSceneProp[];
};
