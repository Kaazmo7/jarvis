"use client";

import { useEffect, useRef, type CSSProperties, type ReactNode } from "react";
import { FOCUSABLE_SELECTOR, trapTabTarget } from "@/lib/overlay";

// Milestone BD — the one accessible dialog/drawer primitive. Every modal
// surface (Activity/Scheduled drawers, the mobile sidebar, the help modal)
// renders through it and gets the same behavior: a named dialog, initial
// focus, a Tab trap, Escape to close, focus returned to the opener, and the
// body scroll locked while open. Visuals stay per-surface via class props.
type Props = {
  open: boolean;
  onClose: () => void;
  // Exactly one of these names the dialog.
  label?: string;
  labelledBy?: string;
  backdropLabel: string;
  className?: string; // extra classes on the fixed container (e.g. centering)
  backdropClassName?: string;
  panelClassName?: string;
  panelStyle?: CSSProperties; // computed positioning (e.g. anchoring a menu to its button)
  zClassName?: string;
  children: ReactNode;
};

export default function Overlay({
  open,
  onClose,
  label,
  labelledBy,
  backdropLabel,
  className = "",
  backdropClassName = "bg-black/55",
  panelClassName = "",
  panelStyle,
  zClassName = "z-50",
  children,
}: Props) {
  const panelRef = useRef<HTMLDivElement>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!open) return;
    returnFocusRef.current = document.activeElement as HTMLElement;
    panelRef.current?.querySelector<HTMLElement>(FOCUSABLE_SELECTOR)?.focus();
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        // Close this surface only — stopPropagation keeps the chat page's
        // global Esc (stream interrupt) from firing underneath, the same
        // precedence rule the slash menu established.
        event.preventDefault();
        event.stopPropagation();
        onClose();
        return;
      }
      if (event.key !== "Tab" || !panelRef.current) return;
      const focusables = [
        ...panelRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
      ].filter((el) => !el.hasAttribute("disabled"));
      const target = trapTabTarget(focusables, document.activeElement, event.shiftKey);
      if (target) {
        event.preventDefault();
        target.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = previousOverflow;
      returnFocusRef.current?.focus();
    };
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className={`fixed inset-0 ${zClassName} ${className}`}>
      <button
        type="button"
        aria-label={backdropLabel}
        onClick={onClose}
        className={`absolute inset-0 h-full w-full ${backdropClassName}`}
      />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        aria-labelledby={labelledBy}
        className={panelClassName}
        style={panelStyle}
      >
        {children}
      </div>
    </div>
  );
}
