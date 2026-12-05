export type PageSizeName = "A4" | "Letter" | "Legal" | "custom";

export interface PageSizeValue {
  page_size: PageSizeName;
  orientation: "portrait" | "landscape";
  width_mm: number;
  height_mm: number;
}

export const DEFAULT_PAGE: PageSizeValue = {
  page_size: "A4",
  orientation: "portrait",
  width_mm: 210,
  height_mm: 297,
};

/** Request fields for the API; custom dimensions are sent only for custom sizes. */
export function pageFields(v: PageSizeValue): Record<string, unknown> {
  const base = { page_size: v.page_size, orientation: v.orientation };
  return v.page_size === "custom" ? { ...base, width_mm: v.width_mm, height_mm: v.height_mm } : base;
}

