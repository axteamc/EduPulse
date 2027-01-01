import type { ReactNode } from "react";
import { SIGNUP } from "./signup.ts";

interface Props {
  title: string;
  /** 계정 안내를 보일지. 계정 없이 들어오는 체험 화면은 끈다. */
  account?: boolean;
  children: ReactNode;
}

/** 로그인과 회원가입의 왼쪽 소개. 오른쪽에 양식을 넣는다. */
export function AuthLayout({ title, account = true, children }: Props) {
  return (
    <main className="flex min-h-dvh flex-col nav:flex-row">
      <title>{`EduPulse · ${title}`}</title>
      <section className="flex flex-col gap-8 border-b border-line p-6 nav:w-3/5 nav:border-r nav:border-b-0 nav:p-10">
        <div className="nav:my-auto">
          <p className="font-num text-wordmark leading-hero font-light tracking-hero text-num-soft">
            <span className="text-ink">Edu</span>Pulse
          </p>
          <p className="mt-7 max-w-lg text-balance font-kr text-input leading-read font-light tracking-krb">
            어느 강의에서 학습이 멈췄는지 매주 찾아 주고, 확인한 내용만 학습자와 기관에 보내요.
          </p>
        </div>
        {account && (
          <p className="flex flex-wrap gap-x-6 text-meta text-text-2">
            <span>{SIGNUP ? "가입 신청을 하면 관리자가 확인해요" : "계정이 없다면 기관 담당자에게 문의해 주세요"}</span>
            <span>안전을 위해 15분마다 다시 로그인해요</span>
          </p>
        )}
      </section>
      {children}
    </main>
  );
}
