import { createRoot } from "react-dom/client";
import { App } from "./App.jsx";

function readBootstrap() {
  const element = document.getElementById("trainseek-bootstrap");
  if (!element) {
    throw new Error("TrainSeek bootstrap data is missing.");
  }
  return JSON.parse(element.textContent || "{}");
}

const bootstrap = readBootstrap();
const rootElement = document.getElementById("root");

document.title = bootstrap.documentTitle;
document.body.className = bootstrap.bodyClass || "";

createRoot(rootElement).render(<App bootstrap={bootstrap} />);
