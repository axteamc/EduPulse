import { type ReactNode, useEffect, useRef, useState } from "react";

/** 넓은 표와 긴 칩 줄. 스크롤바 대신 움직일 수 있는 방향에만 버튼을 보인다. */
export function ScrollX({ children }: { children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState({ left: false, right: false });

  useEffect(() => {
    const element = box.current;
    if (element === null) return;
    const measure = () => {
      const left = element.scrollLeft > 1;
      const right = element.scrollLeft + element.clientWidth < element.scrollWidth - 1;
      setRoom((before) => (before.left === left && before.right === right ? before : { left, right }));
    };
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    if (element.firstElementChild) observer.observe(element.firstElementChild);
    element.addEventListener("scroll", measure, { passive: true });
    return () => {
      observer.disconnect();
      element.removeEventListener("scroll", measure);
    };
  }, []);

  function move(direction: 1 | -1) {
    const element = box.current;
    element?.scrollBy({ left: direction * element.clientWidth * 0.8 });
  }

  return (
    <div className="relative min-w-0" data-testid="scroll-x">
      <div ref={box} className="scroll-x">
        <div className="w-max min-w-full">{children}</div>
      </div>
      {room.left && (
        <div className="scroll-side left-0">
          <button
            type="button"
            aria-label="왼쪽으로 넘기기"
            className="scroll-button"
            onClick={() => {
              move(-1);
            }}
          >
            <span aria-hidden="true">{"<"}</span>
          </button>
        </div>
      )}
      {room.right && (
        <div className="scroll-side right-0">
          <button
            type="button"
            aria-label="오른쪽으로 넘기기"
            className="scroll-button"
            onClick={() => {
              move(1);
            }}
          >
            <span aria-hidden="true">{">"}</span>
          </button>
        </div>
      )}
    </div>
  );
}
