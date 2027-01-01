import { Component, type ReactNode } from "react";

interface Props {
  children: ReactNode;
}

/** 화면 코드가 실패해도 빈 화면 대신 이유와 다음 행동을 보인다. */
export class ErrorBoundary extends Component<Props, { failed: boolean }> {
  override state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  override render() {
    if (!this.state.failed) return this.props.children;
    return (
      <main role="alert" className="flex flex-col items-start gap-4 p-6 text-lead">
        <p>화면을 여는 중에 문제가 생겼어요. 새로고침한 뒤 다시 로그인해 주세요.</p>
        <button
          type="button"
          className="btn"
          onClick={() => {
            window.location.reload();
          }}
        >
          새로고침
        </button>
      </main>
    );
  }
}
