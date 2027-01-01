import type { ReactNode } from "react";
import { ScreenTitle } from "./ScreenTitle.tsx";

/** 화면 제목과 한 줄 안내. 권한 없음·없는 주소·준비 중에 같이 쓴다. */
export function ScreenNotice({ title, children }: { title: string; children: ReactNode }) {
  return (
    <>
      <ScreenTitle name={title} />
      <div className="mt-6 flex flex-col items-start gap-3 text-lead">{children}</div>
    </>
  );
}
