import { useEffect, useMemo, useState } from "react";
import type { Load } from "../../shared/http/useLoad.ts";
import { usePolling } from "../../shared/http/usePolling.ts";
import type { Report } from "../../shared/reports/api.ts";
import type { Delivery, DeliveryApi } from "./api.ts";

export const moving = ({ state }: Delivery) => state === "QUEUED" || state === "SENDING";

/** 어느 리포트 버전에서 확인한 발송인가. 버전이 바뀌면 다시 받는다. */
interface Checked {
  version: number;
  delivery: Delivery;
}
const finished = ({ delivery }: Checked) => !moving(delivery);

/** 발송 결과가 리포트에 반영된 시각. 아직이면 0이다. */
function decidedAt(delivery: Delivery): number {
  const times = [delivery.acceptedAt, delivery.attempts.at(-1)?.endedAt ?? null];
  return Math.max(0, ...times.map((time) => (time === null ? 0 : Date.parse(time))));
}

/** 미접수로 대사한 발송인가. 응답에 대사 시각이 없어 리포트보다 새로운지 알 수 없다. */
const reconciledFailure = ({ state, attempts }: Delivery) =>
  state === "FAILED" && attempts.at(-1)?.outcome === "UNKNOWN";

/**
 * 리포트의 발송 상태. 다시 받는 동안에는 이전 값을 보이고, 받지 못하면 지난 결과라 버린다.
 * since는 내 요청으로 바뀐 버전이다. 그보다 앞선 버전에서 확인한 값은 지난 결과라 쓰지 않는다.
 */
export function useDelivery(api: DeliveryApi, report: Report, since: number, onRefresh: () => void) {
  const { deliveryId: id, version, updatedAt } = report;
  const load = useMemo<Load<Checked> | null>(
    () => (id === null ? null : async (signal) => ({ version, delivery: await api.delivery(id, signal) })),
    [api, id, version],
  );
  const { data, stopped, error, resume } = usePolling(load, finished);
  /** 마지막으로 받은 상태와 그때의 리포트. */
  const [last, setLast] = useState<{ checked: Checked; report: Report } | null>(null);
  if (data !== null && data !== last?.checked) setLast({ checked: data, report });
  if (data === null && stopped && last !== null) setLast(null);

  // 결과가 리포트보다 새로우면 화면의 버전이 낡았다. 최신 리포트를 받기 전에는 행동을 막는다.
  const behind = data !== null && decidedAt(data.delivery) > Date.parse(updatedAt);
  // 이 상태를 확인한 뒤에 새로 받은 리포트가 있어야 버전을 믿는다.
  const unsure = data !== null && reconciledFailure(data.delivery) && (last?.checked !== data || last.report === report);
  useEffect(() => {
    if (behind || unsure) onRefresh();
  }, [behind, unsure, data, onRefresh]);

  const shown = data ?? last?.checked ?? null;
  return {
    delivery: shown !== null && shown.version >= since ? shown.delivery : null,
    ready: data !== null && version >= since && !behind && !unsure,
    stopped,
    error,
    resume,
  };
}
