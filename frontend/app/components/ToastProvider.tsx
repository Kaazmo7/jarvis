"use client";

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

type ToastKind = "success" | "error" | "info";
// Milestone BE — an optional action button (e.g. delete undo); action toasts
// linger 6s instead of 4s.
type ToastAction = { label: string; onClick: () => void };
type Toast = { id: number; message: string; kind: ToastKind; action?: ToastAction };
type ToastContextValue = { toast: (message: string, kind?: ToastKind, action?: ToastAction) => void };

const ToastContext = createContext<ToastContextValue | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const toast = useCallback((message: string, kind: ToastKind = "info", action?: ToastAction) => {
    const id = Date.now() + Math.random();
    setToasts((current) => [...current, { id, message, kind, action }]);
    window.setTimeout(
      () => setToasts((current) => current.filter((item) => item.id !== id)),
      action ? 6000 : 4000
    );
  }, []);
  const value = useMemo(() => ({ toast }), [toast]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-[80] flex w-[min(22rem,calc(100vw-2rem))] flex-col gap-2" aria-live="polite" aria-atomic="false">
        {toasts.map((item) => (
          <div
            key={item.id}
            role={item.kind === "error" ? "alert" : "status"}
            className={`pointer-events-auto flex items-center gap-3 rounded-xl border px-4 py-3 text-sm shadow-2xl ${
              item.kind === "error" ? "border-red-800/60 bg-red-950 text-red-100" :
              item.kind === "success" ? "border-emerald-800/60 bg-emerald-950 text-emerald-100" :
              "border-line bg-zinc-900 text-zinc-100"
            }`}
          >
            <span className="flex-1">{item.message}</span>
            {item.action && (
              <button
                type="button"
                onClick={() => {
                  item.action?.onClick();
                  setToasts((current) => current.filter((t) => t.id !== item.id));
                }}
                className="shrink-0 rounded-md px-2 py-1 text-xs font-semibold uppercase tracking-wide underline-offset-2 hover:underline"
              >
                {item.action.label}
              </button>
            )}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  const value = useContext(ToastContext);
  if (!value) throw new Error("useToast must be used inside ToastProvider");
  return value;
}
