import { useState } from "react";
import { Link, useLocation } from "react-router";
import { ApiError, describeFailure } from "../../shared/http/errors.ts";
import { AuthLayout } from "./AuthLayout.tsx";
import { rememberTrial, type TrialRole } from "./trial.ts";

const ROLES: readonly { role: TrialRole; name: string; work: string }[] = [
  { role: "REQUESTER", name: "교육자로 시작하기", work: "학습 상황을 살펴보고 보고서를 써요" },
  { role: "APPROVER", name: "교육 관리자로 시작하기", work: "교육자가 쓴 보고서를 확인하고 보내요" },
];

/** 체험 링크의 첫 화면. 역할만 고르면 들어간다. */
export function StartPage({ enter }: { enter: (code: string, role: TrialRole) => Promise<void> }) {
  const { hash } = useLocation();
  const [code] = useState(() => rememberTrial(hash));
  const [opening, setOpening] = useState<TrialRole | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  async function start(role: TrialRole) {
    if (code === null) return;
    setOpening(role);
    setFailure(null);
    try {
      await enter(code, role);
    } catch (error) {
      const refused = error instanceof ApiError && error.status === 401;
      setFailure(refused ? "이 체험 링크는 더 이상 쓸 수 없어요. 새 링크를 받아 주세요." : describeFailure(error).message);
      setOpening(null);
    }
  }

  return (
    <AuthLayout title="체험하기" account={false}>
      <div className="flex grow flex-col justify-center gap-3 p-6 nav:p-10">
        <h1 className="font-kr text-h1 leading-title font-medium tracking-krt">체험하기</h1>
        {code === null ? (
          <>
            <p className="text-lead">받은 체험 링크를 그대로 눌러 주세요. 주소의 뒷부분이 빠지면 들어갈 수 없어요.</p>
            <Link to="/login" className="text-link text-body">
              계정으로 로그인하기
            </Link>
          </>
        ) : (
          <>
            <p className="mb-2 text-lead text-text-2">
              가입 없이 바로 써 볼 수 있어요. 학습자와 기록은 모두 연습용으로 만든 가상 자료예요.
            </p>
            {ROLES.map(({ role, name, work }) => (
              <button
                key={role}
                type="button"
                className="option min-h-20 grid-cols-1! px-4!"
                disabled={opening !== null}
                onClick={() => void start(role)}
              >
                <span className="font-kr text-h3 font-medium">{opening === role ? "들어가는 중" : name}</span>
                <span className="text-body text-text-2">{work}</span>
              </button>
            ))}
            <p className="text-meta text-text-2">들어간 뒤에도 메뉴에서 역할을 바꿀 수 있어요.</p>
          </>
        )}
        {failure !== null && (
          <p role="alert" className="text-body text-accent">
            {failure}
          </p>
        )}
      </div>
    </AuthLayout>
  );
}
