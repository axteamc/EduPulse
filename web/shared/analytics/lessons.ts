import { isNumber, isText, listOf, nullable, oneOf, type Shape, shape } from "../../shared/http/shape.ts";

const isRatio = shape({ numerator: isNumber, denominator: isNumber, rate: isNumber });
const isConcept = shape({
  conceptId: isText,
  name: isText,
  wrong: nullable(isRatio),
  questions: nullable(isNumber),
  askers: nullable(isNumber),
});
export const isJudgment = oneOf("CHECK_FIRST", "PROGRESS_CHANGE");
/** 차시 조회와 리포트 근거에 함께 있는 항목. */
export const lessonFields = {
  lessonId: isText,
  position: isNumber,
  title: isText,
  askers: nullable(isRatio),
  concepts: listOf(isConcept),
};
const isLesson = shape({
  ...lessonFields,
  judgment: nullable(isJudgment),
  learners: isNumber,
  repeated: nullable(isRatio),
  questions: isNumber,
  notAdvanced: nullable(isRatio),
});
export const isRate = isRatio;
export const isSource = nullable(oneOf("PROVIDED", "SIMULATED"));
export const isState = oneOf("NO_DATA", "NO_LESSON_INFO", "SMALL_SAMPLE", "SHORT_OBSERVATION", "NONE_SELECTED", "SELECTED");
export const isLessonReport = shape({
  courseTitle: nullable(isText),
  source: isSource,
  state: isState,
  items: listOf(isLesson),
});

export type Ratio = Shape<typeof isRatio>;
export type Concept = Shape<typeof isConcept>;
export type Lesson = Shape<typeof isLesson>;
export type LessonReport = Shape<typeof isLessonReport>;

/** 강의 목록의 한 줄 상태. SELECTED는 차시 수를 쓴다. */
export const STATE_NAMES: Record<Exclude<LessonReport["state"], "SELECTED">, string> = {
  NO_DATA: "학습 기록이 없어요",
  NO_LESSON_INFO: "차시별 자료가 없어요",
  SMALL_SAMPLE: "학습한 사람이 적어 비교하지 않았어요",
  SHORT_OBSERVATION: "자료 기간이 짧아 비교하지 않았어요",
  NONE_SELECTED: "따로 확인할 차시가 없어요",
};

/** 숫자 옆에 붙이는 자료 출처(화면계약_v2 §4). */
export function sourceName(source: Shape<typeof isSource>): string {
  if (source === null) return "자료 출처 표시 없음";
  return source === "PROVIDED" ? "제공받은 자료" : "연습용 가상 자료";
}

export const JUDGMENTS = { CHECK_FIRST: "먼저 확인할 차시", PROGRESS_CHANGE: "진도가 달라진 차시" } as const;

/** 먼저 확인할 차시가 없는 까닭. 문제가 없다는 뜻이 아니다. */
export const NOTHING_TO_CHECK: Record<LessonReport["state"], string> = {
  NO_DATA: "이 주까지 이 강의의 학습 기록이 없어요.",
  NO_LESSON_INFO: "이 자료에는 차시별 기록이 없어요.",
  SMALL_SAMPLE: "차시마다 학습한 사람이 적어 비교하지 않았어요.",
  SHORT_OBSERVATION: "학습을 시작한 지 일주일이 지난 사람이 아직 없어요.",
  NONE_SELECTED: "지금은 따로 확인할 차시가 없어요.",
  SELECTED: "다음 차시로 넘어가는 사람이 줄었지만, 질문이나 오답이 몰린 곳은 없어요.",
};
