import React from "react";
import {fontStack} from "./fonts";
import {BrandKit} from "./theme";
export const PhraseCaption: React.FC<{text: string; scrimAlpha: number; brand: BrandKit; rtl?: boolean}> = ({text, scrimAlpha, brand, rtl = false}) => (
  <div dir={rtl ? "rtl" : "ltr"} style={{backgroundColor: brand.colors.scrimHex, opacity: scrimAlpha, color: brand.colors.fg, fontFamily: fontStack(brand.fonts, rtl), padding: "12px 24px", borderRadius: 14, maxWidth: 1080 - brand.safeZone.rightRailPx - 64}}>
    {text}
  </div>
);
