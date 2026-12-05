import { createContext, useContext } from "react";

export interface Toast {
  id: number;
  kind: "error" | "info";
  text: string;
}

export interface ToastApi {
  notify: (kind: Toast["kind"], text: string) => void;
}

export const ToastContext = createContext<ToastApi>({ notify: () => undefined });

export function useToasts(): ToastApi {
  return useContext(ToastContext);
}
