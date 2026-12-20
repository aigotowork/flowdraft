import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles/global.css";
import { App } from "./App";

window.appinfo = {
  schemaVersion: 1,
  appId: "com.flowdraft.studio",
  displayName: "FlowDraft Studio",
};

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
