import React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import type { CaptionChunkProp, WordTimingProp } from "../types";

type Props = {
  readonly captions: readonly CaptionChunkProp[];
  readonly isLong: boolean;
  readonly isFullBleedHook: boolean;
};

export const KineticCaptions: React.FC<Props> = ({ captions, isLong, isFullBleedHook }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const nowSec = frame / fps;

  const safeCaptions: readonly CaptionChunkProp[] = Array.isArray(captions) ? captions : [];

  // Find active comfortable phrase chunk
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

  // Locate active word index inside the stable 2-line phrase
  let activeWordIdx = 0;
  for (let i = 0; i < chunkWords.length; i++) {
    if (nowSec >= chunkWords[i].startSec) {
      activeWordIdx = i;
    }
  }

  // Safe placement: upper third on full-bleed 9:16 hook, dedicated lower-middle lane below Atlas PiP card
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
        fontFamily: "'DejaVu Sans', 'Segoe UI', system-ui, sans-serif",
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
