import { type SubmitEvent, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { ApiError, describeFailure } from "../../shared/http/errors.ts";
import { useLoad } from "../../shared/http/useLoad.ts";
import { Field, inputStyle } from "../../shared/ui/Field.tsx";
import { LoadFailure } from "../../shared/ui/LoadFailure.tsx";
import { AuthLayout } from "./AuthLayout.tsx";
import { loadOrganizations, MIN_PASSWORD, requestAccount, type StaffRole } from "./signup.ts";

const TAKEN = "이미 가입했거나 승인을 기다리는 이메일이에요.";
type Errors = Partial<Record<"email" | "password" | "orgId" | "role", string>>;
const ORDER = ["email", "password", "orgId", "role"] as const;

export function SignupPage() {
  const { state, reload } = useLoad(loadOrganizations);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [orgId, setOrgId] = useState("");
  const [role, setRole] = useState<StaffRole | "">("");
  const [errors, setErrors] = useState<Errors>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [done, setDone] = useState(false);
  const sending = useRef(false);
  const form = useRef<HTMLFormElement>(null);
  const result = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (done) result.current?.focus();
  }, [done]);

  function show(next: Errors) {
    setErrors(next);
    const first = ORDER.find((name) => next[name] !== undefined);
    if (first) form.current?.querySelector<HTMLElement>(`#${first}`)?.focus();
  }

  async function submit() {
    if (sending.current) return;
    const next: Errors = {};
    const address = form.current?.querySelector<HTMLInputElement>("#email");
    if (!email.trim()) next.email = "이메일을 입력해 주세요.";
    else if (address?.validity.typeMismatch || !/@[^@\s]+\.[^@\s]+$/.test(email.trim()))
      next.email = "이메일 형식을 확인해 주세요.";
    if (password.length < MIN_PASSWORD) next.password = `비밀번호를 ${MIN_PASSWORD}자 이상 입력해 주세요.`;
    if (orgId === "") next.orgId = "소속 기관을 선택해 주세요.";
    if (role === "") next.role = "역할을 선택해 주세요.";
    setFailure(null);
    show(next);
    if (role === "" || Object.keys(next).length > 0) return;
    sending.current = true;
    setPending(true);
    try {
      await requestAccount({ email, password, orgId, role });
      setDone(true);
    } catch (error) {
      if (error instanceof ApiError && error.code === "EMAIL_EXISTS") show({ email: TAKEN });
      else setFailure(describeFailure(error).message);
    } finally {
      sending.current = false;
      setPending(false);
    }
  }

  function onSubmit(event: SubmitEvent) {
    event.preventDefault();
    void submit();
  }

  const describe = (name: keyof Errors) => ({
    id: name,
    "aria-invalid": errors[name] !== undefined,
    "aria-describedby": errors[name] ? `${name}-error` : undefined,
  });
  const clear = (name: keyof Errors) => {
    setErrors({ ...errors, [name]: undefined });
  };

  if (done) {
    return (
      <AuthLayout title="회원가입">
        <div className="flex flex-col items-start gap-3 p-6 nav:w-2/5 nav:justify-center nav:p-10">
          <h1 ref={result} tabIndex={-1} className="font-kr text-h1 leading-title font-medium tracking-krt">
            가입을 신청했어요
          </h1>
          <p className="text-lead">관리자가 승인하면 {email.trim()} 계정으로 로그인할 수 있어요.</p>
          <Link to="/login" className="text-link">
            로그인으로 가기
          </Link>
        </div>
      </AuthLayout>
    );
  }
  return (
    <AuthLayout title="회원가입">
      <form
        ref={form}
        noValidate
        onSubmit={onSubmit}
        className="flex flex-col gap-1 p-6 nav:w-2/5 nav:justify-center nav:p-10"
      >
        <h1 className="mb-4 font-kr text-h1 leading-title font-medium tracking-krt">회원가입</h1>
        <Field id="email" label="이메일" error={errors.email}>
          <input
            {...describe("email")}
            type="email"
            autoComplete="username"
            autoFocus
            maxLength={254}
            className={inputStyle}
            value={email}
            onChange={(event) => {
              setEmail(event.target.value);
              clear("email");
            }}
          />
        </Field>
        <Field id="password" label={`비밀번호 · ${MIN_PASSWORD}자 이상`} error={errors.password}>
          <input
            {...describe("password")}
            type="password"
            autoComplete="new-password"
            maxLength={256}
            className={inputStyle}
            value={password}
            onChange={(event) => {
              setPassword(event.target.value);
              clear("password");
            }}
          />
        </Field>
        <Field id="orgId" label="소속 기관" error={errors.orgId}>
          <select
            {...describe("orgId")}
            className={inputStyle}
            value={orgId}
            disabled={state.status !== "ok"}
            onChange={(event) => {
              setOrgId(event.target.value);
              clear("orgId");
            }}
          >
            <option value="" disabled>
              {state.status === "loading" ? "불러오는 중" : "선택해 주세요"}
            </option>
            {state.status === "ok" &&
              state.data.map(({ id, name }) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
          </select>
        </Field>
        {state.status === "failed" && <LoadFailure error={state.error} onRetry={reload} />}
        <Field id="role" label="역할" error={errors.role}>
          <select
            {...describe("role")}
            className={inputStyle}
            value={role}
            onChange={(event) => {
              setRole(event.target.value === "APPROVER" ? "APPROVER" : "REQUESTER");
              clear("role");
            }}
          >
            <option value="" disabled>
              선택해 주세요
            </option>
            <option value="REQUESTER">교육자 · 학습 상황을 보고 보고서를 써요</option>
            <option value="APPROVER">교육 관리자 · 보고서를 확인하고 보내요</option>
          </select>
        </Field>
        {failure && (
          <p role="alert" className="mt-1.5 rounded-xs bg-accent px-3.5 py-3 text-body text-white">
            {failure}
          </p>
        )}
        <button type="submit" className="pill mt-3.5" disabled={pending || state.status !== "ok"}>
          <span>가입 신청</span>
          <small className="font-num text-label font-normal">{pending ? "보내는 중" : "관리자 확인 뒤 사용"}</small>
        </button>
        <Link to="/login" className="text-link mt-3 self-start text-meta">
          이미 계정이 있어요 · 로그인
        </Link>
      </form>
    </AuthLayout>
  );
}
