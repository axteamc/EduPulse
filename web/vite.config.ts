import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const web = "http://127.0.0.1:18081";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // 작은 글꼴을 data: 주소로 넣으면 CSP(font-src 'self')에 막힌다.
  build: { assetsInlineLimit: 0 },
  // npm run dev는 Compose의 web을 거쳐 같은 API와 운영 구성을 쓴다.
  server: { proxy: { "/api": web, "/config": web } },
});
