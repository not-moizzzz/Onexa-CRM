export const LAYOUT_KEY = "onexa.layout";

export type LayoutConfig = { position: "left" | "right" | "top" | "bottom" };
export const DEFAULT_LAYOUT: LayoutConfig = { position: "left" };

export function applyLayout(layout: LayoutConfig) {
  const root = document.documentElement;
  root.dataset.navPosition = layout.position;
}
