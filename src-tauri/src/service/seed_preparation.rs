// SPDX-License-Identifier: GPL-3.0-or-later
//! One pending selected-book dialog per window. The same token stops hashing
//! and withdraws an already-published offer until the UI accepts delivery.
use super::*;
use tokio_util::sync::CancellationToken;

const EXPIRED: &str = "This sharing request has expired. Choose the book again.";

#[derive(PartialEq)]
enum Phase { Reserved, Preparing, Published }

pub(super) struct Preparation { id: Uuid, token: CancellationToken, phase: Phase }
impl Preparation {
    pub(super) fn cancel(&self) { self.token.cancel(); }
}

impl Service {
    pub(super) fn begin_seed_preparation(&self, label: &str) -> Result<Uuid, String> {
        #[cfg(mobile)]
        let _foreground = {
            let state = self.mobile.state.lock().map_err(|_| "Mobile lifecycle unavailable")?;
            if !(state.active && state.desired_active && !state.inactive) || self.mobile_terminal() {
                return Err("Return to the foreground before starting a LocalSwarm operation".into());
            }
            state
        };
        let _active = self.active_window_guard(label)?;
        let mut pending = self.seed_preparations.lock().unwrap_or_else(|e| e.into_inner());
        let (_, token) = self.localswarm_admission_token(None)?;
        // No accumulating handles after an interrupted IPC or webview reload.
        if pending.len() >= 32 && !pending.contains_key(label) { return Err("Close another sharing dialog and try again.".into()); }
        let id = Uuid::new_v4();
        let preparation = Preparation { id, token, phase: Phase::Reserved };
        if let Some(old) = pending.insert(label.into(), preparation) { old.token.cancel(); }
        Ok(id)
    }

    pub(super) fn claim_seed_preparation(&self, label: &str, id: Uuid, manager: &LocalSwarmManager) -> Result<CancellationToken, String> {
        let mut pending = self.seed_preparations.lock().unwrap_or_else(|e| e.into_inner());
        let entry = pending.get_mut(label).filter(|e| e.id == id && e.phase == Phase::Reserved && !e.token.is_cancelled()).ok_or(EXPIRED)?;
        // From hashing onward, both this window and manager-wide sharing
        // retirement own cancellation of the same token.
        entry.token = manager.sharing_cancel_token();
        entry.phase = Phase::Preparing;
        Ok(entry.token.clone())
    }

    #[cfg(all(test, desktop))]
    pub(crate) fn seed_preparation_in_progress(&self, label: &str, id: Uuid) -> bool {
        self.seed_preparations.lock().unwrap_or_else(|e| e.into_inner()).get(label)
            .is_some_and(|e| e.id == id && e.phase == Phase::Preparing && !e.token.is_cancelled())
    }

    pub(super) fn seed_prepared(&self, label: &str, id: Uuid) -> Result<(), String> {
        let mut pending = self.seed_preparations.lock().unwrap_or_else(|e| e.into_inner());
        let entry = pending.get_mut(label).filter(|e| e.id == id && e.phase == Phase::Preparing && !e.token.is_cancelled()).ok_or(EXPIRED)?;
        entry.phase = Phase::Published;
        Ok(())
    }

    #[cfg(any(desktop, test))]
    pub(crate) fn seed_preparation_live(&self, label: &str, id: Uuid) -> bool {
        let pending = self.seed_preparations.lock().unwrap_or_else(|e| e.into_inner());
        if pending.get(label).is_some_and(|entry| entry.id == id && !entry.token.is_cancelled()) {
            return true;
        }
        self.accepted_seed_preparations.lock().unwrap_or_else(|e| e.into_inner())
            .get(&id).is_some_and(|(owner, token)| owner == label && !token.is_cancelled())
    }

    pub(super) fn accept_seed_preparation(&self, label: &str, id: Uuid) -> bool {
        let mut pending = self.seed_preparations.lock().unwrap_or_else(|e| e.into_inner());
        let mut receipts = self.accepted_seed_preparations.lock().unwrap_or_else(|e| e.into_inner());
        receipts.retain(|_, (_, token)| !token.is_cancelled());
        if receipts.get(&id).is_some_and(|(owner, _)| owner == label) { return true; }
        if !pending.get(label).is_some_and(|e| e.id == id && e.phase == Phase::Published && !e.token.is_cancelled()) { return false; }
        let accepted = pending.remove(label).expect("published preparation still locked");
        // The exact offer's lifetime, not its share code. Only live offers
        // survive pruning; the manager bounds concurrent offers.
        receipts.insert(id, (label.into(), accepted.token));
        true
    }

    pub(crate) fn cancel_seed_preparation(&self, label: &str, id: Option<Uuid>) -> &'static str {
        let mut pending = self.seed_preparations.lock().unwrap_or_else(|e| e.into_inner());
        if pending.get(label).is_some_and(|e| id.is_none_or(|id| id == e.id)) {
            let entry = pending.remove(label).expect("matching preparation still locked");
            entry.token.cancel();
            return "withdrawn";
        }
        if let Some(id) = id {
            let receipts = self.accepted_seed_preparations.lock().unwrap_or_else(|e| e.into_inner());
            if receipts.get(&id).is_some_and(|(owner, token)| owner == label && !token.is_cancelled()) {
                return "alreadyShared";
            }
        }
        "expired"
    }

    pub(crate) fn stop_accepted_seed_preparation(&self, label: &str, id: Uuid) -> bool {
        let mut receipts = self.accepted_seed_preparations.lock().unwrap_or_else(|e| e.into_inner());
        if !receipts.get(&id).is_some_and(|(owner, _)| owner == label) { return false; }
        let (_, token) = receipts.remove(&id).expect("matching receipt still locked");
        if token.is_cancelled() { return false; }
        token.cancel();
        true
    }
}

pub(super) fn preparation_id(args: &Value) -> Result<Uuid, String> {
    Uuid::parse_str(text(args, "preparationId")?).map_err(|_| EXPIRED.into())
}
