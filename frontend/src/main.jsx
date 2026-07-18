import { createRoot } from "react-dom/client";
import { flushSync } from "react-dom";

import { App } from "./App.jsx";

function readBootstrap() {
  const element = document.getElementById("trainseek-bootstrap");
  if (!element) {
    throw new Error("TrainSeek bootstrap data is missing.");
  }
  return JSON.parse(element.textContent || "{}");
}

function loadLegacyInteractions(source) {
  if (!source || document.getElementById("trainseek-legacy-script")) {
    return;
  }
  const script = document.createElement("script");
  script.id = "trainseek-legacy-script";
  script.src = source;
  document.body.appendChild(script);
}

const bootstrap = readBootstrap();
const rootElement = document.getElementById("root");

document.title = bootstrap.documentTitle;
document.body.className = bootstrap.bodyClass || "";

flushSync(() => {
  createRoot(rootElement).render(<App bootstrap={bootstrap} />);
});

loadLegacyInteractions(bootstrap.assets?.legacyJs);
