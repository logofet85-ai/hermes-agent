import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import "./index.css";
import { exposePluginSDK } from "./plugins";
import RootApp from "./RootApp";
import { HERMES_BASE_PATH } from "./lib/api";

// Expose the plugin SDK before rendering so plugins loaded via <script>
// can access React, components, etc. immediately. The standalone /cockpit
// shell must NOT expose the plugin API/runtime/restart/update surface in
// window, so skip SDK exposure on that route; keep it everywhere else.
function isCockpitRoute(): boolean {
  if (typeof window === "undefined") return false;
  const path = window.location.pathname.replace(/\/+$/, "");
  return path.endsWith("/cockpit");
}

if (!isCockpitRoute()) {
  exposePluginSDK();
}

createRoot(document.getElementById("root")!).render(
  <BrowserRouter basename={HERMES_BASE_PATH || undefined}>
    <RootApp />
  </BrowserRouter>,
);
