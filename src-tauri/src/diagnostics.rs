// SPDX-License-Identifier: GPL-3.0-or-later
//! Opt-in bounded local diagnostics; never network telemetry or article history.
#![forbid(unsafe_code)]
use crate::store::Store;
use serde_json::{json, Value};
use std::{io::{Read, Write}, sync::Mutex};
static LOG_LOCK: Mutex<()> = Mutex::new(());
const LIMIT: u64 = 2 * 1024 * 1024;

fn safe_operation(operation: &str) -> &str {
    match operation {
        "check_integrity" | "diagnostics_integrity" | "cancel_integrity"
        | "search" | "suggest" | "import_archives" | "scan_folder" | "relink_book"
        | "start_download" | "resume_download" | "pause_download" | "cancel_download"
        | "save_settings" | "snapshot" | "diagnostics" | "library_maintenance" => operation,
        "frontend_ready" => "frontend_ready",
        _ => "application_operation",
    }
}

fn export_events(raw: &str) -> String {
    let mut output = String::new();
    for line in raw.lines() {
        let Ok(event) = serde_json::from_str::<Value>(line) else { continue };
        let Some(time) = event["time"].as_str().and_then(crate::timestamps::normalized) else { continue };
        let level = if event["level"] == "error" { "error" } else { "info" };
        let category = match event["category"].as_str() {
            Some(category @ ("permission" | "capacity" | "network" | "archive" | "state" | "operation")) => Some(category),
            _ => None,
        };
        let operation = safe_operation(event["operation"].as_str().unwrap_or(""));
        // Old or externally modified logs never export arbitrary fields/values.
        let safe = json!({"time":time,"level":level,"category":category,"operation":operation});
        output.push_str(&safe.to_string());
        output.push('\n');
    }
    output
}

pub fn record(store: &Store, operation: &str, error: Option<&str>) {
    let Ok(settings) = store.settings() else { return };
    if !settings.diagnostics_enabled || settings.private_mode || settings.read_only {
        return;
    }
    if error.is_none() && !matches!(settings.log_level.as_str(), "info" | "debug") {
        return;
    }
    // Never log arbitrary command arguments, URLs, tokens, article names or paths.
    let category = error.map(|error| {
        if error.contains("permission") || error.contains("Permission") {
            "permission"
        } else if error.contains("space") || error.contains("capacity") {
            "capacity"
        } else if error.contains("network") || error.contains("HTTP") {
            "network"
        } else if error.contains("archive") || error.contains("Archive") {
            "archive"
        } else if error.contains("state") || error.contains("profile") {
            "state"
        } else {
            "operation"
        }
    });
    let operation = safe_operation(operation);
    let event = json!({"time":crate::timestamps::now(),"level":if error.is_some(){"error"}else{"info"},"operation":operation,"category":category,"os":std::env::consts::OS,"version":env!("CARGO_PKG_VERSION")});
    let Ok(_guard) = LOG_LOCK.lock() else { return };
    let path = store.data_dir().join("diagnostics.jsonl");
    let existing_len = match std::fs::symlink_metadata(&path) {
        Ok(m) if !m.file_type().is_file() => {
            eprintln!("Cannot write opt-in diagnostics: refusing non-regular diagnostics file");
            return;
        }
        Ok(m) => Some(m.len()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => None,
        Err(error) => {
            eprintln!("Cannot write opt-in diagnostics: {error}");
            return;
        }
    };
    if existing_len.is_some_and(|len| len > LIMIT) {
        let prev = store.data_dir().join("diagnostics.previous.jsonl");
        match std::fs::symlink_metadata(&prev) {
            Ok(m) if m.file_type().is_file() => {
                let _ = std::fs::rename(&path, prev);
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                let _ = std::fs::rename(&path, prev);
            }
            _ => {
                eprintln!("Cannot rotate opt-in diagnostics: refusing non-regular previous diagnostics file");
                return;
            }
        }
    }
    let mut options = std::fs::OpenOptions::new();
    options.create(true).append(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600).custom_flags(libc::O_NOFOLLOW | libc::O_CLOEXEC);
    }
    match options.open(path) {
        Ok(mut file) => {
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                let _ = file.set_permissions(std::fs::Permissions::from_mode(0o600));
            }
            #[cfg(windows)]
            if let Ok(dup) = file.try_clone() {
                let cap_file = cap_std::fs::File::from_std(dup);
                let _ = win_security::restrict_file(&cap_file);
            }
            let _ = writeln!(file, "{event}");
        }
        Err(error) => eprintln!("Cannot write opt-in diagnostics: {error}"),
    }
}

pub fn report(store: &Store) -> Result<Value, String> {
    let state = store.read()?;
    let log = store.data_dir().join("diagnostics.jsonl");
    let events = if !state.settings.private_mode
        && std::fs::symlink_metadata(&log).is_ok_and(|m| m.file_type().is_file() && m.len() <= LIMIT * 2)
    {
        let mut options = std::fs::OpenOptions::new();
        options.read(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.custom_flags(libc::O_NOFOLLOW | libc::O_CLOEXEC);
        }
        let file = options.open(log).map_err(|e| e.to_string())?;
        if !file.metadata().map_err(|e| e.to_string())?.is_file() {
            String::new()
        } else {
            let mut raw = String::new();
            file.take(LIMIT * 2).read_to_string(&mut raw).map_err(|e| e.to_string())?;
            export_events(&raw)
        }
    } else {
        String::new()
    };
    let integrity = crate::integrity::summary(store)?;
    Ok(
        json!({"application":"Kiwix","version":env!("CARGO_PKG_VERSION"),"os":std::env::consts::OS,"architecture":std::env::consts::ARCH,"books":state.books.len(),"missing":state.books.iter().filter(|b|!b.available).count(),"privateMode":state.settings.private_mode,"readOnly":state.settings.read_only,"telemetry":false,"localEvents":events,"integrity":integrity}),
    )
}

/// Per-archive ordinals correspond to the retained run order shown locally.
/// Never export identifiers, titles, paths or untrusted error strings.
pub fn integrity_run(job: &crate::integrity::Job) -> Value {
    let archives: Vec<_> = job.targets.iter().enumerate().map(|(index, target)| {
        let result = job.results.get(index).filter(|result| result.book_id == target.book_id
            && result.installation_id == target.installation_id);
        json!({"archive":index+1,
            "state":if result.is_some() { "completed" } else if job.running && job.book_id.as_deref() == Some(target.book_id.as_str()) { "current" } else if job.running { "queued" } else { "not-checked" },
            "status":result.map(|result| match result.status.as_str() {
                status @ ("valid" | "invalid" | "unavailable") => status, _ => "unknown"
            }).unwrap_or("unknown"),
            "checkedAt":result.and_then(|result| result.checked_at.as_deref())
                .and_then(crate::timestamps::normalized),
            "persisted":result.is_some_and(|result|result.persisted)})
    }).collect();
    json!({"running":job.running,"phase":job.phase,"completed":job.completed,
        "total":job.total,"bytesChecked":job.bytes_checked,"totalBytes":job.total_bytes,
        "archiveNumbering":"run-order","archives":archives,
        "methods":["retained-byte-md5","zimru-structure"],"publisherAuthenticity":false,
        "outcomes":{
            "valid":job.results.iter().filter(|result|result.status=="valid").count(),
            "invalid":job.results.iter().filter(|result|result.status=="invalid").count(),
            "unavailable":job.results.iter().filter(|result|result.status=="unavailable").count(),
            "unknown":job.results.iter().filter(|result|result.status=="unknown").count()
        }})
}

#[cfg(test)]
mod tests {
    #[test]
    fn diagnostic_export_cannot_leak_arbitrary_log_values() {
        let exported = super::export_events(r#"{"time":"2026-10-29T00:00:00Z","level":"/private/path","operation":"/private/path","category":"/private/path","article":"/private/path"}"#);
        assert!(!exported.contains("/private/path"));
        assert!(exported.contains("application_operation"));
        assert!(super::export_events("not json").is_empty());
    }

    #[cfg(unix)]
    #[test]
    fn diagnostics_log_enforces_owner_only_permissions_and_refuses_symlinks() {
        use std::os::unix::fs::PermissionsExt;
        let dir = tempfile::tempdir().unwrap();
        let store = crate::store::Store::new(dir.path().to_path_buf()).unwrap();
        store
            .update(|state| {
                state.settings.diagnostics_enabled = true;
                state.settings.log_level = "info".into();
                Ok(())
            })
            .unwrap();
        super::record(&store, "search", None);
        let log_path = dir.path().join("diagnostics.jsonl");
        let mode = std::fs::metadata(&log_path).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o600);

        std::fs::remove_file(&log_path).unwrap();
        let target = dir.path().join("victim.txt");
        std::fs::write(&target, b"{\"time\":\"2026-10-29T00:00:00Z\",\"level\":\"info\",\"operation\":\"search\",\"category\":\"operation\"}\n").unwrap();
        std::os::unix::fs::symlink(&target, &log_path).unwrap();
        let before = std::fs::read(&target).unwrap();
        super::record(&store, "search", Some("network failure"));
        assert_eq!(std::fs::read(&target).unwrap(), before);
        let rep = super::report(&store).unwrap();
        assert_eq!(rep["localEvents"].as_str(), Some(""));

        // Refuses rotation over a dangling or live symlink at diagnostics.previous.jsonl.
        std::fs::remove_file(&log_path).unwrap();
        std::fs::write(&log_path, vec![b'x'; (super::LIMIT + 64) as usize]).unwrap();
        let prev_path = dir.path().join("diagnostics.previous.jsonl");
        let dangling = dir.path().join("missing-target.txt");
        std::os::unix::fs::symlink(&dangling, &prev_path).unwrap();
        super::record(&store, "search", None);
        assert!(std::fs::symlink_metadata(&prev_path).unwrap().file_type().is_symlink());
        assert!(!dangling.exists());
    }
}
