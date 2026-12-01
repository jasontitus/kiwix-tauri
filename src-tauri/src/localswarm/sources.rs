// SPDX-License-Identifier: GPL-3.0-or-later
//! Discovery records are multihomed sources, not one arbitrarily sorted IP.
#![forbid(unsafe_code)]
use super::{admission::{ReceiverAttempts, SourceHint}, discovery::Peer, network::{self, ClientAuth, RateBudget, ReceiveActivity, Session}};
use futures_util::{future::BoxFuture, stream::FuturesUnordered, StreamExt};
use std::{collections::{HashMap, HashSet, VecDeque}, net::IpAddr, sync::{Arc, LazyLock}, time::Duration};
use std::{future::Future, pin::Pin};
use tokio_util::sync::CancellationToken;

const MAX_ADDRESSES: usize = 32;
pub(super) const MAX_SOURCE_ATTEMPTS: usize = 256;
const ADDRESS_STAGGER: Duration = Duration::from_millis(200);
const ADDRESS_DEADLINE: Duration = Duration::from_secs(20);
// A lost link is not a verdict on the peer: one endpoint may be redialed this
// many times per job, with a short doubling backoff, before the job reports the
// loss. The verified prefix is durable, so every attempt resumes from it.
pub(super) const MAX_SOURCE_RECONNECTS: u8 = 4;
const RECONNECT_BACKOFF: Duration = Duration::from_millis(200);
static ADDRESS_SLOTS: LazyLock<Arc<tokio::sync::Semaphore>> =
    LazyLock::new(|| Arc::new(tokio::sync::Semaphore::new(64)));

/// Cloned into parallel dials, never serialized or formatted. One explicit
/// protected Get/Resume owns the shared guess counter, including preflight.
pub(super) struct ReceiveCode {
    pub code: zeroize::Zeroizing<String>,
    pub attempt: Arc<ReceiverAttempts>,
}
impl ReceiveCode {
    pub fn normalize(input: Option<String>) -> Result<Option<zeroize::Zeroizing<String>>, String> {
        let Some(input) = input.map(zeroize::Zeroizing::new) else { return Ok(None) };
        if input.len() > 1024 { return Err("Share code is too long".into()); }
        let code = super::protocol::share_code::normalize_seed_code(&input)?;
        if code.is_empty() { return Err("Enter the sender's share code".into()); }
        Ok(Some(zeroize::Zeroizing::new(code)))
    }
    pub fn enter(code: Option<zeroize::Zeroizing<String>>, prior: Option<Arc<ReceiverAttempts>>) -> Option<Arc<Self>> {
        code.map(|code| Arc::new(Self { code, attempt: prior.unwrap_or_default() }))
    }
}

#[derive(Clone, Debug)]
pub struct ConnectionTarget {
    hosts: Vec<String>,
    port: u16,
    record: Option<String>,
    locked: bool,
    expected: Option<std::net::SocketAddr>,
    /// Apple-only: prefer AWDL/peer-to-peer before infrastructure.
    direct: bool,
}
impl ConnectionTarget {
    pub fn manual(host: String, port: u16) -> Self { Self { hosts: vec![host], port, record: None, locked: false, expected: None, direct: false } }
    pub(super) fn from_hint(hint: &SourceHint, direct: bool) -> Self {
        // Named Apple service routes (including scoped AWDL) must still go
        // through Network.framework. Other paths can dial the actual IP first.
        let host = if hint.host.starts_with("bonjour:") || hint.host.starts_with("bonjour-lan:") {
            hint.host.clone()
        } else { hint.endpoint.ip().to_string() };
        Self { hosts: vec![host], port: hint.endpoint.port(), record: (!hint.record.is_empty()).then(|| hint.record.clone()),
            locked: true, expected: Some(hint.endpoint), direct }
    }
    pub fn with_direct(mut self, direct: bool) -> Self { self.direct = direct; self }
    pub(super) fn fresh_selection(&self, selected: &Self, attempted: &HashSet<(String, u16)>) -> Option<Self> {
        if self.record != selected.record || self.port != selected.port { return None; }
        let mut fresh = selected.clone();
        fresh.hosts.retain(|h| !attempted.contains(&(h.clone(), fresh.port)));
        (!fresh.hosts.is_empty()).then_some(fresh)
    }
    pub(super) fn manual_dns(&self) -> Option<&str> {
        self.hosts.first().filter(|h| self.record.is_none() && manual_dns(h)).map(String::as_str)
    }
    pub(super) fn saved_route(&self, selected: &Self, connected: String) -> String {
        if self.expected.is_some() && self.record.is_none() && self.port == selected.port {
            // Reproved the numerical endpoint of the user's DNS selection.
            // Preserve the name for later resolution, not as proof.
            if let Some(name) = selected.manual_dns() { return name.to_owned(); }
        }
        connected
    }
    pub fn direct(&self) -> bool { self.direct }
    /// Consent binds the selection, not the changing addresses of a discovery
    /// record. A different record, manual address, mode, port or route is a new Get.
    pub(super) fn confirmation_key(&self) -> (Option<&str>, Option<&str>, u16, bool, bool) {
        (self.record.as_deref(), self.hosts.first().filter(|_| self.record.is_none()).map(String::as_str),
            self.port, self.locked, self.direct)
    }
    pub(super) fn prefer_current_record(&self, peers: &mut [Peer]) {
        if let Some(index) = peers.iter().position(|p| self.record.as_deref() == Some(p.id.as_str()) && p.port == self.port) {
            peers[..=index].rotate_right(1);
        }
    }
    pub(super) fn validate_mode(&self, protected: bool) -> Result<(), String> {
        if self.record.is_some() && self.locked != protected {
            return Err(if self.locked { "Enter the sender's share code" } else { "This source advertises an open share; try without a code" }.into());
        }
        Ok(())
    }
    pub(super) fn peer(peer: &Peer) -> Result<Self, String> {
        if peer.transport != "quic" || peer.port == 0 { return Err("Unsupported LocalSwarm discovered peer".into()); }
        let mut hosts = Vec::new();
        #[cfg(any(target_os = "ios", target_os = "macos"))]
        if super::apple_transport::service_instance(&peer.host).is_ok() {
            hosts.push(peer.host.clone());
        }
        for address in std::iter::once(&peer.host).chain(peer.addresses.iter()).take(MAX_ADDRESSES + 1) {
            let Ok(ip) = address.parse::<IpAddr>() else { continue; };
            if !network::usable_address(ip) { continue; }
            let address = ip.to_string();
            if !hosts.contains(&address) { hosts.push(address); }
            if hosts.len() == MAX_ADDRESSES { break; }
        }
        if hosts.is_empty() { return Err("The discovered LocalSwarm peer has no usable advertised address".into()); }
        Ok(Self { hosts, port: peer.port, record: Some(peer.id.clone()), locked: peer.locked, expected: None, direct: false })
    }
    pub(super) fn port(&self) -> u16 { self.port }
    fn contains(&self, host: &str, port: u16) -> bool { self.port == port && self.hosts.iter().any(|candidate| candidate == host) }
    fn prefer(&mut self, host: &str) {
        if let Some(index) = self.hosts.iter().position(|candidate| candidate == host) { self.hosts.swap(0, index); }
    }
    #[cfg(test)]
    pub(super) fn test_discovered(hosts: Vec<String>, port: u16) -> Self { Self { hosts, port, record: Some("fixture".into()), locked: false, expected: None, direct: false } }

    #[cfg(test)]
    pub(super) fn hosts(&self) -> &[String] { &self.hosts }
}
pub(super) fn selected_peer_target(peers: &[Peer], id: &str, sid: &str, port: u16, direct: bool, explicit_open: bool) -> Result<ConnectionTarget, String> {
    if id.is_empty() || id.len() > 255 { return Err("Invalid LocalSwarm discovery selection".into()); }
    let peer = peers.iter().find(|peer| peer.id == id).ok_or("The selected LocalSwarm peer is no longer discovered; choose it again")?;
    if peer.swarm_id != sid || peer.port != port {
        return Err("The selected LocalSwarm share changed; inspect it again".into());
    }
    if !peer.locked && !explicit_open && peers.iter().any(|other| other.swarm_id == sid && other.transport == "quic" && other.locked) {
        return Err("This book also has a protected sender. Choose Try without a code to use an open sender.".into());
    }
    ConnectionTarget::peer(peer).map(|target| target.with_direct(direct))
}

fn mark_dial<T>(attempted: &mut HashSet<(String, u16)>, host: &str, port: u16, result: &Result<T, String>) {
    // The connected endpoint moved before PakeInit. Its current advertisement
    // remains eligible exactly like any other unproven source in this action.
    if !matches!(result, Err(e) if e == super::admission::ENDPOINT_CHANGED) {
        attempted.insert((host.to_owned(), port));
    }
}

/// A locally rejected tag is stronger evidence than an assertion by a peer
/// or a transport failure on a different route. A working route still wins.
pub(super) fn retain_dial_error(previous: &mut String, next: String) {
    fn evidence(error: &str) -> u8 {
        if error == "Share code confirmation failed" { 2 }
        else { u8::from(network::auth_refusal(error)) }
    }
    if evidence(&next) >= evidence(previous) { *previous = next; }
}

/// All attempts remain owned until their cancellation/connection drain has
/// finished. In particular, do not timeout/drop a QUIC connect future: it owns
/// a socket even before a Session exists.
pub(super) async fn connect_target(
    target: &ConnectionTarget, sid: &str, code: Option<&ReceiveCode>, peer_id: &str,
    cancel: &CancellationToken, budget: Arc<RateBudget>, attempted: &mut HashSet<(String, u16)>,
) -> Result<(String, Session), String> {
    if cancel.is_cancelled() { return Err("LocalSwarm connection stopped".into()); }
    target.validate_mode(code.is_some())?;
    let auth = code.map(|c| ClientAuth { code: &c.code, record: target.record.as_deref().unwrap_or(""), attempt: &c.attempt, expected: target.expected });
    if target.record.is_none() {
        let host = target.hosts.first().ok_or("LocalSwarm connection has no address")?;
        let result = network::connect_with_route(host, target.port, sid, auth, peer_id, cancel.child_token(), budget, target.direct, None).await;
        mark_dial(attempted, host, target.port, &result);
        return result.map(|session| (host.clone(), session));
    }
    if target.hosts.is_empty() || target.hosts.len() > MAX_ADDRESSES { return Err("Invalid discovered LocalSwarm address count".into()); }
    if let Some(auth) = auth {
        // One address at a time for an unproven multihomed record. Other
        // records may race, but one sender cannot occupy both guess slots.
        let mut error = "No advertised LocalSwarm address responded".to_owned();
        for host in &target.hosts {
            if cancel.is_cancelled() { return Err("LocalSwarm connection stopped".into()); }
            if auth.attempt.exhausted() && !auth.attempt.allowance(auth.record, auth.expected).0 {
                return Err(super::admission::LIMIT.into());
            }
            let result = dial_address(host, target.port, sid, Some(auth), peer_id, cancel.child_token(), budget.clone(), target.direct).await;
            mark_dial(attempted, host, target.port, &result);
            match result {
                Ok(session) => return Ok((host.clone(), session)),
                Err(e) => retain_dial_error(&mut error, e),
            }
        }
        return Err(error);
    }
    let tokens: Vec<_> = target.hosts.iter().map(|_| cancel.child_token()).collect();
    let mut attempts: FuturesUnordered<BoxFuture<'_, (usize, Result<Session, String>)>> = FuturesUnordered::new();
    for (index, host) in target.hosts.iter().enumerate() {
        let token = tokens[index].clone(); let budget = budget.clone();
        attempts.push(Box::pin(async move {
            let delay = ADDRESS_STAGGER.saturating_mul(index as u32);
            tokio::select! {
                biased;
                _ = token.cancelled() => return (index, Err("LocalSwarm address attempt stopped".into())),
                _ = tokio::time::sleep(delay) => (),
            }
            let result = dial_address(host, target.port, sid, auth, peer_id, token, budget, target.direct).await;
            (index, result)
        }));
    }
    let mut winner = None;
    let mut last_error = "No advertised LocalSwarm address responded".to_string();
    while let Some((index, result)) = attempts.next().await {
        match result {
            Ok(session) if winner.is_none() && !cancel.is_cancelled() => {
                attempted.insert((target.hosts[index].clone(), target.port));
                winner = Some((target.hosts[index].clone(), session));
                for (other, token) in tokens.iter().enumerate() { if other != index { token.cancel(); } }
            },
            Ok(session) => session.shutdown().await,
            Err(error) if winner.is_none() => {
                attempted.insert((target.hosts[index].clone(), target.port));
                last_error = error;
            },
            Err(_) => (),
        }
    }
    if cancel.is_cancelled() {
        if let Some((_, session)) = winner { session.shutdown().await; }
        return Err("LocalSwarm connection stopped".into());
    }
    winner.ok_or(last_error)
}

/// Once transport is ready, the stream/hello/proof/manifest deadlines belong
/// to the connected protocol. Keep polling the same owned future.
async fn before_address_deadline<F: Future>(mut work: Pin<&mut F>,
    connected: &CancellationToken, timeout: Duration) -> Option<F::Output> {
    tokio::select! {
        biased;
        result = &mut work => Some(result),
        _ = connected.cancelled() => Some(work.await),
        _ = tokio::time::sleep(timeout) => None,
    }
}

#[expect(clippy::too_many_arguments, reason = "Preserve the transport boundary across the cancellable address deadline")]
async fn dial_address(host: &str, port: u16, sid: &str, auth: Option<ClientAuth<'_>>, peer_id: &str,
    token: CancellationToken, budget: Arc<RateBudget>, direct: bool) -> Result<Session, String> {
    let connected = CancellationToken::new();
    let work = async {
        let _slot = tokio::select! {
            biased;
            _ = token.cancelled() => return Err("LocalSwarm address attempt stopped".into()),
            permit = ADDRESS_SLOTS.acquire() => permit.map_err(|error| error.to_string())?,
        };
        network::connect_with_route(host, port, sid, auth, peer_id, token.clone(), budget, direct, Some(&connected)).await
    };
    tokio::pin!(work);
    match before_address_deadline(work.as_mut(), &connected, ADDRESS_DEADLINE).await {
        Some(result) => result,
        None => {
            token.cancel();
            if let Ok(session) = work.await { session.shutdown().await; }
            Err("LocalSwarm advertised address connection timed out".into())
        }
    }
}

pub(super) fn enqueue_discovered_sources(
    sid: &str, peers: impl IntoIterator<Item = Peer>, attempted: &HashSet<(String, u16)>,
    reserved: &HashSet<(String, u16)>, queued: &mut VecDeque<ConnectionTarget>, direct: bool, protected: bool,
) {
    // Membership is one hash lookup per advertised host: `attempted` and
    // `reserved` are already sets, and the queued list is indexed once so a
    // discovery refresh never scans it per host.
    let mut queued_keys: HashSet<(String, u16)> = queued.iter().filter(|target| target.expected.is_none())
        .flat_map(|target| target.hosts.iter().map(move |host| (host.clone(), target.port)))
        .collect();
    let mut added = Vec::new();
    for peer in peers {
        if peer.swarm_id != sid || peer.locked != protected { continue; }
        let Ok(mut target) = ConnectionTarget::peer(&peer) else { continue; };
        target.direct = direct;
        target.hosts.retain(|host| {
            let key = (host.clone(), target.port);
            !attempted.contains(&key) && !reserved.contains(&key) && queued_keys.insert(key)
        });
        if !target.hosts.is_empty() { added.push(target); }
    }
    queued.extend(added);
}

fn manual_dns(host: &str) -> bool { !host.is_empty() && !host.contains(':') && host.parse::<IpAddr>().is_err() }

pub(super) fn source_candidates(host: String, port: u16, sid: &str, peers: Vec<Peer>, direct: bool, hints: Option<&[SourceHint]>) -> VecDeque<ConnectionTarget> {
    let mut queued: VecDeque<_> = hints.unwrap_or_default().iter().map(|hint| ConnectionTarget::from_hint(hint, direct)).collect();
    let has_hints = !queued.is_empty();
    // DNS may resolve elsewhere after DHCP changes. Prefer every proven
    // endpoint first, then resolve only the user's saved manual name (never
    // one supplied by a discovery record) as an ordinary unproven route.
    if let Some(manual) = hints.unwrap_or_default().iter().filter(|h| h.record.is_empty() && h.endpoint.port() == port)
        .find_map(|h| if manual_dns(&host) { Some(host.as_str()) } else { manual_dns(&h.host).then_some(h.host.as_str()) }) {
        queued.push_back(ConnectionTarget::manual(manual.to_owned(), port).with_direct(direct));
    }
    enqueue_discovered_sources(sid, peers, &HashSet::new(), &HashSet::new(), &mut queued, direct, hints.is_some());
    if has_hints { return queued; }
    let primary = if let Some(index) = queued.iter().position(|target| target.contains(&host, port)) {
        let mut target = queued.remove(index).unwrap(); target.prefer(&host); target
    } else { ConnectionTarget::manual(host, port).with_direct(direct) };
    queued.push_front(primary);
    queued
}

struct Pending { cancel: CancellationToken, endpoints: Vec<(String, u16)>, preferred: bool, manual_preferred: bool, unproven: bool }
struct Completion { id: usize, attempted: HashSet<(String, u16)>, result: Result<(String, Session), String> }
/// A reconnect may continue only while the failure is about the link. Policy,
/// cancellation, admission and validation verdicts are decisions, not link
/// state, and must surface their own error immediately.
fn reconnect_allowed(result: &Result<(String, Session), String>) -> bool {
    const TERMINAL: [&str; 6] = [
        "policy interrupted", "cancelled", "stopped", "not accepting", "admission closed", "Invalid LocalSwarm",
    ];
    match result {
        Ok(_) => false,
        Err(error) => !network::auth_refusal(error) && error != super::admission::ENDPOINT_CHANGED
            && error != super::admission::LIMIT && !TERMINAL.iter().any(|marker| error.contains(marker)),
    }
}
/// One endpoint whose live session was lost, waiting out its reconnect backoff.
struct ScheduledReconnect { at: tokio::time::Instant, host: String, port: u16 }
/// Pending optional sources are polled alongside payload, never serially in
/// front of chunks from a working source. Only four source sessions/dials may
/// occupy a job, independent of how many addresses each peer advertises.
pub(super) struct SourceDialer {
    queued: VecDeque<ConnectionTarget>, attempted: HashSet<(String, u16)>, reserved: HashSet<(String, u16)>,
    pending: HashMap<usize, Pending>, futures: FuturesUnordered<BoxFuture<'static, Completion>>,
    next_id: usize, address_attempts: usize, sid: String, code: Option<Arc<ReceiveCode>>, peer_id: String,
    cancel: CancellationToken, budget: Arc<RateBudget>, last_error: String,
    activity: Arc<ReceiveActivity>, direct: bool,
    /// Reconnects already spent per endpoint, for the whole job.
    reconnects: HashMap<(String, u16), u8>,
    scheduled: Vec<ScheduledReconnect>,
}
impl SourceDialer {
    pub fn new(queued: VecDeque<ConnectionTarget>, sid: String, code: Option<Arc<ReceiveCode>>, peer_id: String, cancel: CancellationToken, budget: Arc<RateBudget>, activity: Arc<ReceiveActivity>) -> Self {
        Self { queued, attempted: HashSet::new(), reserved: HashSet::new(), pending: HashMap::new(), futures: FuturesUnordered::new(), next_id: 0, address_attempts: 0, sid, code, peer_id, cancel, budget, activity, direct: false, reconnects: HashMap::new(), scheduled: Vec::new(), last_error: "No LocalSwarm peer has the missing chunks".into() }
    }
    pub fn with_direct(mut self, direct: bool) -> Self { self.direct = direct; self }
    pub fn add_discovered(&mut self, peers: Vec<Peer>) -> bool {
        if !self.activity.accepting() || self.address_attempts >= MAX_SOURCE_ATTEMPTS
            || self.code.as_ref().is_some_and(|c| c.attempt.exhausted()) { return false; }
        enqueue_discovered_sources(&self.sid, peers, &self.attempted, &self.reserved, &mut self.queued, self.direct, self.code.is_some());
        !self.queued.is_empty()
    }
    pub fn fill(&mut self, active: usize) {
        self.promote_reconnects();
        while active + self.pending.len() < 4 {
            let Some(next) = self.queued.front() else { break; };
            // Known routes get the first opportunity to re-prove on Resume.
            // No swarm of fresh records can occupy both slots ahead of them.
            let mut unproven = false;
            if let Some(code) = &self.code {
                let (known, allowance) = code.attempt.allowance(next.record.as_deref().unwrap_or(""), next.expected);
                unproven = !known;
                if unproven && allowance == 0 {
                    self.queued.pop_front();
                    self.last_error = super::admission::LIMIT.into();
                    continue;
                }
                if (next.expected.is_none() && self.pending.values().any(|p| p.preferred))
                    || (unproven && self.pending.values().filter(|p| p.unproven).count() >= allowance) { break; }
            }
            let Some(dial_cancel) = self.activity.dial_token() else {
                self.last_error = "LocalSwarm is not accepting new receive sessions".into();
                break;
            };
            let Some(mut target) = self.queued.pop_front() else { break; };
            if target.expected.is_none() {
                target.hosts.retain(|host| {
                    let key = (host.clone(), target.port);
                    !self.attempted.contains(&key) && !self.reserved.contains(&key)
                });
            }
            target.hosts.truncate(MAX_SOURCE_ATTEMPTS.saturating_sub(self.address_attempts));
            if target.hosts.is_empty() {
                if self.address_attempts == MAX_SOURCE_ATTEMPTS {
                    self.queued.clear();
                    self.last_error = "LocalSwarm source replacement limit reached; retained verified data can be resumed".into();
                    break;
                }
                continue;
            }
            self.address_attempts += target.hosts.len();
            let id = self.next_id; self.next_id += 1;
            let token = self.cancel.child_token();
            let endpoints: Vec<_> = target.hosts.iter().map(|host| (host.clone(), target.port)).collect();
            self.reserved.extend(endpoints.iter().cloned());
            self.pending.insert(id, Pending { cancel: token.clone(), endpoints, preferred: target.expected.is_some(),
                manual_preferred: target.expected.is_some() && target.record.is_none(), unproven });
            let sid = self.sid.clone(); let code = self.code.clone(); let peer_id = self.peer_id.clone(); let budget = self.budget.clone();
            let activity = self.activity.clone();
            self.futures.push(Box::pin(async move {
                let mut attempted = HashSet::new();
                let result = {
                    let work = connect_target(&target, &sid, code.as_deref(), &peer_id, &token, budget, &mut attempted);
                    tokio::pin!(work);
                    tokio::select! {
                        biased;
                        _ = dial_cancel.cancelled() => {
                            // Retain and drain every owned pre-Session socket;
                            // never propagate this dial token to an active peer.
                            token.cancel();
                            if let Ok((_, session)) = work.await { session.shutdown().await; }
                            Err("LocalSwarm receive admission closed during connection".into())
                        },
                        result = &mut work => result,
                    }
                };
                let result = match result {
                    Ok((host, mut session)) => match session.track_receive(&activity) {
                        Ok(()) => Ok((host, session)),
                        Err(error) => { session.shutdown().await; Err(error) },
                    },
                    Err(error) => Err(error),
                };
                Completion { id, attempted, result }
            }));
        }
    }
    /// A live session was lost. `error` is the failure that killed it, which the
    /// caller has already classified as a transport loss: retire only this
    /// connection and schedule a bounded, backed-off redial of the same endpoint
    /// through the normal dial path, which revalidates the local link and repeats
    /// the handshake, manifest and bitfield before any chunk request.
    pub fn retire(&mut self, session: &Session, error: &str) {
        let Some((host, port)) = session.retry_target() else { return; };
        self.schedule_reconnect(host.to_string(), port, error);
    }
    fn schedule_reconnect(&mut self, host: String, port: u16, error: &str) {
        let spent = self.reconnects.entry((host.clone(), port)).or_insert(0);
        if *spent >= MAX_SOURCE_RECONNECTS {
            self.last_error = format!("LocalSwarm source reconnect limit reached after {MAX_SOURCE_RECONNECTS} attempts; retained verified data can be resumed (last error: {error})");
            return;
        }
        let delay = RECONNECT_BACKOFF.saturating_mul(1u32 << *spent);
        *spent += 1;
        self.scheduled.push(ScheduledReconnect { at: tokio::time::Instant::now() + delay, host, port });
    }
    /// Move reconnects whose backoff has elapsed back into the dial queue and
    /// report the wait until the next one is due. A promoted endpoint leaves the
    /// retired set, so the usual `attempted`/`reserved` filtering lets it dial
    /// again; closing admission drops the schedule instead, because that pauses
    /// a job rather than failing it.
    fn promote_reconnects(&mut self) -> Option<Duration> {
        if self.scheduled.is_empty() { return None; }
        if !self.activity.accepting() { self.scheduled.clear(); return None; }
        let now = tokio::time::Instant::now();
        let mut next: Option<Duration> = None;
        let mut due = Vec::new();
        self.scheduled.retain(|reconnect| {
            if reconnect.at <= now { due.push((reconnect.host.clone(), reconnect.port)); false }
            else {
                let wait = reconnect.at - now;
                next = Some(next.map_or(wait, |known: Duration| known.min(wait)));
                true
            }
        });
        for (host, port) in due {
            self.attempted.remove(&(host.clone(), port));
            if let Some(code) = &self.code {
                if let Some(hint) = code.attempt.reconnect_hint(&host, port) {
                    self.queued.push_front(ConnectionTarget::from_hint(&hint, self.direct));
                }
            } else {
                self.queued.push_back(ConnectionTarget::manual(host, port).with_direct(self.direct));
            }
        }
        next
    }
    pub fn has_pending(&self) -> bool { !self.futures.is_empty() || !self.scheduled.is_empty() }
    /// A dial future exists right now; scheduled-but-not-due reconnects are not
    /// dials, so the receiver must wait for their deadline instead of polling.
    pub fn has_dials(&self) -> bool { !self.futures.is_empty() }
    pub fn has_scheduled(&self) -> bool { !self.scheduled.is_empty() }
    pub fn scheduled_wait(&self) -> Option<Duration> {
        self.scheduled.iter().map(|reconnect| reconnect.at.saturating_duration_since(tokio::time::Instant::now())).min()
    }
    pub fn error(&self) -> String { self.last_error.clone() }
    pub fn fail(&mut self, error: String) { self.last_error = error; }
    pub async fn next(&mut self) -> Option<Session> {
        if self.futures.is_empty() {
            // Only a backed-off reconnect can be outstanding. Wait it out, then
            // report "nothing yet" so the caller's next `fill` starts the dial
            // under the same four-dial cap as any other source.
            if let Some(wait) = self.promote_reconnects() {
                tokio::select! {
                    _ = self.cancel.cancelled() => { self.scheduled.clear(); return None; }
                    _ = tokio::time::sleep(wait) => {}
                }
                self.promote_reconnects();
            }
            return None;
        }
        let completion = self.futures.next().await?;
        if let Some(pending) = self.pending.remove(&completion.id) {
            // The saved name is an alternative to its old IP, not an extra
            // stream after success or a way to redial a peer's refusal.
            if pending.manual_preferred && (completion.result.is_ok() || matches!(&completion.result, Err(e) if network::auth_refusal(e))) {
                self.queued.retain(|target| target.expected.is_some() || target.manual_dns().is_none());
            }
            for endpoint in pending.endpoints { self.reserved.remove(&endpoint); }
        }
        // An endpoint that is already reconnecting gets its next bounded attempt
        // even when the redial itself failed while the link was still down. A
        // policy, cancellation, admission or validation verdict is not a link
        // state: it stays terminal with its own error, immediately.
        let reconnecting: Vec<(String, u16)> = if reconnect_allowed(&completion.result) {
            completion.attempted.iter().filter(|endpoint| self.reconnects.contains_key(*endpoint)).cloned().collect()
        } else { Vec::new() };
        self.attempted.extend(completion.attempted);
        match completion.result {
            Ok((_, session)) => Some(session),
            Err(error) => {
                retain_dial_error(&mut self.last_error, error.clone());
                for (host, port) in reconnecting { self.schedule_reconnect(host, port, &error); }
                None
            },
        }
    }
    pub async fn stop(&mut self) {
        self.scheduled.clear();
        for pending in self.pending.values() { pending.cancel.cancel(); }
        while self.has_pending() { if let Some(session) = self.next().await { session.shutdown().await; } }
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn protected_resume_preserves_manual_dns_as_an_unproven_alternative() {
        let hint = super::SourceHint { record: String::new(), endpoint: "192.0.2.1:1000".parse().unwrap(), host: "192.0.2.1".into() };
        let routes = super::source_candidates("sender.local".into(), 1000, "swarm", vec![], false, Some(std::slice::from_ref(&hint)));
        assert_eq!(routes.len(), 2);
        assert_eq!(routes[0].expected, Some(hint.endpoint));
        assert_eq!(routes[1].manual_dns(), Some("sender.local"));
        assert!(routes[1].expected.is_none());
        let discovered = super::SourceHint { record: "claimed record".into(), ..hint };
        assert_eq!(super::source_candidates("spoofed.local".into(), 1000, "swarm", vec![], false, Some(&[discovered])).len(), 1);
    }

    use super::*;

    #[tokio::test]
    async fn discovered_address_deadline_stops_at_transport_ready() {
        let connected = CancellationToken::new();
        let unanswered = "The sender did not answer the share-code check. It may be limiting attempts (try again in a minute), or the share may not be protected.";
        let dial = async {
            connected.cancel();
            tokio::time::sleep(Duration::from_millis(5)).await;
            unanswered
        };
        tokio::pin!(dial);
        assert_eq!(before_address_deadline(dial.as_mut(), &connected, Duration::ZERO).await, Some(unanswered));
        let never_connected = std::future::pending::<()>();
        tokio::pin!(never_connected);
        assert_eq!(before_address_deadline(never_connected.as_mut(), &CancellationToken::new(), Duration::ZERO).await, None);
    }

    #[test]
    fn multihomed_fallback_preserves_locally_checked_mismatch() {
        let mismatch = "Share code confirmation failed";
        let mut error = "no reachable address".to_owned();
        retain_dial_error(&mut error, mismatch.into());
        retain_dial_error(&mut error, "LocalSwarm advertised address connection timed out".into());
        retain_dial_error(&mut error, "The share code did not match; check the code and sender.".into());
        assert_eq!(error, mismatch);
    }

    #[tokio::test]
    async fn established_source_refusals_never_schedule_another_redial() {
        for reason in [
            "The sender is limiting share-code attempts. Try again in a minute.",
            "The sender is busy checking share codes. Try again in a minute.",
            "The share code was retired. Ask the sender to share again with a new code.",
        ] {
            let code = ReceiveCode::enter(ReceiveCode::normalize(Some("12345678".into())).unwrap(), None).unwrap();
            let endpoint = "192.0.2.1:1234".parse().unwrap();
            code.attempt.begin_at("record", endpoint, "192.0.2.1").unwrap().verify(|| Ok(())).unwrap();
            let mut dialer = SourceDialer::new(VecDeque::new(), "swarm".into(), Some(code), "receiver".into(),
                CancellationToken::new(), Arc::new(RateBudget::new(0)), Arc::new(ReceiveActivity::default()));
            let key = ("192.0.2.1".to_string(), 1234);
            dialer.reconnects.insert(key.clone(), 1);
            dialer.futures.push(Box::pin(async move {
                Completion { id: 0, attempted: HashSet::from([key]), result: Err(reason.into()) }
            }));
            assert!(dialer.next().await.is_none());
            assert!(!dialer.has_pending());
            assert_eq!(dialer.error(), reason);
        }
    }

    #[cfg(any(target_os = "ios", target_os = "macos"))]
    #[test]
    fn disk_confirmation_can_retry_current_bonjour_record_only_with_remaining_budget() {
        let alias = "bonjour:73656e646572";
        let peer = Peer { id: "sender".into(), peer_id: "advertised".into(), swarm_id: "swarm".into(), name: "ignored".into(),
            publisher_name: None, total_bytes: 0, chunk_count: 0, host: alias.into(), port: 1234, locked: true,
            transport: "quic".into(), addresses: Vec::new(), library_session_id: None, library_generation: None, library_count: None };
        let selected = ConnectionTarget::peer(&peer).unwrap();
        let mut refreshed = peer.clone();
        refreshed.addresses.push("192.0.2.4".into());
        assert_eq!(selected.confirmation_key(), ConnectionTarget::peer(&refreshed).unwrap().confirmation_key());
        let code = ReceiveCode::enter(ReceiveCode::normalize(Some("12345678".into())).unwrap(), None).unwrap();
        let old = "192.0.2.1:1234".parse().unwrap();
        let moved = "192.0.2.2:1234".parse().unwrap();
        let other = "192.0.2.3:1234".parse().unwrap();
        code.attempt.begin_at("impostor", other, alias).unwrap().verify(|| Err::<(), _>("first mismatch".into())).unwrap_err();
        code.attempt.begin_at("sender", old, alias).unwrap().verify(|| Ok(())).unwrap();
        let preferred = ConnectionTarget::from_hint(&code.attempt.first_hint().unwrap(), false);
        let mut attempted = HashSet::new();
        mark_dial::<()>(&mut attempted, alias, 1234, &Err(super::super::admission::ENDPOINT_CHANGED.into()));
        let mut peers = [Peer { id: "other".into(), ..peer.clone() }, peer];
        preferred.prefer_current_record(&mut peers);
        let mut candidates = VecDeque::new();
        enqueue_discovered_sources("swarm", peers, &attempted, &HashSet::new(), &mut candidates, false, true);
        let current = candidates.pop_front().unwrap();
        assert!(candidates.is_empty());
        assert_eq!(current.record.as_deref(), Some("sender"));
        assert_eq!(current.hosts, [alias]);
        assert!(current.expected.is_none());
        let last = code.attempt.begin_at("sender", moved, alias).unwrap();
        assert!(code.attempt.begin_at("other", other, alias).is_err());
        last.verify(|| Err::<(), _>("second mismatch".into())).unwrap_err();
        mark_dial::<()>(&mut attempted, alias, 1234, &Err("second mismatch".into()));
        assert!(attempted.contains(&(alias.to_owned(), 1234)));
        assert!(code.attempt.exhausted());
    }
}
