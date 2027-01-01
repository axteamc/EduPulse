import { createContext, use } from "react";
import type { Session } from "../auth/session.ts";
import type { UnsavedStore } from "../../shared/unsaved.ts";
import type { RecipientLoad } from "../../shared/reports/useRecipient.ts";
import type { DeliveryApi } from "./api.ts";

/** 발송 패널이 앱 틀에서 받는 것. 패널의 props는 고정된 경계 `{report, onRefresh}`만 둔다(PROJECT §3). */
interface DeliveryServices {
  api: DeliveryApi;
  /** 상세가 받아 둔 수신처. */
  recipients: RecipientLoad;
  /** 상세가 최신 리포트를 받지 못했다. */
  refreshFailed: boolean;
  session: Session;
  unsaved: UnsavedStore;
}

export const DeliveryContext = createContext<DeliveryServices | null>(null);

export function useDeliveryServices(): DeliveryServices {
  const services = use(DeliveryContext);
  if (services === null) throw new Error("DeliveryContext가 없다");
  return services;
}
