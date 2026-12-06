import type { OpenFont } from "./types";

export type Tool = "select" | "text" | "image" | "rect" | "ellipse" | "line" | "highlight" | "note";

export const TOOLS: { id: Tool; label: string; key: string; hint: string }[] = [
  { id: "select", label: "Select", key: "v", hint: "Pick text or objects to edit, move or delete" },
  { id: "text", label: "Text", key: "t", hint: "Click where the text should start" },
  { id: "image", label: "Image", key: "i", hint: "Click or drag where the image goes" },
  { id: "rect", label: "Box", key: "r", hint: "Drag to draw a rectangle" },
  { id: "ellipse", label: "Oval", key: "o", hint: "Drag to draw an ellipse" },
  { id: "line", label: "Line", key: "l", hint: "Drag from start to end" },
  { id: "highlight", label: "Marker", key: "m", hint: "Drag across text to highlight it" },
  { id: "note", label: "Note", key: "n", hint: "Click where the note icon goes" },
];

export interface ToolSettings {
  font: OpenFont;
  size: number;
  color: string;
  stroke: string;
  fill: string;
  noFill: boolean;
  lineWidth: number;
  marker: string;
}

export const DEFAULT_SETTINGS: ToolSettings = {
  font: "Noto Sans",
  size: 14,
  color: "#1d2433",
  stroke: "#1d2433",
  fill: "#f2d35b",
  noFill: true,
  lineWidth: 2,
  marker: "#ffe14d",
};

export type Selection = { kind: "run" | "image" | "object"; id: string } | null;
