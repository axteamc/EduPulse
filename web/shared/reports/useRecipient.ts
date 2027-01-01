import { useCallback } from "react";
import { type Loaded, useLoad } from "../../shared/http/useLoad.ts";
import type { Recipient, Report, ReportsApi } from "./api.ts";
import { learnerOf } from "./format.ts";

/** 수신처 조회 상태와 다시 받기. */
export interface RecipientLoad {
  state: Loaded<Recipient | null>;
  reload: () => void;
}

/** 결재 대상 수신처를 찾을 때까지 주소록의 다음 페이지를 확인한다. */
export function useRecipient(api: ReportsApi, report: Report | null): RecipientLoad {
  const id = report?.recipientId ?? null;
  const userId = report === null ? null : learnerOf(report);
  const load = useCallback(
    async (signal: AbortSignal) => {
      let cursor: string | null = null;
      do {
        const page = await api.recipients(userId, cursor, signal);
        const match = page.items.find((recipient) => recipient.id === id);
        if (match) return match;
        cursor = page.nextCursor;
      } while (cursor !== null);
      return null;
    },
    [api, id, userId],
  );
  return useLoad(id === null ? null : load);
}

/** 승인·발송이 가리키는 수신처를 더는 쓸 수 없는가. 확인하지 못했으면 false다. */
export function recipientChanged(load: Loaded<Recipient | null>, report: Report): boolean {
  if (load.status !== "ok") return false;
  return load.data === null || load.data.version !== report.recipientVersion || !load.data.available;
}
