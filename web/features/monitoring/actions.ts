/** 감사 기록의 action을 사람이 읽는 말로 바꾼다. 모르는 값은 그대로 보인다. */
const ACTIONS = new Map([
  ["CREATE", "초안을 만들었어요"],
  ["EDIT", "글을 고쳤어요"],
  ["SUBMIT", "승인을 요청했어요"],
  ["APPROVE", "승인했어요"],
  ["REJECT", "수정을 요청했어요"],
  ["CLONE", "고쳐서 다시 쓰기 시작했어요"],
  ["QUEUE", "보내기를 눌렀어요"],
  ["RETRY", "다시 보내기를 눌렀어요"],
  ["RECONCILE", "도착 여부를 확인했어요"],
  ["ACCEPTED", "보냈어요"],
  ["FAILED", "보내지 못했어요"],
  ["UNKNOWN", "도착했는지 알 수 없어요"],
]);

export const actionName = (action: string) => ACTIONS.get(action) ?? action;
