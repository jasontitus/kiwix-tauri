import { useEffect, useRef, useState } from "react";
import { api, capturePrivacyContext, isNative, isPrivacyContextCurrent, type PrivacyContext } from "../api";
import { t } from "../i18n";
import type { Book, LocalSwarmSeed } from "../types";
import { errorText, Modal } from "./UI";

type CancellationStatus = "withdrawn" | "alreadyShared" | "expired";
type Preparation = {
  privacy: PrivacyContext; id?: string; retired: boolean; gone?: boolean; timer?: number;
  cancellation?: Promise<CancellationStatus>; acknowledgement?: Promise<boolean>;
};

async function revoke(preparation: Preparation): Promise<CancellationStatus | undefined> {
  window.clearTimeout(preparation.timer);
  if (preparation.gone) return "expired";
  preparation.retired = true;
  // Do not race an in-flight handoff. Both true (accepted) and false (gone)
  // are final. Only a rejected handoff can still own something to cancel.
  if (preparation.acknowledgement) {
    try { return await preparation.acknowledgement ? "alreadyShared" : "expired"; } catch { /* release below */ }
  }
  if (preparation.id && !preparation.cancellation) {
    preparation.cancellation = api<unknown>("localswarm_cancel_seed_preparation", { preparationId: preparation.id }).then<CancellationStatus>((status) => {
      if (status === "withdrawn" || status === "alreadyShared" || status === "expired") return status;
      throw new Error(t("That action did not finish. Try again."));
    }).catch((error) => {
      preparation.cancellation = undefined;
      throw error;
    });
  }
  return preparation.cancellation;
}

/** The generated credential belongs only to this confirmation, never to polled status or a book record. */
export default function ShareBookDialog({ book, onCancel, onShared }: {
  book: Book; onCancel: () => void; onShared: () => void;
}) {
  const [protectedOffer, setProtectedOffer] = useState(false);
  const [shareCode, setShareCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [handoff, setHandoff] = useState(false);
  const [acceptedOffer, setAcceptedOffer] = useState<Preparation | null>(null);
  const active = useRef<Preparation | null>(null);
  const alive = useRef(true);
  const dismiss = useRef(onCancel);
  dismiss.current = onCancel;
  useEffect(() => {
    alive.current = true;
    // A page restored from the back/forward cache must not redisplay a code.
    // Native also retires unaccepted offers when its window is backgrounded.
    const leave = () => {
      const preparation = active.current;
      active.current = null;
      setShareCode("");
      if (preparation) void revoke(preparation).catch(() => {});
      dismiss.current();
    };
    const background = () => { if (document.hidden) leave(); };
    window.addEventListener("pagehide", leave);
    if (isNative) document.addEventListener("visibilitychange", background);
    return () => {
      window.removeEventListener("pagehide", leave);
      if (isNative) document.removeEventListener("visibilitychange", background);
      alive.current = false;
      const preparation = active.current;
      active.current = null;
      if (preparation) void revoke(preparation).catch(() => {});
    };
  }, []);
  function expired(preparation: Preparation) {
    window.clearTimeout(preparation.timer);
    preparation.gone = true;
    preparation.retired = true;
    if (!alive.current || active.current !== preparation) return;
    active.current = null;
    setShareCode("");
    setBusy(false);
    setHandoff(true);
    setError(t("This sharing request has expired. Choose the book again."));
  }
  function renewBrowserLease(preparation: Preparation) {
    if (isNative || !alive.current || active.current !== preparation || preparation.retired) return;
    preparation.timer = window.setTimeout(async () => {
      try {
        const live = await api<boolean>("localswarm_renew_seed_preparation", { preparationId: preparation.id });
        if (live === false && !preparation.acknowledgement && !preparation.retired) { expired(preparation); return; }
      } catch { /* A lost response is not proof that native released the offer. */ }
      renewBrowserLease(preparation);
    }, 10_000);
  }
  async function accept(preparation: Preparation) {
    if (!preparation.id || preparation.retired || preparation.acknowledgement) return;
    setHandoff(true);
    setShareCode("");
    setBusy(true);
    setError("");
    try {
      preparation.acknowledgement = api<boolean>("localswarm_acknowledge_seed_preparation", { preparationId: preparation.id },
        () => alive.current && active.current === preparation && !preparation.retired && isPrivacyContextCurrent(preparation.privacy));
      const accepted = await preparation.acknowledgement;
      if (!alive.current || active.current !== preparation) return;
      if (accepted === true) {
        window.clearTimeout(preparation.timer);
        active.current = null;
        if (isPrivacyContextCurrent(preparation.privacy)) onShared();
        else onCancel();
      } else expired(preparation);
    } catch (value) {
      preparation.acknowledgement = undefined;
      if (!alive.current || active.current !== preparation) return;
      if (!isPrivacyContextCurrent(preparation.privacy)) {
        active.current = null;
        void revoke(preparation).catch(() => {});
        onCancel();
      } else setError(errorText(value));
    } finally {
      if (alive.current) setBusy(false);
    }
  }
  async function share(event: React.FormEvent) {
    event.preventDefault();
    const privacy = capturePrivacyContext();
    if (!privacy || privacy.privateMode || privacy.readOnly || active.current || shareCode) return;
    const preparation: Preparation = { privacy, retired: false };
    active.current = preparation;
    const current = () => alive.current && active.current === preparation && !preparation.retired && isPrivacyContextCurrent(privacy);
    setBusy(true);
    setError("");
    try {
      // Reserve first: even if dismissed during this IPC, we learn the ID
      // and release it without ever submitting the archive for publication.
      preparation.id = await api<string>("localswarm_begin_seed_preparation", {}, current);
      if (!current()) { await revoke(preparation); return; }
      renewBrowserLease(preparation);
      const result = await api<LocalSwarmSeed & { shareCode?: string }>("localswarm_seed", {
        preparationId: preparation.id, bookId: book.id, installationId: book.installationId,
        protected: protectedOffer, privacyGeneration: privacy.generation,
      }, current);
      if (!current()) { await revoke(preparation); return; }
      if (!protectedOffer) { await accept(preparation); return; }
      if (!result?.locked || typeof result.shareCode !== "string" || result.shareCode.length !== 8 || /[^0-9]/.test(result.shareCode))
        throw new Error(t("No share code was returned. Stop sharing this book and try again."));
      setShareCode(result.shareCode);
    } catch (value) {
      if (!current()) { await revoke(preparation).catch(() => {}); return; }
      setError(errorText(value));
      try {
        await revoke(preparation);
        if (active.current === preparation) active.current = null;
      } catch (cancelError) {
        if (alive.current) setError(errorText(cancelError));
      }
    } finally {
      if (alive.current && (!active.current || active.current === preparation)) setBusy(false);
    }
  }
  async function stopAccepted() {
    if (!acceptedOffer?.id || busy) return;
    if (!isPrivacyContextCurrent(acceptedOffer.privacy)) { onCancel(); return; }
    setBusy(true);
    setError("");
    try {
      const stopped = await api<boolean>("localswarm_stop_accepted_seed_preparation", { preparationId: acceptedOffer.id },
        () => alive.current && isPrivacyContextCurrent(acceptedOffer.privacy));
      if (!alive.current) return;
      if (stopped || !isPrivacyContextCurrent(acceptedOffer.privacy)) onCancel();
      else {
        setAcceptedOffer(null);
        setError(t("This sharing request has expired. Choose the book again."));
      }
    } catch (value) { if (alive.current) setError(errorText(value)); }
    finally { if (alive.current) setBusy(false); }
  }
  async function close() {
    const preparation = active.current;
    if (preparation && shareCode) { await accept(preparation); return; }
    if (preparation?.acknowledgement) return;
    if (preparation) {
      let result: CancellationStatus | undefined;
      try { result = await revoke(preparation); }
      catch (value) { if (alive.current) setError(errorText(value)); return; }
      if (active.current !== preparation) return;
      if (result === "alreadyShared" && isPrivacyContextCurrent(preparation.privacy)) {
        active.current = null; // No page cleanup may withdraw an accepted offer.
        setAcceptedOffer(preparation);
        setHandoff(true);
        setError("");
        return;
      }
      active.current = null;
    }
    if (alive.current) onCancel();
  }
  return <Modal title={shareCode ? t("Share code") : t("Share “{name}”?", { name: book.title })} onClose={close}>
    {handoff ? <>
      {acceptedOffer && <p role="status">{t("This book was already shared. Close to keep sharing, or stop this offer.")}</p>}
      {busy && !acceptedOffer && <p role="status">{t("Confirming the share…")}</p>}
      {error && <p className="inline-error" role="alert">{error}</p>}
      <div className="modal-actions">
        <button type="button" disabled={busy} onClick={close}>{active.current ? t("Cancel") : t("Close")}</button>
        {acceptedOffer && <button type="button" className="primary" disabled={busy} onClick={stopAccepted}>{t("Stop this offer")}</button>}
        {active.current && <button type="button" className="primary" disabled={busy || active.current.retired} onClick={() => { if (active.current) void accept(active.current); }}>{t("Retry")}</button>}
      </div>
    </> : shareCode ? <>
      <p>{t("Read this code to the recipient. It will not be shown again after you close this dialog.")}</p>
      <p className="localswarm-share-code" dir="ltr"><output aria-live="off" aria-label={t("Share code: {digits}", { digits: [...shareCode].join(" ") })}>{shareCode.slice(0, 4)} {shareCode.slice(4)}</output></p>
      <div className="modal-actions"><button type="button" className="primary" autoFocus disabled={busy} onClick={close}>{t("Done")}</button></div>
    </> : <form onSubmit={share} className="localswarm-seed-confirm" aria-busy={busy}>
      <p>{t("This book will be available to nearby devices until you stop sharing. Only share content you have permission to distribute.")}</p>
      <label className="check-field"><input type="checkbox" checked={protectedOffer} disabled={busy} onChange={(event) => setProtectedOffer(event.target.checked)} />{t("Require a share code")}</label>
      <p className="muted">{protectedOffer ? t("You’ll get an eight-digit code to give to the recipient. Both devices need an up-to-date app.") : t("Anyone nearby can download this book without a code.")}</p>
      {protectedOffer && <p className="muted">{t("The code protects only this share. If Share all is on, this book is also available without a code.")}</p>}
      {error && <p className="inline-error" role="alert">{error}</p>}
      {busy && <p role="status">{t("Preparing the book to share…")}</p>}
      <div className="modal-actions"><button type="button" onClick={close}>{t("Cancel")}</button><button type="submit" className="primary" disabled={busy || !!active.current}>{t("Share book")}</button></div>
    </form>}
  </Modal>;
}
