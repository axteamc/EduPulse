import { isNumber, isText, listOf, nullable, type Shape, shape } from "../../shared/http/shape.ts";
import { isJudgment, isSource, isState } from "./lessons.ts";

/** 이번 주 확인할 것(OpenAPI Home). */
export const isHome = shape({
  weekStart: nullable(isText),
  batchId: nullable(isText),
  source: isSource,
  state: isState,
  selected: listOf(
    shape({
      courseId: isText,
      courseTitle: isText,
      lessonId: isText,
      title: isText,
      position: isNumber,
      judgment: isJudgment,
    }),
  ),
  pendingApprovals: isNumber,
});
export type Home = Shape<typeof isHome>;
