import { useCallback, useEffect, useState } from "react";
import { api } from "../shared/api";

const toBytes = (key: string) => Uint8Array.from(atob(key.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
export type PushState = "loading" | "unsupported" | "install" | "blocked" | "off" | "on";
const isApple = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
export const installed = () => matchMedia("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone === true;

async function current(): Promise<PushState> {
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) return isApple() && !installed() ? "install" : "unsupported";
  if (Notification.permission === "denied") return "blocked";
  const worker = await navigator.serviceWorker.getRegistration();
  return (await worker?.pushManager.getSubscription()) ? "on" : "off";
}

/** Phone notifications: what is possible on this phone, and switching them on and off. */
export function usePush() {
  const [state, setState] = useState<PushState>("loading");
  useEffect(() => { current().then(setState, () => setState("unsupported")); }, []);
  const turnOn = useCallback(async () => {
    if ((await Notification.requestPermission()) !== "granted") return setState(await current());
    const worker = await navigator.serviceWorker.ready;
    const { key } = await api<{ key: string }>("/farmer/push/key");
    const target = (await worker.pushManager.getSubscription()) ?? (await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: toBytes(key) }));
    await api("/farmer/push", { body: target.toJSON() });
    setState("on");
  }, []);
  const turnOff = useCallback(async () => {
    await removePush();
    setState(await current());
  }, []);
  return { state, turnOn, turnOff };
}

export async function removePush() {
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) return;
  const target = await (await navigator.serviceWorker.getRegistration())?.pushManager.getSubscription();
  if (!target) return;
  await api("/farmer/push/remove", { body: { endpoint: target.endpoint } });      // without internet this fails, and everything stays as it was
  await target.unsubscribe().catch(() => undefined);
}

/** The phone keeps the subscription, the server may have lost it (or another farmer used this phone before). */
export async function refreshPush() {
  if ((await current()) !== "on") return;
  const target = await (await navigator.serviceWorker.getRegistration())?.pushManager.getSubscription();
  if (target) await api("/farmer/push", { body: target.toJSON() }).catch(() => undefined);
}
