import { useEffect, useRef } from "react";
import type { Pages } from "../http/usePages.ts";
import { describeFailure } from "../http/errors.ts";

/** 목록 끝의 건수와 다음 페이지(DESIGN §6.6). */
export function MoreRows({ pages, unit, size = 30 }: { pages: Pages<unknown>; unit: string; size?: number }) {
  const status = useRef<HTMLParagraphElement>(null);
  const pressed = useRef(false);

  useEffect(() => {
    // 마지막 페이지를 받으면 버튼이 사라지므로 초점을 건수로 옮긴다.
    if (pressed.current && !pages.hasMore) status.current?.focus();
  }, [pages.hasMore]);

  const shown = pages.items.length.toLocaleString("ko-KR");
  return (
    <div className="mt-3.5 flex flex-wrap items-center gap-3 text-meta text-text-2">
      <p ref={status} role="status" tabIndex={-1} className="grow">
        {pages.hasMore ? `${shown}${unit} 보는 중 · 더 보기를 누르면 ${size}${unit}씩 이어져요` : `모두 ${shown}${unit}`}
      </p>
      {pages.error !== null && (
        <p role="alert" className="text-body text-ink">
          {describeFailure(pages.error).message}
        </p>
      )}
      {pages.hasMore && (
        <button
          type="button"
          className="btn"
          disabled={pages.loadingMore}
          onClick={() => {
            pressed.current = true;
            pages.more();
          }}
        >
          더 보기
        </button>
      )}
    </div>
  );
}
