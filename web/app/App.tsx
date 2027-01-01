import { Navigate, Route, Routes, useSearchParams } from "react-router";
import { LoginPage } from "../features/auth/LoginPage.tsx";
import { SIGNUP } from "../features/auth/signup.ts";
import { SignupPage } from "../features/auth/SignupPage.tsx";
import { StartPage } from "../features/auth/StartPage.tsx";
import { DEMO } from "../features/auth/trial.ts";
import { safeNext } from "./next.ts";
import { firstPath, HOME } from "./screens.ts";
import { sessions, useSessionState } from "./services.ts";
import { Shell } from "./Shell.tsx";

function Login() {
  const { session, ended, resumed } = useSessionState();
  const [params] = useSearchParams();
  if (session !== null) {
    // 다른 계정으로 들어왔으면 이전 계정이 보던 주소를 쓰지 않는다.
    const home = firstPath(session.role);
    const to = resumed ? safeNext(params.get("next"), window.location.origin, home) : home;
    return <Navigate to={to} replace />;
  }
  return <LoginPage expired={ended === "expired"} signIn={sessions.signIn} />;
}

function Start() {
  const { session } = useSessionState();
  if (session !== null) return <Navigate to={firstPath(session.role)} replace />;
  return <StartPage enter={sessions.enterTrial} />;
}

function Root() {
  const { session } = useSessionState();
  return <Navigate to={session === null ? HOME : firstPath(session.role)} replace />;
}

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      {SIGNUP && <Route path="/signup" element={<SignupPage />} />}
      {DEMO && <Route path="/start" element={<Start />} />}
      <Route path="/" element={<Root />} />
      <Route path="*" element={<Shell />} />
    </Routes>
  );
}
