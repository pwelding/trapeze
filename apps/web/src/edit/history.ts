/**
 * Undo/redo as a list of document versions. Every edit is applied by the server straight
 * away and produces a new version, so undo is just stepping back to an earlier file, and
 * object ids from inspect always belong to the version on screen.
 */
import type { InspectResult } from "./types";

export const MAX_VERSIONS = 30;

export interface Version {
  blob: Blob;
  info: InspectResult;
  label: string;
  warnings: string[];
}

export interface History {
  versions: Version[];
  index: number;
}

export const emptyHistory: History = { versions: [], index: -1 };

export function current(h: History): Version | null {
  return h.index >= 0 ? h.versions[h.index] : null;
}

/** Add a version after the current one, dropping any redo steps and the oldest beyond the cap. */
export function push(h: History, v: Version): History {
  const kept = h.versions.slice(0, h.index + 1);
  kept.push(v);
  const overflow = Math.max(0, kept.length - MAX_VERSIONS);
  return { versions: kept.slice(overflow), index: kept.length - 1 - overflow };
}

export const canUndo = (h: History) => h.index > 0;
export const canRedo = (h: History) => h.index < h.versions.length - 1;

export function undo(h: History): History {
  return canUndo(h) ? { ...h, index: h.index - 1 } : h;
}

export function redo(h: History): History {
  return canRedo(h) ? { ...h, index: h.index + 1 } : h;
}

/** Label of the step undo would revert, or redo would reapply. */
export function undoLabel(h: History): string | null {
  return canUndo(h) ? h.versions[h.index].label : null;
}

export function redoLabel(h: History): string | null {
  return canRedo(h) ? h.versions[h.index + 1].label : null;
}
