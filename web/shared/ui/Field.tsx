import type { ReactNode } from "react";

interface Props {
  id: string;
  label: string;
  error: string | undefined;
  children: ReactNode;
}

/** 라벨이 보이는 입력 칸과 그 아래 오류. 입력의 aria-describedby는 `<id>-error`다. */
export function Field({ id, label, error, children }: Props) {
  return (
    <div>
      <div className="flex flex-col gap-1.5 rounded-xs border border-line bg-tile px-3 py-2.5">
        <label htmlFor={id} className="text-meta text-text-2">
          {label}
        </label>
        {children}
      </div>
      {error && (
        <p id={`${id}-error`} className="mt-1 text-body text-accent">
          {error}
        </p>
      )}
    </div>
  );
}

export const inputStyle =
  "h-10 w-full border-b border-ink bg-transparent font-num text-input font-light tracking-krb pointer-coarse:min-h-11";
