// SPDX-License-Identifier: GPL-3.0-or-later
//! Headless documents lack native window-close notifications. A selected offer
//! remains owned by a renewable document lease until its explicit handoff.
use crate::service::Service;
use serde_json::{json, Value};
use std::{collections::HashMap, future::Future, pin::Pin, sync::{Arc, Mutex}, time::Duration};
use tokio::{sync::{Notify, OwnedSemaphorePermit, Semaphore}, time::Instant};
use uuid::Uuid;

const BEGIN: &str = "localswarm_begin_seed_preparation";
const SEED: &str = "localswarm_seed";
const RENEW: &str = "localswarm_renew_seed_preparation";
const ACK: &str = "localswarm_acknowledge_seed_preparation";
const CANCEL: &str = "localswarm_cancel_seed_preparation";
const STOP_ACCEPTED: &str = "localswarm_stop_accepted_seed_preparation";
const TTL: Duration = Duration::from_secs(60);
const CAPACITY: usize = 32;
const EXPIRED: &str = "This sharing request has expired. Choose the book again.";

#[derive(Clone, Copy, Eq, Hash, PartialEq)]
struct Handle { owner: Uuid, id: Uuid }
impl Handle {
    fn encode(self) -> String { format!("{}.{}", self.owner.simple(), self.id.simple()) }
    fn parse(args: &Value) -> Result<Self, String> {
        let (owner, id) = args.get("preparationId").and_then(Value::as_str)
            .and_then(|s| s.split_once('.')).ok_or(EXPIRED)?;
        let component = |s: &str| {
            if s.len() != 32 || !s.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) { return None; }
            Uuid::parse_str(s).ok()
        };
        Ok(Self { owner: component(owner).ok_or(EXPIRED)?, id: component(id).ok_or(EXPIRED)? })
    }
}
// Neither a native Tauri window label nor a caller-selectable label. The
// handle contains no share code. Both random components must match at native.
fn owner_label(shell: Uuid, owner: Uuid) -> String { format!("headless seed {} {}", shell.simple(), owner.simple()) }

struct Lease { deadline: Instant, _slot: OwnedSemaphorePermit }
pub(super) struct PreviewSeeds {
    service: Arc<Service>,
    shell: Uuid,
    slots: Arc<Semaphore>,
    leases: Mutex<HashMap<Handle, Lease>>,
    changed: Notify,
}
impl PreviewSeeds {
    // Keep the large native command table future out of the Axum handler's
    // inline state, including when the HTTP waiter disappears.
    fn forward<'a>(&self, command: &'a str, args: Value) -> Pin<Box<impl Future<Output = Result<Value, String>> + Send + 'a>> {
        Box::pin(self.service.clone().dispatch(command, args))
    }
    pub(super) fn new(service: Arc<Service>) -> Arc<Self> {
        Arc::new(Self { service, shell: Uuid::new_v4(), slots: Arc::new(Semaphore::new(CAPACITY)), leases: Mutex::new(HashMap::new()), changed: Notify::new() })
    }
    fn expire(&self, now: Instant) -> Option<Instant> {
        let mut leases = self.leases.lock().unwrap_or_else(|e| e.into_inner());
        leases.retain(|key, lease| {
            if lease.deadline > now { return true; }
            // Remove and revoke as one operation with respect to renew, ack
            // and seed routing. Native cancellation never withdraws a receipt.
            self.service.cancel_seed_preparation(&owner_label(self.shell, key.owner), Some(key.id));
            false
        });
        leases.values().map(|lease| lease.deadline).min()
    }
    pub(super) async fn watch(&self) {
        loop {
            match self.expire(Instant::now()) {
                None => self.changed.notified().await,
                Some(deadline) => tokio::select! { _ = tokio::time::sleep_until(deadline) => {}, _ = self.changed.notified() => {} },
            }
        }
    }
    async fn begin(self: &Arc<Self>) -> Result<Value, String> {
        let now = Instant::now();
        self.expire(now);
        let deadline = now + TTL;
        let slot = self.slots.clone().try_acquire_owned().map_err(|_| "Close another sharing dialog and try again.")?;
        let registry = self.clone();
        // Service::dispatch detaches accepted mutations. A disconnected POST
        // must not detach native Begin without also installing its expiry.
        tokio::spawn(async move {
            let owner = Uuid::new_v4();
            let label = owner_label(registry.shell, owner);
            let result = registry.forward(BEGIN, json!({"__windowLabel":label})).await?;
            let id = serde_json::from_value::<Uuid>(result).map_err(|_| {
                registry.service.cancel_seed_preparation(&label, None);
                "Invalid sharing preparation response"
            })?;
            let handle = Handle { owner, id };
            if Instant::now() >= deadline {
                registry.service.cancel_seed_preparation(&label, Some(id));
                return Err(EXPIRED.into());
            }
            registry.leases.lock().unwrap_or_else(|e| e.into_inner()).insert(handle, Lease { deadline, _slot: slot });
            registry.changed.notify_one();
            Ok(json!(handle.encode()))
        }).await.map_err(|_| "Sharing preparation stopped")?
    }
    pub(super) async fn dispatch(self: &Arc<Self>, command: &str, mut args: Value) -> Result<Value, String> {
        match command {
            BEGIN => return self.begin().await,
            RENEW | CANCEL | ACK | SEED | STOP_ACCEPTED => {},
            _ => return self.forward(command, args).await,
        }
        let key = Handle::parse(&args)?;
        let label = owner_label(self.shell, key.owner);
        {
            let mut leases = self.leases.lock().unwrap_or_else(|e| e.into_inner());
            let now = Instant::now();
            if leases.get(&key).is_some_and(|lease| lease.deadline <= now) {
                self.service.cancel_seed_preparation(&label, Some(key.id));
                leases.remove(&key);
            }
            match command {
                CANCEL => {
                    leases.remove(&key);
                    return Ok(json!(self.service.cancel_seed_preparation(&label, Some(key.id))));
                }
                RENEW => {
                    let live = self.service.seed_preparation_live(&label, key.id);
                    if live {
                        // Once acknowledged, only the native active receipt
                        // survives; a lost acknowledgement can still be retried.
                        if let Some(lease) = leases.get_mut(&key) { lease.deadline = now + TTL; }
                    } else if leases.remove(&key).is_some() {
                        self.service.cancel_seed_preparation(&label, Some(key.id));
                    }
                    return Ok(Value::Bool(live));
                }
                SEED if !leases.contains_key(&key) => return Err(EXPIRED.into()),
                // ACK retries and deliberate withdrawal may have no lease:
                // native still checks the exact live receipt and its owner.
                _ => {},
            }
        }
        args["preparationId"] = json!(key.id);
        args["__windowLabel"] = Value::String(label);
        let result = self.forward(command, args).await?;
        if command == ACK && result == Value::Bool(true) {
            self.leases.lock().unwrap_or_else(|e| e.into_inner()).remove(&key);
        }
        Ok(result)
    }
}
impl Drop for PreviewSeeds {
    fn drop(&mut self) {
        for (key, _) in self.leases.get_mut().unwrap_or_else(|e| e.into_inner()).drain() {
            self.service.cancel_seed_preparation(&owner_label(self.shell, key.owner), Some(key.id));
        }
    }
}

#[cfg(all(test, desktop))]
mod tests {
    use super::*;
    use crate::server::{preview_request, PreviewState};
    use axum::{body::{to_bytes, Bytes}, extract::State, http::{HeaderMap, Method, StatusCode, Uri}};

    async fn api(state: &PreviewState, command: &str, args: Value) -> Result<Value, String> {
        let mut headers = HeaderMap::new();
        headers.insert("host", state.host.parse().unwrap());
        headers.insert("origin", state.origin.parse().unwrap());
        headers.insert("authorization", format!("Bearer {}", state.token).parse().unwrap());
        let body = Bytes::from(serde_json::to_vec(&json!({ "command":command, "args":args })).unwrap());
        let response = preview_request(State(state.clone()), Method::POST, Uri::from_static("/api"), headers, body).await;
        let ok = response.status() == StatusCode::OK;
        if ok { assert_eq!(response.headers()["cache-control"], "no-store"); }
        let result: Value = serde_json::from_slice(&to_bytes(response.into_body(), 512 * 1024).await.unwrap()).unwrap();
        if ok { Ok(result["result"].clone()) } else { Err(result["error"].to_string()) }
    }
    fn state(service: Arc<Service>) -> PreviewState {
        PreviewState { seeds: PreviewSeeds::new(service), token: "test-token".into(), host: "shell.localhost".into(), origin: "http://shell.localhost".into() }
    }
    fn args(handle: &Value) -> Value { json!({ "preparationId":handle }) }

    fn selected() -> (tempfile::TempDir, PreviewState, Value) {
        let profile = tempfile::tempdir().unwrap();
        let service = Service::new(profile.path().to_owned(), false, false).unwrap();
        let archive = profile.path().join("selected.zim");
        std::fs::copy(std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/small.zim"), &archive).unwrap();
        service.import_paths(vec![archive.to_string_lossy().into_owned()], false).unwrap();
        let book = service.store.read().unwrap().books[0].clone();
        let selection = json!({"bookId":book.metadata.id,"installationId":book.installation_id,"protected":true});
        (profile, state(service), selection)
    }

    #[test]
    fn preview_document_lease_retires_in_flight_manifest_preparation() {
        tokio::runtime::Builder::new_current_thread().enable_all().max_blocking_threads(1)
            .build().unwrap().block_on(async {
                let (_profile, state, mut selection) = selected();
                // Initialise the manager before occupying the manifest worker.
                api(&state, "localswarm_discovery", json!({"enabled":false,"privacyGeneration":state.seeds.service.launch_generation()})).await.unwrap();
                let handle = api(&state, BEGIN, json!({})).await.unwrap();
                let key = Handle::parse(&args(&handle)).unwrap();
                let label = owner_label(state.seeds.shell, key.owner);
                let (release, hold) = std::sync::mpsc::channel::<()>();
                let (entered, ready) = tokio::sync::oneshot::channel();
                let worker = tokio::task::spawn_blocking(move || { let _ = entered.send(()); let _ = hold.recv(); });
                ready.await.unwrap();
                selection["preparationId"] = handle.clone();
                let client = state.clone();
                let seed = tokio::spawn(async move { api(&client, SEED, selection).await });
                tokio::time::timeout(Duration::from_secs(3), async {
                    while !state.seeds.service.seed_preparation_in_progress(&label, key.id) { tokio::task::yield_now().await; }
                }).await.expect("did not reach claimed manifest preparation");
                state.seeds.expire(Instant::now() + TTL);
                drop(release);
                worker.await.unwrap();
                assert!(seed.await.unwrap().is_err());
                assert_eq!(api(&state, ACK, args(&handle)).await.unwrap(), false);
                let status = api(&state, "localswarm_status", json!({})).await.unwrap();
                assert_eq!(status["seeds"], json!([]));
                state.seeds.service.shutdown().await.unwrap();
            });
    }

    #[tokio::test]
    async fn preview_document_lease_expires_published_offer_but_not_an_accepted_offer() {
        let (_profile, state, selection_args) = selected();
        let selection = |handle: &Value| {
            let mut args = selection_args.clone();
            args["preparationId"] = handle.clone();
            args["__windowLabel"] = json!("main");
            args
        };

        let lost = api(&state, BEGIN, json!({})).await.unwrap();
        let key = Handle::parse(&args(&lost)).unwrap();
        let offer = api(&state, SEED, selection(&lost)).await.unwrap();
        assert!(offer["shareCode"].is_string());
        // Exercise the actual watchdog without making the suite wait a minute.
        state.seeds.leases.lock().unwrap().get_mut(&key).unwrap().deadline = Instant::now();
        tokio::time::timeout(Duration::from_secs(3), async {
            tokio::select! {
                _ = state.seeds.watch() => unreachable!(),
                _ = async {
                    loop {
                        let status = api(&state, "localswarm_status", json!({})).await.unwrap();
                        if status["seeds"].as_array().unwrap().is_empty() { break; }
                        tokio::task::yield_now().await;
                    }
                } => {}
            }
        }).await.unwrap();
        assert_eq!(api(&state, RENEW, args(&lost)).await.unwrap(), false);
        assert_eq!(api(&state, ACK, args(&lost)).await.unwrap(), false);
        assert_eq!(api(&state, CANCEL, args(&lost)).await.unwrap(), "expired");

        let saved = api(&state, BEGIN, json!({})).await.unwrap();
        let key = Handle::parse(&args(&saved)).unwrap();
        let old = Instant::now() + Duration::from_secs(1);
        state.seeds.leases.lock().unwrap().get_mut(&key).unwrap().deadline = old;
        assert_eq!(api(&state, RENEW, args(&saved)).await.unwrap(), true);
        state.seeds.expire(old); // A watchdog waking at the superseded deadline.
        let offer = api(&state, SEED, selection(&saved)).await.unwrap();
        // Native committed ACK, but its HTTP waiter did not remove the lease.
        let ack = json!({"preparationId":key.id,"__windowLabel":owner_label(state.seeds.shell, key.owner)});
        assert_eq!(state.seeds.forward(ACK, ack).await.unwrap(), true);
        assert!(state.seeds.leases.lock().unwrap().contains_key(&key));
        state.seeds.expire(Instant::now() + 2 * TTL);
        assert_eq!(api(&state, CANCEL, args(&saved)).await.unwrap(), "alreadyShared");
        assert_eq!(api(&state, RENEW, args(&saved)).await.unwrap(), true);
        assert_eq!(api(&state, ACK, args(&saved)).await.unwrap(), true);
        let status = api(&state, "localswarm_status", json!({})).await.unwrap();
        assert_eq!(status["seeds"][0]["id"], offer["id"]);
        assert_eq!(api(&state, STOP_ACCEPTED, args(&lost)).await.unwrap(), false);
        assert_eq!(api(&state, STOP_ACCEPTED, args(&saved)).await.unwrap(), true);
        assert_eq!(api(&state, ACK, args(&saved)).await.unwrap(), false);
        state.seeds.service.shutdown().await.unwrap();
    }

    #[tokio::test]
    async fn preview_document_lease_round_trips_through_loopback_server() {
        let (_profile, state, mut selection) = selected();
        let service = state.seeds.service.clone();
        let shell = crate::server::start_preview(service.clone(), 0).await.unwrap();
        let (origin, token) = shell.split_once("/#token=").unwrap();
        let host = origin.strip_prefix("http://").unwrap();
        let port = host.rsplit_once(':').unwrap().1;
        let endpoint = format!("http://127.0.0.1:{port}/api");
        let client = reqwest::Client::builder().no_proxy().timeout(Duration::from_secs(5)).build().unwrap();
        let post = |command: &str, args: Value| client.post(&endpoint)
            .header("host", host).header("origin", origin).bearer_auth(token)
            .json(&json!({"command":command,"args":args})).send();
        let receipt: Value = post(BEGIN, json!({})).await.unwrap().error_for_status().unwrap().json().await.unwrap();
        selection["preparationId"] = receipt["result"].clone();
        let published = post(SEED, selection).await.unwrap().error_for_status().unwrap();
        assert_eq!(published.headers()["cache-control"], "no-store");
        assert!(published.json::<Value>().await.unwrap()["result"]["shareCode"].is_string());
        let accepted: Value = post(ACK, args(&receipt["result"])).await.unwrap().error_for_status().unwrap().json().await.unwrap();
        assert_eq!(accepted["result"], true);
        let stopped: Value = post(STOP_ACCEPTED, args(&receipt["result"])).await.unwrap().error_for_status().unwrap().json().await.unwrap();
        assert_eq!(stopped["result"], true);
        service.shutdown().await.unwrap();
    }

    #[tokio::test]
    async fn preview_document_lease_survives_disconnected_begin_waiter_until_expiry() {
        let profile = tempfile::tempdir().unwrap();
        let service = Service::new(profile.path().to_owned(), false, false).unwrap();
        let state = state(service.clone());
        let gate = service.update_privacy_gate();
        let hold = gate.write().await;
        let client = state.clone();
        let begin = tokio::spawn(async move { api(&client, BEGIN, json!({})).await });
        tokio::time::timeout(Duration::from_secs(3), async {
            while state.seeds.slots.available_permits() == CAPACITY { tokio::task::yield_now().await; }
        }).await.unwrap();
        begin.abort();
        assert!(begin.await.unwrap_err().is_cancelled());
        drop(hold);
        let key = tokio::time::timeout(Duration::from_secs(3), async {
            loop {
                if let Some(key) = state.seeds.leases.lock().unwrap().keys().next().copied() { break key; }
                tokio::task::yield_now().await;
            }
        }).await.unwrap();
        let label = owner_label(state.seeds.shell, key.owner);
        assert!(service.seed_preparation_live(&label, key.id));
        state.seeds.expire(Instant::now() + TTL);
        assert!(!service.seed_preparation_live(&label, key.id));
        assert_eq!(state.seeds.slots.available_permits(), CAPACITY);
        service.shutdown().await.unwrap();
    }

    #[tokio::test]
    async fn preview_document_lease_rejects_cross_owner_handles_and_bounds_pending_begins() {
        let profile = tempfile::tempdir().unwrap();
        let service = Service::new(profile.path().to_owned(), false, false).unwrap();
        let state = state(service.clone());
        let native = service.clone().dispatch(BEGIN, json!({})).await.unwrap();
        let native_id = serde_json::from_value::<Uuid>(native.clone()).unwrap();
        assert!(api(&state, CANCEL, json!({"preparationId":native,"__windowLabel":"main"})).await.is_err());
        let a = api(&state, BEGIN, json!({"__windowLabel":"main"})).await.unwrap();
        let b = api(&state, BEGIN, json!({})).await.unwrap();
        let a_key = Handle::parse(&args(&a)).unwrap();
        let b_key = Handle::parse(&args(&b)).unwrap();
        let mixed = json!(Handle { owner: a_key.owner, id:b_key.id }.encode());
        assert_eq!(api(&state, CANCEL, args(&mixed)).await.unwrap(), "expired");
        assert_eq!(api(&state, ACK, args(&mixed)).await.unwrap(), false);
        assert_eq!(api(&state, RENEW, args(&mixed)).await.unwrap(), false);
        assert_eq!(api(&state, RENEW, args(&a)).await.unwrap(), true);
        assert_eq!(api(&state, RENEW, args(&b)).await.unwrap(), true);
        assert!(service.seed_preparation_live("main", native_id));
        service.cancel_seed_preparation("main", Some(native_id));
        for _ in 2..CAPACITY { api(&state, BEGIN, json!({})).await.unwrap(); }
        assert!(api(&state, BEGIN, json!({})).await.is_err());
        state.seeds.expire(Instant::now() + TTL);
        assert_eq!(api(&state, RENEW, args(&a)).await.unwrap(), false);
        let replacement = api(&state, BEGIN, json!({})).await.unwrap();
        assert_eq!(api(&state, CANCEL, args(&replacement)).await.unwrap(), "withdrawn");
        service.shutdown().await.unwrap();
    }
}
