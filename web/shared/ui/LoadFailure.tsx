import { describeFailure } from "../http/errors.ts";

/** 불러오기 실패의 이유와 다음 행동. 다시 해도 같은 실패면 버튼을 두지 않는다. */
export function LoadFailure({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const { message, retryable } = describeFailure(error);
  return (
    <div className="mt-3 flex flex-col items-start gap-2 text-lead">
      <p role="alert">{message}</p>
      {retryable && (
        <button type="button" className="btn" onClick={onRetry}>
          다시 불러오기
        </button>
      )}
    </div>
  );
}

export function LoadingLine() {
  return (
    <p role="status" className="mt-3 text-lead text-text-2">
      불러오는 중이에요.
    </p>
  );
}
