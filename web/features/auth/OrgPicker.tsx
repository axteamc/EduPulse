import { useEffect, useState } from "react";
import type { Request } from "../../shared/http/client.ts";
import { describeFailure, isRecord, readJson, REQUEST_TIMEOUT_MS } from "../../shared/http/errors.ts";

interface Props {
  orgId: string | null;
  request: Request;
  onSelect: (orgId: string) => void;
}

type Result = { attempt: number; items: string[] } | { attempt: number; error: unknown };

function parseOrganizations(body: unknown): string[] | null {
  if (!isRecord(body) || !Array.isArray(body.items)) return null;
  const items: unknown[] = body.items;
  return items.every((item) => typeof item === "string") ? items : null;
}

/** 관리자의 기관 선택. 선택지는 웹 서버의 운영 구성(ADMIN_ORGS)에서 온다. */
export function OrgPicker({ orgId, request, onSelect }: Props) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<Result | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(REQUEST_TIMEOUT_MS)]);
    request("/config/organizations", { signal })
      .then((response) => readJson(response, parseOrganizations))
      .then(
        (items) => {
          if (!controller.signal.aborted) setResult({ attempt, items });
        },
        (error: unknown) => {
          if (!controller.signal.aborted) setResult({ attempt, error });
        },
      );
    return () => {
      controller.abort();
    };
  }, [attempt, request]);

  const current = result?.attempt === attempt ? result : null;
  if (current && "error" in current) {
    const failure = describeFailure(current.error);
    return (
      <div className="flex flex-col items-start gap-2 text-meta">
        <p role="alert">기관 목록을 불러오지 못했어요. {failure.message}</p>
        {failure.retryable && (
          <button
            type="button"
            className="btn"
            onClick={() => {
              setAttempt(attempt + 1);
            }}
          >
            다시 불러오기
          </button>
        )}
      </div>
    );
  }
  if (current?.items.length === 0) {
    return <p role="status" className="text-meta">볼 수 있는 기관이 없어요. 담당자에게 문의해 주세요.</p>;
  }
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor="org">기관 선택</label>
      <select
        id="org"
        className="h-10 rounded-xs border border-line bg-tile px-2 text-meta text-ink pointer-coarse:min-h-11"
        value={current ? (orgId ?? "") : ""}
        disabled={current === null}
        onChange={(event) => {
          onSelect(event.target.value);
        }}
      >
        <option value="" disabled>
          {current ? "선택해 주세요" : "불러오는 중"}
        </option>
        {current?.items.map((id) => (
          <option key={id} value={id}>
            기관 {id}
          </option>
        ))}
      </select>
    </div>
  );
}
