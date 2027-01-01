/** 누른 버튼이 사라지거나 비활성이 될 때 초점을 다음 자리로 옮긴다. */

let placed: Element | null = null;

/**
 * 사람이 고른 자리가 아니면 참이다. 문서나 제목처럼 Tab으로 갈 수 없는 곳, 비활성이 된 버튼,
 * placeFocus가 옮긴 뒤 아직 쓰지 않은 자리가 그렇다.
 */
export function isFocusFree(): boolean {
  const active = document.activeElement;
  if (!(active instanceof HTMLElement)) return true;
  return active.tabIndex < 0 || active.matches(":disabled") || active === placed;
}

/** 앞자리에서 누르고 있던 Enter의 자동 반복은 새 자리에 들어가지 않는다. */
export function placeFocus(target: HTMLElement | null) {
  if (target === null) return;
  target.focus();
  placed = target;
  const own = new AbortController();
  const { signal } = own;
  const release = () => {
    if (placed === target) placed = null;
    own.abort();
  };
  const held = new AbortController();
  target.addEventListener("blur", release, { signal });
  target.addEventListener("input", release, { signal });
  target.addEventListener(
    "keydown",
    (event) => {
      if (event.key === "Enter" && event.repeat) event.preventDefault();
      else held.abort();
    },
    { signal: AbortSignal.any([signal, held.signal]) },
  );
}
