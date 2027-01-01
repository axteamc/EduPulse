import { HOME } from "./screens.ts";

const SECRET_KEY = /token|jwt/i;

/** 로그인으로 보낼 때 넘기는 주소. 이름에 token·jwt가 든 쿼리는 뺀다. hash는 넘기지 않는다. */
export function returnPath(pathname: string, search: string): string {
  const query = new URLSearchParams(search);
  const secrets = [...query.keys()].filter((key) => SECRET_KEY.test(key));
  if (secrets.length === 0) return pathname + search;
  for (const key of secrets) query.delete(key);
  return query.size > 0 ? `${pathname}?${query}` : pathname;
}

/** 로그인 뒤 돌아갈 주소. 주소창에서 온 값이라 이 앱 안의 경로만 허용한다. */
export function safeNext(next: string | null, origin: string, home: string = HOME): string {
  if (!next?.startsWith("/") || !URL.canParse(next, origin)) return home;
  const url = new URL(next, origin);
  // "/\evil", "/<탭>/evil", "/.//evil"은 해석한 뒤에야 다른 사이트 주소로 드러난다.
  if (url.origin !== origin || url.pathname.startsWith("//") || url.pathname === "/login") return home;
  // 첫 화면은 역할마다 다르다.
  if (url.pathname === HOME) return home === HOME ? url.pathname + url.search + url.hash : home;
  return url.pathname + url.search + url.hash;
}
