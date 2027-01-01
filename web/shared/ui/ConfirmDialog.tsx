import { useLayoutEffect, useRef } from "react";

export interface Question {
  title: string;
  /** 대상과 현재 버전. */
  target: string;
  /** 실행한 뒤 달라지는 것. */
  result: string;
  /** 실행 버튼의 동사. */
  verb: string;
}

interface Props {
  question: Question;
  sending: boolean;
  onConfirm: () => void;
  onClose: () => void;
}

/** 되돌릴 수 없는 동작의 확인 창(EP-08). 닫히면 브라우저가 연 버튼으로 초점을 돌린다. */
export function ConfirmDialog({ question, sending, onConfirm, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useRef<HTMLHeadingElement>(null);

  useLayoutEffect(() => {
    const element = dialog.current;
    element?.showModal();
    title.current?.focus();
    return () => {
      element?.close();
    };
  }, []);

  return (
    <dialog
      ref={dialog}
      aria-labelledby="confirm-title"
      className="dialog"
      onCancel={(event) => {
        // 여닫기는 상태로만 한다. 보내는 중에는 결과를 알 때까지 닫지 않는다.
        event.preventDefault();
        if (!sending) onClose();
      }}
    >
      <h2 id="confirm-title" ref={title} tabIndex={-1} className="font-kr text-h3 font-medium tracking-krt">
        {question.title}
      </h2>
      <p className="max-h-60 overflow-y-auto rounded-xs border border-line bg-tile p-2.5 text-meta whitespace-pre-wrap">
        {question.target}
      </p>
      <p className="text-ui">{question.result}</p>
      <div className="flex justify-end gap-1.5">
        <button type="button" className="btn" disabled={sending} onClick={onClose}>
          취소
        </button>
        <button type="button" className="btn primary" disabled={sending} onClick={onConfirm}>
          {question.verb}
        </button>
      </div>
    </dialog>
  );
}
