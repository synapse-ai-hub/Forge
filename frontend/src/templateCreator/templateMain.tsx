import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { TemplateInterface } from "./TemplateInterface";
import "../index.css";
import "../createColors.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <TemplateInterface />
  </StrictMode>
);
