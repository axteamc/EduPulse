FROM node:22-bookworm-slim AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# 1이면 회원가입 화면을 넣는다(시연판). 기본은 뺀다.
ARG VITE_SIGNUP
RUN VITE_SIGNUP="$VITE_SIGNUP" npm run check

FROM nginx:1.28
COPY nginx.conf /etc/nginx/nginx.conf
COPY organizations.js /etc/nginx/organizations.js
COPY --from=build /web/dist /usr/share/nginx/html
