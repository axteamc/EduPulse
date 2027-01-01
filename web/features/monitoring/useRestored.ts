import { useEffect } from "react";

/** 브라우저가 뒤로가기 캐시에서 화면을 되살리면 부른다. 이전 자료를 권한 확인 없이 남기지 않는다. */
export function useRestored(reload: () => void) {
  useEffect(() => {
    const restored = (event: PageTransitionEvent) => {
      if (event.persisted) reload();
    };
    window.addEventListener("pageshow", restored);
    return () => {
      window.removeEventListener("pageshow", restored);
    };
  }, [reload]);
}
