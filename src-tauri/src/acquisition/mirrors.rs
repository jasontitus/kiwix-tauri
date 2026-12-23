// SPDX-License-Identifier: GPL-3.0-or-later
//! Continuing a partly downloaded archive from another server: a mirror from
//! its Metalink, or wherever a link that redirects leads now.
#![forbid(unsafe_code)]
#[allow(unused_imports)]
use super::*;
use sha1::Sha1;

/// How long one mirror may take to show that it can continue the download.
const PROBE_TIMEOUT: Duration = Duration::from_secs(20);
const CHECKING: &str = "Kiwix is checking what is already downloaded, to continue from another download server";

/// The hash of every `length` bytes of the archive, from its Metalink.
#[derive(Debug, PartialEq, Eq)]
pub(super) struct Pieces {
    pub(super) length: u64,
    pub(super) sha1: Vec<[u8; 20]>,
}

/// A mirror that offers the rest of the archive, and what identifies its copy.
struct Mirror {
    url: String,
    etag: Option<String>,
    last_modified: Option<String>,
    validator: String,
}

pub(super) fn is_metalink(source: &Url) -> bool {
    source.scheme() != "kiwix-library"
        && (source.path().ends_with(".meta4") || source.path().ends_with(".metalink"))
}

/// Whether hashes can prove which kept bytes are good, so that they survive a
/// changed or damaged copy.
pub(super) fn provable(stored: &StoredJob) -> bool {
    stored.job.sha256.is_some() && Url::parse(&stored.job.url).is_ok_and(|source| is_metalink(&source))
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum MirrorChoice {
    /// The current mirror still offers the archive the kept bytes belong to.
    Answers,
    /// The original link works, but leads to a copy that cannot continue the
    /// kept bytes. Nothing changed.
    Elsewhere,
    /// Nothing changed: no mirror qualifies now, or a stop arrived.
    Unchanged,
    /// Nothing changed. The Metalink could not be fetched or read, so this says
    /// nothing about the kept bytes.
    Unknown,
    /// Nothing changed, and no mirror can qualify: the Metalink has no hashes
    /// for the pieces, or they contradict the one for the whole file.
    Unproven,
    /// Nothing changed. The Metalink now describes another file.
    Replaced,
    /// The download now continues from another mirror.
    Moved,
}

/// What `choose_mirror` may do about the mirror that just failed.
pub(super) struct Search<'a> {
    /// Do not stay with the current mirror just because it answers now.
    pub(super) leave: bool,
    /// Mirrors that failed since the last progress. They are not asked again.
    pub(super) tried: &'a [String],
    /// The kept bytes are at fault, not the current mirror's reach. It may
    /// serve them again after they were checked, if no other mirror can.
    pub(super) current_last: bool,
    /// Every byte arrived, but the archive failed its checksum.
    pub(super) damaged: bool,
    /// A damaged archive without one good piece may be fetched again.
    pub(super) refetch: bool,
    /// Nothing was added since the kept bytes were last checked.
    pub(super) checked: bool,
}

/// Finds the mirror to continue a download with kept bytes from, after the
/// current one failed. That one stays if it answers now, unless `leave`: often
/// this device was offline, and checking a large part takes minutes. No
/// validator is shared between mirrors, so this needs two other proofs: the
/// Metalink must still name the same whole-file SHA-256, which the finished
/// archive has to match before it is published, and every kept piece must match
/// its own hash. Bytes without such a proof are fetched again. Without a mirror
/// that qualifies nothing changes. The caller checks `signal` afterwards.
pub(super) async fn choose_mirror(
    inner: &Arc<Inner>,
    id: &str,
    signal: &mut watch::Receiver<Signal>,
    search: Search<'_>,
) -> Result<MirrorChoice, String> {
    use MirrorChoice::{Answers, Moved, Replaced, Unchanged, Unknown, Unproven};
    let stored = inner.snapshot(id)?;
    if is_redirected(&stored) {
        return choose_redirect(inner, id, signal, search.leave, &stored).await;
    }
    let (Some(current), Some(size), Some(_)) = (&stored.transfer_url, stored.expected_size, &stored.job.sha256) else {
        return Ok(Unchanged);
    };
    let source = download_url(inner, id, &stored.job.url)?;
    if !is_metalink(&source) || stored.native.is_some() || *signal.borrow() != Signal::Run {
        return Ok(Unchanged);
    }
    let network_denied = download_denied(inner, id);
    tokio::pin!(network_denied);
    let slots = Arc::clone(&inner.slots);
    let mut lookup_signal = signal.clone();
    let lookup = async {
        if !search.leave {
            if let Some(mirror) = probe(inner, id, current, size).await {
                if validator(&stored) == Some(&mirror.validator) { return Err(Answers); }
            }
        }
        let resolved = resolve_metalink(inner, &source, &mut lookup_signal, Some(current)).await.map_err(|_| Unknown)?;
        if resolved.size != size || (resolved.sha256.is_some() && resolved.sha256 != stored.job.sha256) {
            return Err(Replaced);
        }
        let pieces = resolved.pieces.filter(|_| resolved.sha256.is_some()).ok_or(Unproven)?;
        let others = resolved.mirrors.iter().filter(|url| *url != current && !search.tried.contains(url));
        for url in others.chain(search.current_last.then_some(current)) {
            if let Some(mirror) = probe(inner, id, url, size).await {
                // Reading the part back needs a transfer slot; asking did not.
                let permit = slots.acquire_owned().await.map_err(|_| Unchanged)?;
                return Ok((permit, pieces, mirror));
            }
        }
        Err(Unchanged)
    };
    let found = tokio::select! {
        biased;
        _ = &mut network_denied => return Ok(Unchanged),
        _ = signal.changed() => return Ok(Unchanged),
        found = lookup => found,
    };
    let (_permit, pieces, mirror) = match found {
        Ok(found) => found,
        Err(choice) => return Ok(choice),
    };

    let (_, part) = paths(&stored.job)?;
    let file = open_part(&part)?;
    if let Some(ownership) = &stored.part_ownership {
        if !ownership.matches(&part, &file)? {
            return Err("Owned HTTP part was replaced; refusing to resume writes".into());
        }
    }
    let part_length = file.metadata().map_err(|e| e.to_string())?.len();
    let plan = valid_segment_plan(&stored).filter(|plan| plan_fits(plan, part_length)).cloned();
    let runs = match &plan {
        Some(plan) => kept_runs(plan),
        // Local verification decides about a part that is already whole.
        None if stored.segmented || part_length > size || (part_length == size && !search.damaged) => return Ok(Unchanged),
        None => vec![(0, part_length)],
    };
    let previous = stored.job.waiting.clone();
    inner.update_memory(id, |stored| {
        if stored.job.status == "queued" { stored.job.waiting = Some(CHECKING.into()); }
    })?;
    let stop = Arc::new(std::sync::atomic::AtomicBool::new(false));
    let stopped = Arc::clone(&stop);
    #[cfg(test)]
    let delay = Duration::from_millis(inner.hash_delay.load(Ordering::Acquire));
    let mut check = tokio::task::spawn_blocking(move || {
        let good = check_pieces(&file, &pieces, size, &runs, search.checked, || {
            #[cfg(test)]
            std::thread::sleep(delay);
            stopped.load(Ordering::Acquire)
        });
        (file, pieces.length, good)
    });
    let checked = tokio::select! {
        biased;
        _ = &mut network_denied => None,
        _ = signal.changed() => None,
        checked = &mut check => Some(checked),
    };
    let Some(checked) = checked else {
        // The part must be closed before the stop is acknowledged.
        stop.store(true, Ordering::Release);
        let _ = check.await;
        inner.update_memory(id, |stored| {
            if stored.job.waiting.as_deref() == Some(CHECKING) { stored.job.waiting = previous; }
        })?;
        return Ok(Unchanged);
    };
    let (file, length, good) = checked.map_err(|e| format!("Checking the downloaded part: {e}"))?;
    let good = good.map_err(|e| format!("Checking the downloaded part: {e}"))?.unwrap_or_default();

    if search.damaged && good.iter().all(|good| *good) {
        return Ok(Unproven);
    }
    if search.damaged && !search.refetch && !good.contains(&true) {
        return Ok(Unchanged);
    }

    // Nothing below waits, so a stop cannot separate the part from its row.
    let plan = if search.damaged {
        Some(repair_plan(&good, length, size, &mirror.validator))
    } else {
        plan.map(|plan| realign(&plan, &good, length, &mirror.validator))
    };
    let kept = match &plan {
        Some(plan) => plan.durable(),
        None => {
            // Shortened first: until the row is saved, the kept start still
            // belongs to the earlier mirror's validator too.
            let kept = good_until(&good, length, 0, size);
            file.set_len(kept).and_then(|()| file.sync_all())
                .map_err(|e| format!("Shortening the downloaded part: {e}"))?;
            kept
        }
    };
    let host = Url::parse(&mirror.url).ok().and_then(|url| url.host_str().map(str::to_owned)).unwrap_or_default();
    inner.update(id, |stored| {
        stored.transfer_url = Some(mirror.url);
        stored.etag = mirror.etag;
        stored.last_modified = mirror.last_modified;
        stored.segmented = plan.is_some();
        stored.segments = plan;
        stored.verification = None;
        stored.job.downloaded = kept;
        stored.job.waiting = None;
    })?;
    crate::diagnostics::record(&inner.store, "downloads", Some(&format!("Continuing a download from another server: {host}")));
    Ok(Moved)
}

/// Whether a plain link led to another address, which `transfer_url` keeps.
pub(super) fn is_redirected(stored: &StoredJob) -> bool {
    let Some(transfer) = &stored.transfer_url else { return false };
    stored.native.is_none()
        && Url::parse(&stored.job.url).is_ok_and(|source| {
            source.as_str() != transfer && source.scheme() != "kiwix-library" && !is_metalink(&source)
        })
}

/// Keeps the address a range came from, for the next start, when a saved layout
/// was still asking the original link: one from an earlier version of Kiwix, or
/// one that was saved before its first byte. This run goes on through the link,
/// because some links hand out addresses that work only once.
pub(super) fn remember_redirect(inner: &Inner, id: &str, asked: &Url, led_to: &Url) -> Result<(), String> {
    let unknown = |stored: &StoredJob| {
        stored.native.is_none()
            && stored.transfer_url.as_deref() == Some(asked.as_str())
            && Url::parse(&stored.job.url).is_ok_and(|link| link == *asked)
    };
    if led_to == asked || checked_url(led_to.as_str(), true).is_err() || !unknown(&inner.snapshot(id)?) {
        return Ok(());
    }
    inner.update(id, |stored| if unknown(stored) { stored.transfer_url = Some(led_to.to_string()) })
}

/// Like `choose_mirror`, for a plain link that redirects. Such a link has no
/// hashes, so kept bytes move only to a copy with the same validator. That
/// covers a redirect address that expired.
async fn choose_redirect(
    inner: &Arc<Inner>,
    id: &str,
    signal: &mut watch::Receiver<Signal>,
    leave: bool,
    stored: &StoredJob,
) -> Result<MirrorChoice, String> {
    use MirrorChoice::{Answers, Elsewhere, Moved, Unchanged};
    if *signal.borrow() != Signal::Run {
        return Ok(Unchanged);
    }
    let same = |response: &TransferResponse| {
        offer(response, stored.job.total).is_some_and(|validator| super::validator(stored) == Some(&validator))
    };
    let lookup = async {
        if !leave {
            let current = stored.transfer_url.as_deref().unwrap_or_default();
            if ask(inner, id, current).await.is_some_and(|response| same(&response)) {
                return Ok(Answers);
            }
        }
        let Some(mut response) = ask(inner, id, &stored.job.url).await else { return Ok(Unchanged) };
        if !same(&response) {
            // An error page is no copy, whatever its status says.
            let archive = match response.status() {
                reqwest::StatusCode::PARTIAL_CONTENT => header_text(response.headers(), CONTENT_RANGE.as_str())
                    .as_deref().and_then(parse_range).is_some_and(|range| range.total >= 80),
                reqwest::StatusCode::OK => tokio::time::timeout(PROBE_TIMEOUT, archive_start(&mut response)).await
                    .is_ok_and(|start| matches!(start, Ok(Some(_)))),
                _ => false,
            };
            return Ok(if archive { Elsewhere } else { Unchanged });
        }
        let url = response.final_url().map(Url::to_string);
        inner.update(id, |stored| stored.transfer_url = url)?;
        Ok(Moved)
    };
    let network_denied = download_denied(inner, id);
    tokio::select! {
        biased;
        _ = network_denied => Ok(Unchanged),
        _ = signal.changed() => Ok(Unchanged),
        choice = lookup => choice,
    }
}

/// Asks a server for the first byte.
async fn ask(inner: &Inner, id: &str, url: &str) -> Option<TransferResponse> {
    let mut headers = http::HeaderMap::new();
    headers.insert(ACCEPT_ENCODING, http::HeaderValue::from_static("identity"));
    headers.insert(RANGE, http::HeaderValue::from_static("bytes=0-0"));
    let request = download_request(inner, id, download_url(inner, id, url).ok()?, headers);
    tokio::time::timeout(PROBE_TIMEOUT, request).await.ok()?.ok()
}

/// The validator of a server that answered `ask`, if it can continue a
/// download: it has a file of the right size, serves ranges and identifies it.
fn offer(response: &TransferResponse, size: Option<u64>) -> Option<String> {
    let range = header_text(response.headers(), CONTENT_RANGE.as_str()).as_deref().and_then(parse_range)?;
    let fits = response.status() == reqwest::StatusCode::PARTIAL_CONTENT
        && (range.start, range.end) == (0, 0)
        && size.is_none_or(|size| size == range.total)
        && response.headers().get(CONTENT_ENCODING).is_none_or(|value| value.as_bytes() == b"identity");
    if fits { response_validator(response.headers()) } else { None }
}

async fn probe(inner: &Inner, id: &str, url: &str, size: u64) -> Option<Mirror> {
    let response = ask(inner, id, url).await?;
    let validator = offer(&response, Some(size))?;
    let (etag, last_modified) = response_identity(response.headers());
    Some(Mirror { url: url.to_owned(), etag, last_modified, validator })
}

/// The kept bytes as `(start, end)` stretches, joined across finished ranges.
fn kept_runs(plan: &SegmentPlan) -> Vec<(u64, u64)> {
    let mut runs: Vec<(u64, u64)> = Vec::new();
    for range in plan.ranges.iter().filter(|range| range.done > 0) {
        match runs.last_mut() {
            Some(last) if last.1 == range.start => last.1 += range.done,
            _ => runs.push((range.start, range.start + range.done)),
        }
    }
    runs
}

/// Which pieces lie wholly inside `runs` and match their hash. With `checked`
/// they are known to match. `None` when `stop` ended the pass.
fn check_pieces(
    mut file: &File,
    pieces: &Pieces,
    size: u64,
    runs: &[(u64, u64)],
    checked: bool,
    stop: impl Fn() -> bool,
) -> std::io::Result<Option<Vec<bool>>> {
    let mut good = vec![false; pieces.sha1.len()];
    let mut buffer = vec![0u8; 1024 * 1024];
    for &(start, end) in runs {
        let first = start.div_ceil(pieces.length);
        // A piece can be longer than the file, too long even to seek to.
        if first >= pieces.sha1.len() as u64 {
            continue;
        }
        file.seek(std::io::SeekFrom::Start(first.saturating_mul(pieces.length)))?;
        for piece in first..pieces.sha1.len() as u64 {
            let mut left = pieces.length.min(size - piece * pieces.length);
            if piece * pieces.length + left > end {
                break;
            }
            if checked {
                good[piece as usize] = true;
                continue;
            }
            let mut hash = Sha1::new();
            while left > 0 {
                if stop() {
                    return Ok(None);
                }
                let count = left.min(buffer.len() as u64) as usize;
                file.read_exact(&mut buffer[..count])?;
                hash.update(&buffer[..count]);
                left -= count as u64;
            }
            good[piece as usize] = hash.finalize().as_slice() == pieces.sha1[piece as usize];
        }
    }
    Ok(Some(good))
}

/// How many bytes from `start`, the beginning of a piece, up to `end` lie in
/// good pieces without a gap.
fn good_until(good: &[bool], length: u64, start: u64, end: u64) -> u64 {
    let first = start / length;
    let count = good.iter().skip(first as usize).take_while(|good| **good).count() as u64;
    (first + count).saturating_mul(length).min(end).saturating_sub(start)
}

/// The same layout for another mirror. Only whole pieces have a hash, so each
/// boundary moves up to the next piece, and each range keeps its good start.
fn realign(plan: &SegmentPlan, good: &[bool], length: u64, validator: &str) -> SegmentPlan {
    let mut starts: Vec<u64> = plan.ranges.iter()
        .map(|range| range.start.div_ceil(length).saturating_mul(length))
        .filter(|start| *start < plan.total)
        .collect();
    starts.dedup();
    let ends: Vec<u64> = starts.iter().skip(1).copied().chain([plan.total]).collect();
    let ranges = starts.into_iter().zip(ends)
        .map(|(start, end)| SegmentRange { start, end: end - 1, done: good_until(good, length, start, end) })
        .collect();
    SegmentPlan { total: plan.total, validator: validator.to_owned(), ranges }
}

/// A layout that keeps the longest good stretches of a damaged archive. Each
/// range starts with one, so what lies between them is fetched again.
fn repair_plan(good: &[bool], length: u64, total: u64, validator: &str) -> SegmentPlan {
    let mut stretches: Vec<(usize, usize)> = Vec::new();
    for (piece, _) in good.iter().enumerate().filter(|(_, good)| **good) {
        match stretches.last_mut() {
            Some((start, count)) if *start + *count == piece => *count += 1,
            _ => stretches.push((piece, 1)),
        }
    }
    stretches.sort_by_key(|(_, count)| std::cmp::Reverse(*count));
    stretches.truncate(SEGMENT_COUNT);
    let mut starts: Vec<u64> = stretches.iter().map(|(start, _)| *start as u64 * length).chain([0]).collect();
    starts.sort_unstable();
    starts.dedup();
    let ends: Vec<u64> = starts.iter().skip(1).copied().chain([total]).collect();
    let ranges = starts.into_iter().zip(ends)
        .map(|(start, end)| SegmentRange { start, end: end - 1, done: good_until(good, length, start, end) })
        .collect();
    SegmentPlan { total, validator: validator.to_owned(), ranges }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_whole_pieces_with_the_right_hash_are_kept() {
        // Three ranges over ten pieces of 100 bytes and a last one of 50. The
        // first is finished, so the piece it shares with the second counts.
        let body: Vec<u8> = (0..1050u32).map(|n| (n * 7 % 251) as u8).collect();
        let mut pieces = Pieces { length: 100, sha1: body.chunks(100).map(|piece| Sha1::digest(piece).into()).collect() };
        let range = |start, end, done| SegmentRange { start, end, done };
        let plan = SegmentPlan {
            total: 1050,
            validator: "\"a\"".into(),
            ranges: vec![range(0, 349, 350), range(350, 699, 230), range(700, 1049, 350)],
        };
        assert_eq!(kept_runs(&plan), [(0, 580), (700, 1050)]);
        let mut file = tempfile::tempfile().unwrap();
        file.write_all(&body).unwrap();
        let check = |pieces: &Pieces| check_pieces(&file, pieces, 1050, &kept_runs(&plan), false, || false).unwrap().unwrap();
        let next = realign(&plan, &check(&pieces), 100, "\"b\"");
        assert_eq!(next.ranges, [range(0, 399, 400), range(400, 699, 100), range(700, 1049, 350)]);
        assert!(next.covers(1050, "\"b\""));

        // A wrong piece ends what its range keeps, and nothing else.
        pieces.sha1[1] = [0; 20];
        pieces.sha1[10] = [0; 20];
        let next = realign(&plan, &check(&pieces), 100, "\"b\"");
        assert_eq!(next.ranges, [range(0, 399, 100), range(400, 699, 100), range(700, 1049, 300)]);
        assert_eq!(check_pieces(&file, &pieces, 1050, &[(0, 1050)], false, || true).unwrap(), None);

        // Checked before: the same pieces count without reading them again.
        let known = check_pieces(&file, &pieces, 1050, &kept_runs(&next), true, || panic!("read again")).unwrap().unwrap();
        assert_eq!(realign(&next, &known, 100, "\"c\"").ranges, next.ranges);
        // A piece longer than the file, from a broken list, proves nothing.
        let endless = Pieces { length: u64::MAX, sha1: vec![[0; 20]] };
        assert_eq!(check_pieces(&file, &endless, 1050, &[(500, 700)], false, || false).unwrap(), Some(vec![false]));
    }

    #[test]
    fn a_repair_keeps_the_longest_good_stretches() {
        let range = |start, end, done| SegmentRange { start, end, done };
        let plan = |bad: &[usize]| {
            let good: Vec<bool> = (0..20).map(|piece| !bad.contains(&piece)).collect();
            let plan = repair_plan(&good, 100, 1950, "\"b\"");
            assert!(plan.covers(1950, "\"b\""), "{plan:?}");
            plan.ranges
        };
        assert_eq!(plan(&[7]), [range(0, 799, 700), range(800, 1949, 1150)]);
        assert_eq!(plan(&[0]), [range(0, 99, 0), range(100, 1949, 1850)]);
        assert_eq!(plan(&[19]), [range(0, 1949, 1900)]);
        // Six stretches: the two shortest, pieces 12 and 14, are fetched too.
        assert_eq!(plan(&[3, 7, 11, 13, 15]), [range(0, 399, 300), range(400, 799, 300), range(800, 1599, 300), range(1600, 1949, 350)]);
        assert_eq!(plan(&(0..20).collect::<Vec<_>>()), [range(0, 1949, 0)]);
    }

    #[test]
    fn ranges_inside_one_piece_join() {
        let range = |start, end, done| SegmentRange { start, end, done };
        let plan = SegmentPlan { total: 90, validator: "\"a\"".into(), ranges: vec![range(0, 29, 30), range(30, 59, 5), range(60, 89, 0)] };
        let next = realign(&plan, &[false], 100, "\"b\"");
        assert_eq!(next.ranges, [range(0, 89, 0)]);
        assert!(next.covers(90, "\"b\""));
    }
}
