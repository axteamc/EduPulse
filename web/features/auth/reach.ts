/** 교육자가 보고 담당(기관 전체 배정)인지 본인 배정에서 찾는다. 서버 권한이 최종 판정이다. */

import type { Request } from "../../shared/http/client.ts";
import { createOrgApi } from "../../shared/http/orgApi.ts";
import { isText, nullable, type Page, pageOf, type Shape, shape } from "../../shared/http/shape.ts";
import { seoulDate } from "../monitoring/period.ts";

const isAssignment = shape({
  accountId: isText,
  courseId: nullable(isText),
  startOn: isText,
  endOn: nullable(isText),
});
type Assignment = Shape<typeof isAssignment>;

export async function isLead(request: Request, orgId: string, actorId: string, signal: AbortSignal): Promise<boolean> {
  const { get } = createOrgApi(request, orgId);
  const today = seoulDate(new Date());
  let cursor: string | null = null;
  do {
    const page: Page<Assignment> = await get(pageOf(isAssignment), "/assignments", { limit: "100", cursor }, signal);
    // 종료일 당일부터 무효다.
    const found = page.items.some(
      ({ accountId, courseId, startOn, endOn }) =>
        accountId === actorId && courseId === null && startOn <= today && (endOn === null || today < endOn),
    );
    if (found) return true;
    cursor = page.nextCursor;
  } while (cursor !== null);
  return false;
}
