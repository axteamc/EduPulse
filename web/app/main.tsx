import "@fontsource-variable/inter-tight";
import "@fontsource-variable/noto-sans-kr";
import "./styles.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { ErrorBoundary } from "../shared/ui/ErrorBoundary.tsx";
import { App } from "./App.tsx";

const root = document.getElementById("root");
if (root === null) throw new Error("#root가 없다");

createRoot(root).render(
  <StrictMode>
    <ErrorBoundary>
      {/* 기관을 바꿀 때 주소와 세션이 한 번에 바뀌게 전환(transition)을 쓰지 않는다. */}
      <BrowserRouter useTransitions={false}>
        <App />
      </BrowserRouter>
    </ErrorBoundary>
  </StrictMode>,
);
