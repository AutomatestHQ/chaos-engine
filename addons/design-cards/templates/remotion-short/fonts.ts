export function fontStack(brandFonts: {latin: string; arabic: string}, isRtl: boolean): string {
  return isRtl ? `"${brandFonts.arabic}", "${brandFonts.latin}", sans-serif` : `"${brandFonts.latin}", "${brandFonts.arabic}", sans-serif`;
}
