/** HTTP 실패를 화면 문장으로 바꾸는 한 곳. 화면마다 상태 코드를 다시 해석하지 않는다. */

export const REQUEST_TIMEOUT_MS = 15_000;

/** OpenAPI Error 응답. 본문이 계약과 다르면(프록시 오류 등) code와 requestId가 null이다. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string | null;
  readonly requestId: string | null;
  readonly retryAfter: number | null;
  /** 422가 가리킨 입력 이름. */
  readonly field: string | null;

  constructor(
    status: number,
    code: string | null = null,
    requestId: string | null = null,
    retryAfter: number | null = null,
    field: string | null = null,
  ) {
    super(code ?? `HTTP ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.retryAfter = retryAfter;
    this.field = field;
  }
}

export class NetworkError extends Error {
  override readonly name = "NetworkError";
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

/** JSON.parse의 변환 함수. context.source는 숫자의 원문이며 지원하지 않는 브라우저에서는 없다. */
export type Reviver = (key: string, value: unknown, context?: { source?: string }) => unknown;

/** 본문을 JSON으로 읽는다. JSON이 아니면 undefined다. 연결이 끊기면 거절한다. */
async function readBody(response: Response, reviver?: Reviver): Promise<unknown> {
  const text = await response.text();
  try {
    return JSON.parse(text, reviver);
  } catch (error) {
    if (error instanceof SyntaxError) return undefined;
    throw error;
  }
}

/** 성공 본문을 parse로 확인해 돌려준다. 실패 응답과 계약에 맞지 않는 본문은 ApiError로 거절한다. */
export async function readJson<T>(
  response: Response,
  parse: (body: unknown) => T | null,
  reviver?: Reviver,
): Promise<T> {
  const body = await readBody(response, reviver);
  if (response.ok) {
    const value = parse(body);
    if (value === null) throw new ApiError(response.status, "INVALID_RESPONSE");
    return value;
  }
  const text = (name: string) =>
    isRecord(body) && typeof body[name] === "string" ? body[name] : null;
  const wait = Number(response.headers.get("Retry-After") ?? Number.NaN);
  throw new ApiError(
    response.status,
    text("code"),
    text("requestId"),
    Number.isInteger(wait) && wait > 0 ? wait : null,
    text("field"),
  );
}

/** fetch의 연결 실패(TypeError)를 코드 오류와 구별한다. */
export async function send(
  fetcher: typeof fetch,
  path: string,
  init: RequestInit,
): Promise<Response> {
  try {
    return await fetcher(path, init);
  } catch (error) {
    if (error instanceof TypeError) throw new NetworkError("fetch failed", { cause: error });
    throw error;
  }
}

export interface Failure {
  message: string;
  /** 같은 요청을 다시 보내는 것이 의미 있는가. 권한 부족과 입력 오류는 아니다. */
  retryable: boolean;
}

const BY_STATUS = new Map<number, Failure>([
  [401, { message: "다시 로그인해 주세요.", retryable: false }],
  [403, { message: "이 자료를 볼 권한이 없어요.", retryable: false }],
  [404, { message: "찾는 내용이 없어요.", retryable: false }],
  [409, { message: "다른 곳에서 먼저 바뀌었어요. 최신 내용을 확인해 주세요.", retryable: false }],
  [422, { message: "입력한 내용을 확인해 주세요.", retryable: false }],
]);

/** 상태 코드만으로는 다음 행동을 알 수 없는 업무 오류. */
const BY_CODE = new Map<string, Failure>([
  ["ACCOUNT_PENDING", { message: "관리자 승인을 기다리는 계정이에요. 승인되면 로그인할 수 있어요.", retryable: false }],
  ["BATCH_NOT_READY", { message: "아직 볼 수 없는 자료예요. 다 가져온 자료만 볼 수 있어요.", retryable: false }],
  ["INCOMPLETE_WEEK", { message: "이 주는 아직 자료가 다 모이지 않았어요.", retryable: false }],
  ["INVALID_CURSOR", { message: "목록이 바뀌었어요. 처음부터 다시 불러와 주세요.", retryable: true }],
  ["FILE_TOO_LARGE", { message: "파일이 50 MB를 넘어요. 더 작은 파일을 골라 주세요.", retryable: false }],
  ["UNSUPPORTED_MEDIA", { message: "CSV 파일만 넣을 수 있어요. 엑셀이라면 ‘CSV로 저장’한 뒤 골라 주세요.", retryable: false }],
  ["RECIPIENT_CHANGED", { message: "받는 곳 정보가 바뀌었어요. 최신 정보를 확인해 주세요.", retryable: false }],
  ["RECIPIENT_UNAVAILABLE", { message: "지금 보낼 수 없는 곳이에요. 등록과 수신 동의를 확인해 주세요.", retryable: false }],
  ["INVALID_CONTENT", { message: "내용에 넣을 수 없는 표현이 있어요. 숫자나 수량, 링크, 개인정보, 학습을 그만둘 것이라고 단정하는 말을 빼 주세요.", retryable: false }],
  ["INVALID_STATE", { message: "지금 상태에서는 할 수 없어요. 최신 상태를 확인해 주세요.", retryable: false }],
  ["REPORT_LOCKED", { message: "승인이 끝난 보고서라 고칠 수 없어요.", retryable: false }],
  ["NO_SELECTED_LESSON", { message: "먼저 확인할 차시가 없어요. 주나 강의를 바꿔 주세요.", retryable: false }],
  ["REPORT_EXISTS", { message: "같은 주에 같은 곳으로 보낼 보고서가 이미 있어요. 목록에서 확인해 주세요.", retryable: false }],
  ["SELF_RECIPIENT", { message: "본인이 받는 보고서는 승인할 수 없어요.", retryable: false }],
  ["SUPPORT_EXISTS", { message: "진행 중인 안내가 있어요", retryable: false }],
  ["SUPPORT_EXCLUDED", { message: "지금은 안내할 수 없는 사람이에요. 안내할 수 없는 이유를 확인해 주세요.", retryable: false }],
  ["DELIVERY_EXISTS", { message: "이미 보내고 있는 보고서예요. 최신 상태를 확인해 주세요.", retryable: false }],
  ["RETRY_EXHAUSTED", { message: "세 번 모두 시도해서 더 보낼 수 없어요.", retryable: false }],
  ["IN_PROGRESS", { message: "같은 요청을 처리하는 중이에요. 잠시 뒤 다시 시도해 주세요.", retryable: true }],
]);

export function describeFailure(error: unknown): Failure {
  if (error instanceof NetworkError) {
    return {
      message: "서버에 연결하지 못했어요. 인터넷 연결을 확인하고 다시 시도해 주세요.",
      retryable: true,
    };
  }
  if (error instanceof DOMException && error.name === "TimeoutError") {
    return { message: "응답이 너무 늦어요. 잠시 뒤 다시 시도해 주세요.", retryable: true };
  }
  if (error instanceof ApiError) {
    if (error.status === 429) {
      const when = error.retryAfter === null ? "잠시 뒤에" : `${error.retryAfter}초 뒤에`;
      return {
        message: `요청이 너무 많아서 잠시 제한됐어요. ${when} 다시 시도해 주세요.`,
        retryable: true,
      };
    }
    const known = BY_CODE.get(error.code ?? "") ?? BY_STATUS.get(error.status);
    if (known) return known;
  }
  const id = error instanceof ApiError && error.requestId ? ` 계속되면 문의 번호 ${error.requestId}를 알려 주세요.` : "";
  return { message: `요청을 처리하지 못했어요. 잠시 뒤 다시 시도해 주세요.${id}`, retryable: true };
}
