/**
 * Standalone operator shell for /cockpit.
 *
 * This route is intentionally isolated from the standard Hermes dashboard
 * frame. The full-screen base layer is the agreed black-hole shell drawing
 * (served from /cockpit/black-hole-shell-agreed.jpg), cover-centered to
 * preserve its original composition. The only moving Stepan accent is a masked
 * duplicate of the existing black-hole aura, rotated slowly clockwise. No extra
 * drawn/dashed rings, grid, panels, cards, status widgets,
 * controls, data fetching, plugin slots, runtime metadata, secrets,
 * restart/update actions, or Hermes navigation chrome belong here.
 *
 * The scene (base image + aura) can be zoomed in/out together with the mouse
 * wheel or arrow keys. Zoom only scales the existing scene wrapper — it adds no
 * visible controls, panels, or chrome.
 *
 * Behind the scaled scene sits a static, full-viewport procedural starfield
 * (pure CSS — see `.cockpit-starfield`). It never scales, so zooming the
 * foreground out can never uncover empty black viewport edges — every edge stays
 * filled with dense stars over a faint nebula tint. The scaled scene itself is
 * softly feathered at its bounds (see `.cockpit-scene`) so the foreground image
 * blends into that backing instead of exposing a hard rectangular edge.
 */

import { useEffect, useRef, useState } from "react";

// Local base-path reader so the asset URL respects a reverse-proxy prefix
// (window.__HERMES_BASE_PATH__) without importing the full api module — which
// would pull the plugin/runtime surface into this deliberately isolated shell.
function shellBasePath(): string {
  if (typeof window === "undefined") return "";
  const raw = window.__HERMES_BASE_PATH__ ?? "";
  if (!raw) return "";
  const withLead = raw.startsWith("/") ? raw : `/${raw}`;
  return withLead.replace(/\/+$/, "");
}

const AGREED_SHELL_IMAGE = `${shellBasePath()}/cockpit/black-hole-shell-agreed.jpg`;

// Safe zoom bounds so the agreed composition can never break infinitely.
const MIN_SCALE = 0.72;
const MAX_SCALE = 1.9;
// Per-step multiplier — wheel notches and key presses share the same feel.
const ZOOM_STEP = 1.08;

function clampScale(value: number): number {
  return Math.min(MAX_SCALE, Math.max(MIN_SCALE, value));
}

function AuraRingLayer() {
  return (
    <img
      className="cockpit-aura-spin pointer-events-none absolute inset-0 h-full w-full select-none object-cover object-center"
      src={AGREED_SHELL_IMAGE}
      alt=""
      aria-hidden="true"
      draggable={false}
    />
  );
}

export default function OperatorShellPage() {
  const [scale, setScale] = useState(1);
  const mainRef = useRef<HTMLElement>(null);

  useEffect(() => {
    const node = mainRef.current;
    if (!node) return;

    // Wheel up (deltaY < 0) zooms in, wheel down zooms out. The listener is
    // non-passive so it can stop the full-screen route from page-scrolling.
    const handleWheel = (event: WheelEvent) => {
      event.preventDefault();
      const direction = event.deltaY < 0 ? 1 : -1;
      setScale((current) =>
        clampScale(current * ZOOM_STEP ** direction),
      );
    };

    const handleKeyDown = (event: KeyboardEvent) => {
      let direction = 0;
      if (event.key === "ArrowUp" || event.key === "ArrowRight") direction = 1;
      else if (event.key === "ArrowDown" || event.key === "ArrowLeft") direction = -1;
      if (direction === 0) return;
      event.preventDefault();
      setScale((current) => clampScale(current * ZOOM_STEP ** direction));
    };

    node.addEventListener("wheel", handleWheel, { passive: false });
    node.addEventListener("keydown", handleKeyDown);
    // Focus so arrow keys reach the shell immediately, without visible chrome.
    node.focus({ preventScroll: true });

    return () => {
      node.removeEventListener("wheel", handleWheel);
      node.removeEventListener("keydown", handleKeyDown);
    };
  }, []);

  return (
    <main
      ref={mainRef}
      tabIndex={-1}
      className="relative isolate h-dvh max-h-dvh w-dvw overflow-hidden bg-black text-yellow-100 outline-none"
      aria-label="Standalone visual shell — zoom with the mouse wheel or arrow keys"
    >
      <div
        className="cockpit-starfield pointer-events-none absolute inset-0 select-none"
        aria-hidden="true"
      />
      <div
        className="cockpit-scene absolute inset-0 origin-center"
        style={{ transform: `scale(${scale})` }}
      >
        <img
          className="absolute inset-0 h-full w-full select-none object-cover object-center"
          src={AGREED_SHELL_IMAGE}
          alt=""
          aria-hidden="true"
          draggable={false}
        />
        <AuraRingLayer />
      </div>
    </main>
  );
}
