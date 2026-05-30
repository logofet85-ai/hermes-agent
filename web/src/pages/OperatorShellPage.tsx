/**
 * Standalone operator shell for /cockpit.
 *
 * This route is intentionally isolated from the standard Hermes dashboard
 * frame. The full-screen base layer is the agreed black-hole shell drawing
 * (served from /cockpit/black-hole-shell-agreed-retina-4x.jpg — the 4x retina
 * enhancement of the original composition), cover-centered to preserve its
 * original composition. The only moving Stepan accent is a masked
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
 *
 * Over the scene (but outside the zoom wrapper, so it stays anchored to the
 * black-hole center regardless of zoom) sits a single decorative orbit layer:
 * four small glow sigils — Советник, Штурман, Кадр, Атлас — evenly spaced on one
 * shared circular orbit that rotates clockwise around the black-hole center,
 * synchronized with the aura via the shared `--cockpit-orbit-duration` CSS var.
 * The sigils are inert decoration (aria-hidden, pointer-events: none): no cards,
 * buttons, menus, panels, or controls. Each node counter-rotates so its label
 * stays upright/horizontal, and `prefers-reduced-motion: reduce` freezes the
 * whole orbit (and aura) into a static, evenly-distributed fallback.
 */

import { useEffect, useRef, useState, type CSSProperties } from "react";

// Inert data for the four decorative orbiting nodes. This is deliberately a
// plain const array — not fetched, not a session/runtime/plugin surface — so the
// isolated cockpit shell stays free of the standard Hermes data layer. Angles are
// evenly distributed (0/90/180/270) around the shared orbit; the per-node colour
// palette lives entirely in CSS (see `.cockpit-node-*` classes in index.css).
const ORBIT_AGENTS = [
  { id: "sovetnik", label: "Советник", angle: 0, colorClass: "cockpit-node-sovetnik" },
  { id: "shturman", label: "Штурман", angle: 90, colorClass: "cockpit-node-shturman" },
  { id: "kadr", label: "Кадр", angle: 180, colorClass: "cockpit-node-kadr" },
  { id: "atlas", label: "Атлас", angle: 270, colorClass: "cockpit-node-atlas" },
] as const;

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

// The rendered scene always loads the reviewed 4x retina enhancement asset
// (~5120x3260) committed at web/public/cockpit/black-hole-shell-agreed-retina-4x.jpg.
// It is loaded directly so the CSS `transform: scale()` zoom stays crisp. We
// deliberately do NOT use srcSet/sizes here: this shell zooms the scene via a
// CSS `transform: scale()`, which the browser's srcSet candidate selection does
// not account for, so on standard-density displays it would pick a smaller
// candidate and look soft when zoomed in. Pinning `src` to the 4x asset
// guarantees the high-resolution image regardless of viewport, density, or zoom.
//
// Documented reference/fallback — the original 1280x815 base shares the exact
// same composition and lives at:
//   `${shellBasePath()}/cockpit/black-hole-shell-agreed.jpg`
const AGREED_SHELL_IMAGE_RETINA_4X = `${shellBasePath()}/cockpit/black-hole-shell-agreed-retina-4x.jpg`;

// Very subtle colour enrichment on top of the baked-in enhancement — light
// enough to avoid seams or a garish look while keeping zoom-in vivid.
const SHELL_COLOR_FILTER = "saturate(1.05) contrast(1.02)";

// Safe zoom bounds so the agreed composition can never break infinitely.
const MIN_SCALE = 0.72;
const MAX_SCALE = 1.9;
// Per-step multiplier — wheel notches and key presses share the same feel.
const ZOOM_STEP = 1.08;

function clampScale(value: number): number {
  return Math.min(MAX_SCALE, Math.max(MIN_SCALE, value));
}

function AuraRingLayer() {
  // No inline `filter` here on purpose: `.cockpit-aura-spin` already carries the
  // aura's own glow filter (`saturate(1.12) brightness(1.08)`). An inline filter
  // would replace — not compose with — that class filter, wiping the brightness
  // boost and dulling the aura glow. The base-image enrichment (SHELL_COLOR_FILTER)
  // is applied to the base layer only; the aura keeps its dedicated CSS glow.
  return (
    <img
      className="cockpit-aura-spin pointer-events-none absolute inset-0 h-full w-full select-none object-cover object-center"
      src={AGREED_SHELL_IMAGE_RETINA_4X}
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
          src={AGREED_SHELL_IMAGE_RETINA_4X}
          style={{ filter: SHELL_COLOR_FILTER }}
          alt=""
          aria-hidden="true"
          draggable={false}
        />
        <AuraRingLayer />
      </div>
      {/*
        Decorative orbit layer. Kept OUTSIDE `.cockpit-scene` so it stays anchored
        to the black-hole center (50% 48%) at any zoom level and never covers or
        demotes the core. Purely presentational: aria-hidden + pointer-events:none.
        The rotor spins clockwise on the shared `--cockpit-orbit-duration`; each
        node's inner content counter-rotates so the label stays horizontal.

        `translate="no"` + the `notranslate` class opt the whole orbit out of
        browser auto-translation (Google Translate). Without it, the short
        Cyrillic labels (e.g. «Кадр», «Атлас») get silently rewritten into
        garbled translations like «райский вид» / «Ат эйн» in the rendered DOM —
        which is what actually made them unreadable, not the typography.
      */}
      <div
        className="cockpit-orbit-layer notranslate pointer-events-none select-none"
        aria-hidden="true"
        translate="no"
      >
        <div className="cockpit-orbit-ring" />
        <div className="cockpit-orbit-rotor">
          {ORBIT_AGENTS.map((agent) => (
            <div
              key={agent.id}
              className={`cockpit-orbit-node ${agent.colorClass}`}
              style={{ "--cockpit-node-angle": `${agent.angle}deg` } as CSSProperties}
            >
              <div className="cockpit-orbit-node-counter">
                <div className="cockpit-orbit-node-content">
                  <span className="cockpit-node-sigil" />
                  <span className="cockpit-node-label">{agent.label}</span>
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>
    </main>
  );
}
