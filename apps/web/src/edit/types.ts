/** Shapes of the edit API (see README "Edit operations"). Coordinates are PDF points. */

export type BBox = [number, number, number, number];

export interface TextRun {
  id: string;
  text: string;
  bbox: BBox;
  font: string;
  font_embedded: boolean;
  size: number;
  color: string;
}

export interface ImageObject {
  id: string;
  bbox: BBox;
  pixel_width: number;
  pixel_height: number;
}

export interface OtherObject {
  id: string;
  type: "path" | "form" | "shading" | "other";
  bbox: BBox;
}

export interface Annotation {
  subtype: string;
  rect: BBox;
  contents?: string;
  uri?: string;
}

export interface PageInfo {
  number: number;
  width: number;
  height: number;
  mediabox: BBox;
  rotation: number;
  annotations: Annotation[];
  text_runs: TextRun[];
  images: ImageObject[];
  other_objects: OtherObject[];
}

export interface InspectResult {
  page_count: number;
  encryption: { encrypted: boolean; opened_with?: "user" | "owner" };
  editable: boolean;
  metadata: Partial<Record<"title" | "author" | "subject" | "keywords" | "creator" | "producer", string>>;
  bookmarks: number;
  form_fields: { name: string; type: string; value: string | null; page: number | null }[];
  pages: PageInfo[];
  warnings: string[];
}

export const OPEN_FONTS = [
  "Noto Sans",
  "Noto Serif",
  "Liberation Sans",
  "Liberation Serif",
  "Liberation Mono",
] as const;
export type OpenFont = (typeof OPEN_FONTS)[number];

export const PERMISSIONS = [
  "print",
  "print_high_quality",
  "modify",
  "copy",
  "annotate",
  "fill_forms",
  "accessibility",
  "assemble",
] as const;
export type Permission = (typeof PERMISSIONS)[number];

export type Operation =
  | { op: "rotate_pages"; pages: number[]; degrees: 90 | 180 | 270 }
  | { op: "delete_pages"; pages: number[] }
  | { op: "reorder_pages"; order: number[] }
  | { op: "insert_pages"; at: number; source: "blank" | number; pages?: number[] }
  | { op: "extract_pages"; pages: number[] }
  | { op: "merge"; files: number[]; order?: number[] }
  | { op: "split"; ranges: string[] }
  | {
      op: "add_text";
      page: number;
      x: number;
      y: number;
      text: string;
      font?: OpenFont;
      size?: number;
      color?: string;
      rotation?: number;
    }
  | { op: "add_image"; page: number; x: number; y: number; width: number; height: number; image: number }
  | {
      op: "add_shape";
      page: number;
      kind: "rect" | "ellipse" | "line";
      x: number;
      y: number;
      w: number;
      h: number;
      stroke?: string | null;
      fill?: string | null;
      width?: number;
    }
  | { op: "add_highlight"; page: number; quads: number[][]; color?: string }
  | { op: "add_note"; page: number; x: number; y: number; text: string }
  | { op: "replace_text"; page: number; object_id: string; new_text: string; font?: OpenFont; size?: number }
  | { op: "delete_object"; page: number; object_id: string }
  | { op: "move_object"; page: number; object_id: string; dx: number; dy: number }
  | { op: "set_metadata"; title?: string; author?: string; subject?: string; keywords?: string }
  | { op: "watermark"; text: string; opacity?: number; rotation?: number; pages?: number[] }
  | { op: "set_password"; user?: string; owner?: string; permissions?: Permission[] };
