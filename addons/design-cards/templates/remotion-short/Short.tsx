import React from "react";
import {AbsoluteFill} from "remotion";
import {AvatarSlot} from "./AvatarSlot";
import {EndCard} from "./EndCard";
import {PhraseCaption} from "./PhraseCaption";
import {BrandKit, DEFAULT_BRAND_KIT} from "./theme";
export const Short: React.FC<{brand?: BrandKit; caption?: string; scrimAlpha?: number; avatarSrc?: string}> = ({
  brand = DEFAULT_BRAND_KIT, caption = "", scrimAlpha = 0.85, avatarSrc = ""
}) => (
  <AbsoluteFill style={{background: brand.colors.bg, paddingTop: brand.safeZone.yMin, paddingRight: brand.safeZone.rightRailPx}}>
    {avatarSrc ? <AvatarSlot src={avatarSrc} /> : null}
    <PhraseCaption text={caption} scrimAlpha={scrimAlpha} brand={brand} />
    <EndCard cta="Follow" brand={brand} />
  </AbsoluteFill>
);
