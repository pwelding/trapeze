export type WorkspaceId = "create" | "convert" | "edit";

export interface Workspace {
  id: WorkspaceId;
  label: string;
  blurb: string;
}

export const WORKSPACES: readonly Workspace[] = [
  { id: "create", label: "Create", blurb: "Start a new PDF from blank pages, text or images." },
  { id: "convert", label: "Convert", blurb: "Turn office documents into PDF." },
  { id: "edit", label: "Edit", blurb: "Arrange pages, annotate and change content." },
];
