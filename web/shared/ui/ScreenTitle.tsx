/** 화면 제목. 이동하면 Shell이 여기로 초점을 옮긴다. 자료를 기다리는 동안에도 같은 자리에 둔다. */
export function ScreenTitle({ name, heading = name, detail = false }: { name: string; heading?: string; detail?: boolean }) {
  const size = detail ? "text-detail leading-snug tracking-krb" : "text-h1 leading-title tracking-krt";
  return (
    <>
      <title>{`EduPulse · ${name}`}</title>
      <h1 tabIndex={-1} className={`font-kr font-medium ${size}`}>
        {heading}
      </h1>
    </>
  );
}
