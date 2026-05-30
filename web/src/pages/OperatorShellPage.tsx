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
 */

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
  return (
    <main
      className="relative isolate h-dvh max-h-dvh w-dvw overflow-hidden bg-black text-yellow-100"
      aria-label="Standalone visual shell"
    >
      <img
        className="absolute inset-0 h-full w-full select-none object-cover object-center"
        src={AGREED_SHELL_IMAGE}
        alt=""
        aria-hidden="true"
        draggable={false}
      />
      <AuraRingLayer />
    </main>
  );
}
