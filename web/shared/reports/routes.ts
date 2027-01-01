/** 상세는 목록과 같은 경로에 reportId만 더한 주소다. 기관을 바꾸면 쿼리째 지워진다. */

export function withReport(path: string, params: URLSearchParams, reportId: string): string {
  const next = new URLSearchParams(params);
  next.set("reportId", reportId);
  return `${path}?${next}`;
}

/** 필터를 유지한 목록 주소. */
export function withoutReport(path: string, params: URLSearchParams): string {
  const next = new URLSearchParams(params);
  next.delete("reportId");
  return next.size > 0 ? `${path}?${next}` : path;
}
