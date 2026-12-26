export interface BrandKit {
  colors: {bg: string; fg: string; accent: string; scrimHex: string};
  fonts: {latin: string; arabic: string};
  safeZone: {yMin: number; yMax: number; rightRailPx: number};
}
export const DEFAULT_BRAND_KIT: BrandKit = {
  colors: {bg: "oklch(0.14 0.02 250)", fg: "#FFFFFF", accent: "oklch(0.75 0.18 145)", scrimHex: "#090B10"},
  fonts: {latin: "Inter", arabic: "IBM Plex Sans Arabic"},
  safeZone: {yMin: 168, yMax: 1330, rightRailPx: 140},
};
