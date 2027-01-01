import { type SubmitEvent, useEffect, useRef, useState } from "react";
import { ApiError, describeFailure } from "../../shared/http/errors.ts";
import { Link } from "react-router";
import { Field, inputStyle } from "../../shared/ui/Field.tsx";
import { AuthLayout } from "./AuthLayout.tsx";
import { SIGNUP } from "./signup.ts";

const WRONG = "이메일이나 비밀번호가 맞지 않아요. 다시 확인해 주세요.";
const EXPIRED = "로그인 시간이 끝났어요. 다시 로그인하면 보던 화면으로 돌아가요.";

/** 계정별 제한. 한 계정이 잠긴 동안 다른 계정도 잠길 수 있다. */
type Locks = ReadonlyMap<string, { until: number; message: string }>;

type FieldErrors = { email?: string | undefined; password?: string | undefined };

/** 서버의 제한 키(이메일 앞뒤 공백 제거, 소문자)와 같은 모양. */
const accountKey = (email: string) => email.trim().toLowerCase();

interface Props {
  expired: boolean;
  signIn: (email: string, password: string) => Promise<void>;
}

export function LoginPage({ expired, signIn }: Props) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [locks, setLocks] = useState<Locks>(new Map());
  const [now, setNow] = useState(0);
  const [pending, setPending] = useState(false);
  const sending = useRef(false);
  /** 제출 뒤 입력 칸을 누르거나 고쳤다. 그러면 실패해도 초점을 옮기지 않는다. */
  const touched = useRef(false);
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (locks.size === 0) return;
    const id = window.setInterval(() => {
      // PC 시계를 고쳐도 남은 시간이 늘지 않게 단조 시계로 잰다.
      const time = performance.now();
      setNow(time);
      if ([...locks.values()].some((lock) => time >= lock.until)) {
        setLocks(new Map([...locks].filter(([, lock]) => time < lock.until)));
      }
    }, 1000);
    return () => {
      window.clearInterval(id);
    };
  }, [locks]);

  const locked = locks.get(accountKey(email)) ?? null;
  const alert = locked?.message ?? failure;

  function validate(): FieldErrors {
    const errors: FieldErrors = {};
    if (!email.trim()) errors.email = "이메일을 입력해 주세요.";
    else if (emailRef.current?.validity.typeMismatch) errors.email = "이메일 형식을 확인해 주세요.";
    if (!password) errors.password = "비밀번호를 입력해 주세요.";
    return errors;
  }

  function returnToPassword() {
    if (!touched.current) passwordRef.current?.focus();
  }

  async function submit() {
    if (sending.current || locked) return;
    const errors = validate();
    setFieldErrors(errors);
    setFailure(null);
    if (errors.email ?? errors.password) {
      (errors.email ? emailRef : passwordRef).current?.focus();
      return;
    }
    sending.current = true;
    touched.current = false;
    setPending(true);
    try {
      await signIn(email, password);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setFailure(WRONG);
      } else {
        const { message } = describeFailure(error);
        if (error instanceof ApiError && error.retryAfter !== null) {
          const time = performance.now();
          setNow(time);
          const until = time + error.retryAfter * 1000;
          setLocks((current) => new Map(current).set(accountKey(email), { until, message }));
        } else {
          setFailure(message);
        }
      }
      returnToPassword();
    } finally {
      sending.current = false;
      setPending(false);
    }
  }

  function onSubmit(event: SubmitEvent) {
    event.preventDefault();
    void submit();
  }

  const touch = () => {
    touched.current = true;
  };
  const describe = (id: string, error: string | undefined) => (error ? `${id}-error` : undefined);
  return (
    <AuthLayout title="로그인">
      <form
        noValidate
        onSubmit={onSubmit}
        className="flex flex-col gap-1 p-6 nav:w-2/5 nav:justify-center nav:p-10"
      >
        <h1 className="mb-4 font-kr text-h1 leading-title font-medium tracking-krt">로그인</h1>
        {expired && (
          <p id="expired" role="status" className="mb-3 text-lead">
            {EXPIRED}
          </p>
        )}
        <Field id="email" label="이메일" error={fieldErrors.email}>
          <input
            ref={emailRef}
            id="email"
            type="email"
            autoComplete="username"
            autoFocus
            maxLength={254}
            className={inputStyle}
            value={email}
            aria-invalid={fieldErrors.email !== undefined}
            aria-describedby={describe("email", fieldErrors.email) ?? (expired ? "expired" : undefined)}
            onFocus={touch}
            onChange={(event) => {
              touch();
              setEmail(event.target.value);
              setFieldErrors({ ...fieldErrors, email: undefined });
            }}
          />
        </Field>
        <Field id="password" label="비밀번호" error={fieldErrors.password}>
          <input
            ref={passwordRef}
            id="password"
            type="password"
            autoComplete="current-password"
            maxLength={256}
            className={inputStyle}
            value={password}
            aria-invalid={fieldErrors.password !== undefined}
            aria-describedby={describe("password", fieldErrors.password)}
            onFocus={touch}
            onChange={(event) => {
              touch();
              setPassword(event.target.value);
              setFieldErrors({ ...fieldErrors, password: undefined });
            }}
          />
        </Field>
        {alert && (
          <p role="alert" className="mt-1.5 rounded-xs bg-accent px-3.5 py-3 text-body text-white">
            {alert}
          </p>
        )}
        <button type="submit" className="pill mt-3.5" disabled={pending || locked !== null}>
          <span>로그인</span>
          <small className="font-num text-label font-normal">
            {pending
              ? "확인하는 중"
              : locked
                ? `${Math.max(1, Math.ceil((locked.until - now) / 1000))}초 뒤`
                : "Bearer JWT"}
          </small>
        </button>
        {SIGNUP && (
          <Link to="/signup" className="text-link mt-3 self-start text-meta">
            계정이 없어요 · 회원가입
          </Link>
        )}
      </form>
    </AuthLayout>
  );
}
