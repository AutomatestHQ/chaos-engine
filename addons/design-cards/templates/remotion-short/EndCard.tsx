import React from "react";
import {BrandKit} from "./theme";
export const EndCard: React.FC<{cta: string; brand: BrandKit}> = ({cta, brand}) => (
  <div style={{background: brand.colors.bg, color: brand.colors.fg, padding: 32}}>{cta}</div>
);
