// SPDX-License-Identifier: GPL-3.0-or-later
//! Share-code guess limits. A lease starts before the first PAKE response and
//! accounts for the exchange even when its future is cancelled mid-frame.
use super::network::SeedSourceFailure;
use serde::{Deserialize, Serialize};
use std::{collections::{HashMap, VecDeque}, net::{IpAddr, SocketAddr}, sync::Mutex, time::{Duration, Instant}};
use tokio_util::sync::CancellationToken;

const HOST_WINDOW: Duration = Duration::from_secs(30);
const SHARE_WINDOW: Duration = Duration::from_secs(60);
const TRUST_WINDOW: Duration = Duration::from_secs(15 * 60);
const LIFETIME: usize = 1000;
const RETIRED: &str = "This share code has retired after too many failed attempts. Share again to generate a new code.";

/// Trust and lockouts belong to a host, not a connection. Only link-local
/// IPv6 addresses need an interface to identify that host.
#[derive(Clone, Copy, Eq, Hash, PartialEq)]
struct HostKey { address: IpAddr, scope: u32 }
impl From<SocketAddr> for HostKey {
    fn from(remote: SocketAddr) -> Self {
        let scope = match remote {
            SocketAddr::V6(v6) if v6.ip().is_unicast_link_local() => v6.scope_id(),
            _ => 0,
        };
        Self { address: remote.ip().to_canonical(), scope }
    }
}

#[derive(Default)]
struct Host {
    failures: VecDeque<Instant>, active: usize, locked_until: Option<Instant>, trusted_until: Option<Instant>,
}
impl Host {
    fn expire(&mut self, now: Instant) {
        expire(&mut self.failures, now, HOST_WINDOW);
        self.locked_until = self.locked_until.filter(|end| *end > now);
        self.trusted_until = self.trusted_until.filter(|end| *end >= now);
    }
}
fn expire(times: &mut VecDeque<Instant>, now: Instant, window: Duration) {
    while times.front().is_some_and(|start| now.saturating_duration_since(*start) >= window) { times.pop_front(); }
}
#[derive(Default)]
struct Counts {
    hosts: HashMap<HostKey, Host>, failures: VecDeque<Instant>, active: usize, total: usize,
}
impl Counts {
    fn begin(&mut self, host_key: HostKey, now: Instant) -> Result<(), &'static str> {
        if self.total >= LIFETIME { return Err("code-retired"); }
        if self.total + self.active >= LIFETIME { return Err("busy"); }
        expire(&mut self.failures, now, SHARE_WINDOW);
        // Never retain rows for refused connections. Bound also the number of
        // still-trusted (successful) addresses, independent of failure caps.
        if !self.hosts.contains_key(&host_key) && self.hosts.len() >= 1024 {
            self.hosts.retain(|_, h| {
                h.expire(now);
                h.active != 0 || !h.failures.is_empty() || h.locked_until.is_some() || h.trusted_until.is_some()
            });
            if self.hosts.len() >= 1024 { return Err("busy"); }
        }
        let host = self.hosts.get_mut(&host_key);
        let trusted = if let Some(h) = host {
            h.expire(now);
            if h.locked_until.is_some() { return Err("auth-throttled"); }
            if h.active >= 16 || (h.trusted_until.is_none() && h.active + h.failures.len() >= 8) { return Err("busy"); }
            h.trusted_until.is_some()
        } else { false };
        if !trusted && (self.active >= 32 || self.active + self.failures.len() >= 64) { return Err("busy"); }
        self.hosts.entry(host_key).or_default().active += 1;
        self.active += 1;
        Ok(())
    }
    fn end(&mut self, host_key: HostKey, proven: bool, now: Instant) -> bool {
        let h = self.hosts.get_mut(&host_key).expect("an active exchange retains its host");
        h.active -= 1;
        self.active -= 1;
        if proven { h.trusted_until = Some(now + TRUST_WINDOW); return false; }
        h.trusted_until = None;
        expire(&mut h.failures, now, HOST_WINDOW);
        h.failures.push_back(now);
        if h.failures.len() >= 8 { h.locked_until = Some(now + HOST_WINDOW); h.failures.clear(); }
        expire(&mut self.failures, now, SHARE_WINDOW);
        self.failures.push_back(now);
        self.total += 1;
        self.total == LIFETIME
    }
}
/// Kiwix never saves a hosted code or restores a listener. Each explicit
/// protected offer generates a new code and owns exactly one lifetime budget.
pub(super) struct SeedLimiter { counts: Mutex<Counts>, retire: Option<SeedSourceFailure> }
impl SeedLimiter {
    pub fn new(retire: Option<SeedSourceFailure>) -> Self { Self { counts: Mutex::default(), retire } }
    pub fn begin(&self, remote: SocketAddr) -> Result<SeedLease<'_>, String> {
        let host_key = HostKey::from(remote);
        self.counts.lock().unwrap_or_else(|e| e.into_inner()).begin(host_key, Instant::now())?;
        Ok(SeedLease { limiter: self, host_key, proven: false })
    }
}
pub(super) struct SeedLease<'a> { limiter: &'a SeedLimiter, host_key: HostKey, proven: bool }
impl SeedLease<'_> { pub fn prove(mut self) { self.proven = true; } }
impl Drop for SeedLease<'_> {
    fn drop(&mut self) {
        let retired = self.limiter.counts.lock().unwrap_or_else(|e| e.into_inner()).end(self.host_key, self.proven, Instant::now());
        if retired { if let Some(notify) = &self.limiter.retire { notify(RETIRED); } }
    }
}

pub(super) const MAX_HINTS: usize = super::sources::MAX_SOURCE_ATTEMPTS;
/// A dial preference, never an authentication credential. Stored per job so a
/// Resume can try the real sender before fresh, unauthenticated advertisements.
#[derive(Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct SourceHint { pub record: String, pub host: String, pub endpoint: SocketAddr }
impl SourceHint {
    pub fn valid(&self) -> bool {
        self.record.len() <= 255 && !self.record.chars().any(char::is_control) && !self.host.is_empty()
            && self.host.len() <= 253 && !self.host.chars().any(char::is_control) && self.endpoint.port() != 0
    }
    fn matches(&self, record: &str, actual: SocketAddr) -> bool { self.record == record && self.endpoint == actual }
}

/// Treat IPv4 and mapped IPv4 as one endpoint, preserving a native IPv6
/// endpoint's interface scope (notably link-local Apple peer-to-peer paths).
pub(super) fn canonical(actual: SocketAddr) -> SocketAddr {
    match actual {
        SocketAddr::V6(v6) if v6.ip().to_ipv4_mapped().is_some() => SocketAddr::new(actual.ip().to_canonical(), actual.port()),
        _ => actual,
    }
}
struct ActiveGuess { record: String, endpoint: SocketAddr, revoke: CancellationToken }
#[derive(Default)]
struct Guesses {
    proven: Vec<SourceHint>, active: Vec<ActiveGuess>, rejected: Vec<(String, SocketAddr)>, failed: u8, changed: bool,
}
#[derive(Default)]
pub(super) struct ReceiverAttempts(Mutex<Guesses>);
pub(super) const LIMIT: &str = "Stopped checking unproven senders. Check the share code with the sender and try again.";
pub(super) const ENDPOINT_CHANGED: &str = "The previously proven LocalSwarm sender moved to a different endpoint";
impl ReceiverAttempts {
    pub fn first_hint(&self) -> Option<SourceHint> { self.0.lock().unwrap_or_else(|e| e.into_inner()).proven.first().cloned() }
    pub fn remember(&self, saved: &mut Vec<SourceHint>) {
        let mut g = self.0.lock().unwrap_or_else(|e| e.into_inner());
        if !std::mem::take(&mut g.changed) { return; }
        // Prefer proofs from this run and discard superseded or disproved
        // routes. The remainder are preferences only for a future Resume.
        let mut next = Vec::with_capacity((g.proven.len() + saved.len()).min(MAX_HINTS));
        next.extend(g.proven.iter().cloned());
        let remaining = MAX_HINTS - next.len();
        next.extend(saved.drain(..).filter(|s| !g.proven.iter().any(|h| h.matches(&s.record, s.endpoint))
            && !g.rejected.iter().any(|(id, endpoint)| s.matches(id, *endpoint))).take(remaining));
        *saved = next;
    }
    pub fn reconnect_hint(&self, host: &str, port: u16) -> Option<SourceHint> {
        let ip = host.parse::<IpAddr>().ok();
        self.0.lock().unwrap_or_else(|e| e.into_inner()).proven.iter()
            .find(|h| (h.host == host || ip == Some(h.endpoint.ip())) && h.endpoint.port() == port).cloned()
    }
    pub fn allowance(&self, record: &str, endpoint: Option<SocketAddr>) -> (bool, usize) {
        let g = self.0.lock().unwrap_or_else(|e| e.into_inner());
        (endpoint.is_some_and(|e| g.proven.iter().any(|h| h.matches(record, e))), 2 - g.failed as usize)
    }
    pub fn exhausted(&self) -> bool { self.0.lock().unwrap_or_else(|e| e.into_inner()).failed >= 2 }
    pub fn begin_at<'a>(&'a self, record: &'a str, actual: SocketAddr, host: &'a str) -> Result<ReceiverLease<'a>, String> {
        let actual = canonical(actual);
        let mut g = self.0.lock().unwrap_or_else(|e| e.into_inner());
        let known = g.proven.iter().any(|hint| hint.matches(record, actual));
        let revoke = if known { None } else {
            if usize::from(g.failed) + g.active.iter().filter(|a| !a.revoke.is_cancelled()).count() >= 2 { return Err(LIMIT.into()); }
            if g.active.iter().any(|a| a.record == record && a.endpoint == actual) {
                return Err("Already checking this unproven sender".into());
            }
            let revoke = CancellationToken::new();
            g.active.push(ActiveGuess { record: record.to_owned(), endpoint: actual, revoke: revoke.clone() });
            Some(revoke)
        };
        Ok(ReceiverLease { budget: self, record, actual, host, revoke })
    }
}
pub(super) struct ReceiverLease<'a> {
    budget: &'a ReceiverAttempts, record: &'a str, actual: SocketAddr, host: &'a str, revoke: Option<CancellationToken>,
}
impl ReceiverLease<'_> {
    pub async fn revoked(&self) {
        match &self.revoke { Some(token) => token.cancelled().await, None => std::future::pending().await }
    }
    pub fn verify<T>(mut self, check: impl FnOnce() -> Result<T, String>) -> Result<T, String> {
        // Serialize the decision and tag check: another stream of a formerly
        // proven endpoint may just have revoked its exemption. Never check
        // that endpoint's next reply without a new unproven reservation.
        let mut g = self.budget.0.lock().unwrap_or_else(|e| e.into_inner());
        let known = g.proven.iter().position(|hint| hint.matches(self.record, self.actual));
        if let Some(revoke) = self.revoke.take() {
            g.active.retain(|a| a.record != self.record || a.endpoint != self.actual);
            if revoke.is_cancelled() || (known.is_none() && g.failed >= 2) { return Err(LIMIT.into()); }
        } else if known.is_none() { return Err(LIMIT.into()); }
        match check() {
            Err(error) => {
                if let Some(i) = known { g.proven.remove(i); }
                g.failed = (g.failed + 1).min(2);
                if !g.rejected.iter().any(|(id, endpoint)| id == self.record && *endpoint == self.actual) {
                    g.rejected.push((self.record.to_owned(), self.actual));
                }
                g.changed = true;
                // A formerly trusted endpoint can fail while both unproven
                // slots are occupied. Revoke excess slots immediately; no
                // late reply from one of those dials may be checked.
                for a in g.active.iter().filter(|a| !a.revoke.is_cancelled()).skip(2 - usize::from(g.failed)) {
                    a.revoke.cancel();
                }
                Err(error)
            },
            Ok(tag) => {
                if known.is_none() && g.proven.len() < MAX_HINTS {
                    g.proven.push(SourceHint { record: self.record.to_owned(), endpoint: self.actual, host: self.host.to_owned() });
                    g.changed = true;
                }
                Ok(tag)
            },
        }
    }
}
impl Drop for ReceiverLease<'_> {
    fn drop(&mut self) {
        if self.revoke.is_some() {
            let mut g = self.budget.0.lock().unwrap_or_else(|e| e.into_inner());
            g.active.retain(|a| a.record != self.record || a.endpoint != self.actual);
            // No reply was checked, so cancellation or link loss cannot give
            // this source a password guess. Only verification can spend one.
        }
    }
}

pub(super) fn generate_code() -> Result<String, String> {
    const RANGE: u32 = 100_000_000;
    loop {
        let n = getrandom::u32().map_err(|_| "Could not securely generate a share code")?;
        // Reject the short remainder, not just a biased modulo reduction.
        if n < u32::MAX - (u32::MAX % RANGE) { return Ok(format!("{:08}", n % RANGE)); }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::{atomic::{AtomicUsize, Ordering}, Arc};

    fn ip(n: u8) -> IpAddr { [192, 0, 2, n].into() }
    fn addr(n: u8) -> SocketAddr { SocketAddr::new(ip(n), 4321) }
    fn host(n: u8) -> HostKey { addr(n).into() }

    #[test]
    fn host_window_includes_outstanding_and_lockout_starts_on_eighth_failure() {
        let mut c = Counts::default();
        let t = Instant::now();
        for _ in 0..7 { c.begin(host(1), t).unwrap(); assert!(!c.end(host(1), false, t)); }
        let later = t + Duration::from_secs(29);
        c.begin(host(1), later).unwrap();
        assert_eq!(c.begin(host(1), later), Err("busy"));
        c.end(host(1), false, later);
        assert_eq!(c.begin(host(1), t + HOST_WINDOW), Err("auth-throttled"));
        assert!(c.begin(host(1), later + HOST_WINDOW).is_ok());
    }

    #[test]
    fn trusted_reconnects_skip_global_caps_but_still_lock_and_expire() {
        let mut c = Counts::default();
        let t = Instant::now();
        c.begin(host(1), t).unwrap(); c.end(host(1), true, t);
        for n in 2..34 { c.begin(host(n), t).unwrap(); }
        assert_eq!(c.begin(host(34), t), Err("busy"));
        for _ in 0..16 { c.begin(host(1), t).unwrap(); }
        assert_eq!(c.begin(host(1), t), Err("busy"));
        c.end(host(1), false, t);
        assert_eq!(c.begin(host(1), t), Err("busy"), "One failure revokes trust");
        for _ in 1..8 { c.end(host(1), false, t); }
        c.end(host(1), true, t);
        assert_eq!(c.begin(host(1), t), Err("auth-throttled"), "A late proof cannot lift the lockout");
        c.begin(host(1), t + TRUST_WINDOW).unwrap();
        assert_eq!(c.begin(host(1), t + TRUST_WINDOW + Duration::from_nanos(1)), Err("busy"));
    }

    #[test]
    fn share_window_includes_pending_across_different_hosts() {
        let mut c = Counts::default();
        let t = Instant::now();
        c.begin(host(100), t).unwrap(); c.end(host(100), true, t);
        for n in 1..64 { c.begin(host(n), t).unwrap(); c.end(host(n), false, t); }
        c.begin(host(64), t).unwrap();
        assert_eq!(c.begin(host(65), t), Err("busy"));
        c.end(host(64), false, t);
        assert_eq!(c.begin(host(65), t + SHARE_WINDOW - Duration::from_nanos(1)), Err("busy"));
        c.begin(host(100), t).unwrap(); c.end(host(100), true, t);
        c.begin(host(65), t + SHARE_WINDOW).unwrap();
    }

    #[test]
    fn lifetime_reservations_count_abandoned_exchanges_and_retire_once() {
        let notifications = Arc::new(AtomicUsize::new(0));
        let counter = notifications.clone();
        let limiter = SeedLimiter::new(Some(Arc::new(move |msg| {
            assert_eq!(msg, RETIRED);
            counter.fetch_add(1, Ordering::Relaxed);
        })));
        limiter.counts.lock().unwrap().total = LIFETIME - 2;
        let a = limiter.begin(addr(1)).unwrap();
        let b = limiter.begin(addr(2)).unwrap();
        assert_eq!(limiter.begin(addr(3)).err().as_deref(), Some("busy"));
        a.prove();
        let last = limiter.begin(addr(1)).unwrap();
        drop(b);
        assert_eq!(limiter.begin(addr(1)).err().as_deref(), Some("busy"));
        drop(last);
        assert_eq!(limiter.begin(addr(1)).err().as_deref(), Some("code-retired"));
        assert_eq!(notifications.load(Ordering::Relaxed), 1);
    }

    #[test]
    fn seed_link_local_trust_and_lockout_follow_interface_not_port() {
        let limiter = SeedLimiter::new(None);
        let awdl = "[fe80::1%3]:49152".parse().unwrap();
        let awdl_redial = "[fe80::1%3]:49153".parse().unwrap();
        let lan = "[fe80::1%4]:49152".parse().unwrap();
        limiter.begin(awdl).unwrap().prove();
        let pending: Vec<_> = (1..=32).map(|n| limiter.begin(addr(n)).unwrap()).collect();
        limiter.begin(awdl_redial).unwrap().prove();
        assert_eq!(limiter.begin(lan).err().as_deref(), Some("busy"), "A different interface cannot inherit trust");
        drop(pending);
        for port in 1..=8 {
            let mut dial = awdl;
            dial.set_port(port);
            drop(limiter.begin(dial).unwrap());
        }
        assert_eq!(limiter.begin(awdl_redial).err().as_deref(), Some("auth-throttled"));
        limiter.begin(lan).unwrap().prove();
    }

    #[test]
    fn seed_ipv4_mapped_and_global_hosts_cannot_split_budgets_by_scope_or_port() {
        for (a, b) in [
            ("[::ffff:192.0.2.12%3]:1", "192.0.2.12:2"),
            ("[2001:db8::1%3]:1", "[2001:db8::1%4]:2"),
        ] {
            let limiter = SeedLimiter::new(None);
            for _ in 0..8 { drop(limiter.begin(a.parse().unwrap()).unwrap()); }
            assert_eq!(limiter.begin(b.parse().unwrap()).err().as_deref(), Some("auth-throttled"));
        }
    }

    #[test]
    fn unfinished_receiver_slots_are_exclusive_but_only_checked_replies_spend_guesses() {
        let b = ReceiverAttempts::default();
        let first = b.begin_at("r1", addr(1), "one").unwrap();
        assert!(b.begin_at("r1", addr(1), "alias").is_err());
        let second = b.begin_at("r2", addr(1), "alias").unwrap();
        assert!(b.begin_at("r1", addr(2), "one").is_err());
        drop(second); // Cancel before checking the reply.
        let different_port = SocketAddr::new(ip(1), 4322);
        let other = b.begin_at("r1", different_port, "one").unwrap();
        assert!(first.verify(|| Err::<(), _>("wrong code".into())).is_err());
        assert!(b.begin_at("r3", addr(3), "three").is_err());
        assert!(other.verify(|| Err::<(), _>("wrong code".into())).is_err());
        assert!(b.exhausted());
        assert!(b.begin_at("r1", addr(1), "one").is_err());
    }

    #[test]
    fn proof_is_record_and_actual_endpoint_and_revocation_precedes_tag_check() {
        let b = ReceiverAttempts::default();
        let mapped: SocketAddr = "[::ffff:192.0.2.1]:4321".parse().unwrap();
        b.begin_at("r1", mapped, "one").unwrap().verify(|| Ok(())).unwrap();
        let real = b.begin_at("r1", addr(1), "one").unwrap();
        let parallel = b.begin_at("r1", addr(1), "one").unwrap();
        let moved = b.begin_at("r1", addr(2), "one").unwrap();
        let alias = b.begin_at("r2", addr(1), "one").unwrap();
        assert!(alias.verify(|| Err::<(), _>("wrong code".into())).is_err());
        assert!(real.verify(|| Err::<(), _>("wrong code".into())).is_err());
        assert!(moved.verify(|| -> Result<(), String> { panic!("Must not check a third candidate") }).is_err());
        assert!(parallel.verify(|| -> Result<(), String> { panic!("Revocation precedes parallel tag checks") }).is_err());
        assert!(b.first_hint().is_none());
    }

    #[tokio::test]
    async fn formerly_proven_failure_shrinks_parallel_slots_immediately() {
        let budget = ReceiverAttempts::default();
        budget.begin_at("known", addr(1), "one").unwrap().verify(|| Ok(())).unwrap();
        let known = budget.begin_at("known", addr(1), "one").unwrap();
        let first = budget.begin_at("first", addr(2), "two").unwrap();
        let excess = budget.begin_at("excess", addr(3), "three").unwrap();
        assert!(known.verify(|| Err::<(), _>("mismatch".into())).is_err());
        tokio::time::timeout(Duration::from_secs(1), excess.revoked()).await.unwrap();
        first.verify(|| Ok(())).unwrap();
        assert!(excess.verify(|| -> Result<(), String> { panic!("A revoked slot cannot be reused") }).is_err());
        let mut saved = vec![SourceHint { record: "known".into(), host: "one".into(), endpoint: addr(1) }];
        budget.remember(&mut saved);
        assert_eq!(saved.len(), 1);
        assert_eq!(saved[0].record, "first");
    }

    #[test]
    fn proven_endpoint_survives_unrelated_mismatches_but_saved_hint_grants_no_new_exemption() {
        let b = ReceiverAttempts::default();
        b.begin_at("real", addr(1), "one").unwrap().verify(|| Ok(())).unwrap();
        for name in ["impostor", "other record, same endpoint"] {
            assert!(b.begin_at(name, addr(1), "one").unwrap().verify(|| Err::<(), _>("mismatch".into())).is_err());
        }
        b.begin_at("real", addr(1), "new dial alias").unwrap().verify(|| Ok(())).unwrap();
        let h = b.first_hint().unwrap();
        let retry = ReceiverAttempts::default();
        assert_eq!(retry.allowance(&h.record, Some(h.endpoint)), (false, 2));
        let a: SocketAddr = "[fe80::1%3]:4321".parse().unwrap();
        let b: SocketAddr = "[fe80::1%4]:4321".parse().unwrap();
        assert_ne!(canonical(a), canonical(b));
    }
}
