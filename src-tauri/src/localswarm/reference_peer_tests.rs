//! Loopback-only; neither peer advertises or reads a user library. See docs/LOCALSWARM.md.
use super::*;
use std::{path::Path, process::Stdio};
use tokio::{io::{AsyncBufReadExt, AsyncWriteExt, BufReader}, process::{Child, Command}};

const ARCHIVE: &[u8] = include_bytes!("../../tests/fixtures/small.zim");
const CODE: &str = "03861925";
const WRONG: &str = "03861924";

async fn reference(args: &[&str], code: Option<&str>) -> Child {
    let binary = std::env::var_os("KIWIX_LOCALSWARM_REFERENCE_PEER").expect("build the pinned peer as documented in docs/LOCALSWARM.md");
    let mut child = Command::new(binary).args(args).stdin(Stdio::piped()).stdout(Stdio::piped())
        .kill_on_drop(true).spawn().unwrap();
    let input = child.stdin.as_mut().unwrap();
    input.write_all(code.unwrap_or("").as_bytes()).await.unwrap();
    input.write_all(b"\n").await.unwrap();
    child
}

async fn receive_from_go(source: &Path, code: Option<&str>) -> Arc<Manifest> {
    let mut peer = reference(&["seed", source.to_str().unwrap()], code).await;
    let ready = BufReader::new(peer.stdout.take().unwrap()).lines().next_line().await.unwrap().expect("Go seeder readiness");
    let (port, sid) = ready.split_once(' ').unwrap();
    let port = port.parse().unwrap();
    let dial = |code| connect("127.0.0.1", port, sid, code, "kiwix-interop", CancellationToken::new(), Arc::new(RateBudget::new(0)));
    let mut session = dial(code).await.expect("Kiwix receiving from Go");
    let chunk_size = session.manifest().chunk_size_bytes as usize;
    assert_eq!(session.manifest().total_bytes, ARCHIVE.len() as u64);
    for (index, expected) in ARCHIVE.chunks(chunk_size).enumerate() {
        assert_eq!(session.get_chunk(index as u32).await.unwrap(), expected, "Go → Kiwix chunk {index}");
    }
    let manifest = session.into_manifest().await;
    if code.is_some() {
        let error = dial(Some(WRONG)).await.err().expect("an incorrect code must not yield a manifest");
        assert_eq!(error, "Share code confirmation failed");
    }
    drop(peer.stdin.take());
    assert!(peer.wait().await.unwrap().success());
    manifest
}

async fn send_to_go(manifest: Arc<Manifest>, code: Option<&str>, dest: &Path) {
    let chunk_size = manifest.chunk_size_bytes as usize;
    let frame = Arc::new(Message::ManifestResponse(serde_json::to_vec(manifest.as_ref()).unwrap()).encode().unwrap());
    let stats = Arc::new(SeedStats::default());
    stats.set_accepting(true);
    let publication = SeedPublication {
        manifest, frame, stats, peer_id: "kiwix-interop".into(), protected: code.map(|code| ProtectedShare::new(SeedCode::fixture(code), None)),
        reader: Arc::new(move |index| ARCHIVE.chunks(chunk_size).nth(index as usize).map(<[u8]>::to_vec).ok_or_else(|| "invalid fixture chunk".into())),
        on_source_failure: None, budget: Arc::new(RateBudget::new(0)),
    };
    let endpoint = Endpoint::server(server_config().unwrap(), "127.0.0.1:0".parse().unwrap()).unwrap();
    let port = endpoint.local_addr().unwrap().port().to_string();
    for (attempt, expected_status) in [(code, 0), (Some(WRONG), 3)] {
        if code.is_none() && expected_status != 0 { break; }
        let output = dest.join(expected_status.to_string());
        std::fs::create_dir(&output).unwrap();
        let mut peer = reference(&["fetch", &port, &publication.manifest.swarm_id, output.to_str().unwrap()], attempt).await;
        let incoming = tokio::select! {
            incoming = endpoint.accept() => incoming.expect("Kiwix listener closed"),
            status = peer.wait() => panic!("Go fetch exited before connecting: {}", status.unwrap()),
        };
        let serve = async {
            let connection = incoming.await.expect("Go fetch QUIC handshake");
            let _ = serve_connection(&connection, &publication, &CancellationToken::new()).await;
            connection.close(0u32.into(), b"session ended");
        };
        let (_, status) = tokio::join!(serve, peer.wait());
        assert_eq!(status.unwrap().code(), Some(expected_status), "Go receiving from Kiwix");
        if expected_status == 0 {
            assert_eq!(std::fs::read(output.join("small.zim")).unwrap(), ARCHIVE);
        } else {
            assert!(std::fs::read_dir(output).unwrap().next().is_none(), "wrong code created output");
        }
    }
    endpoint.close(0u32.into(), b"done");
    endpoint.wait_idle().await;
}

#[tokio::test]
#[ignore = "requires the pinned Go reference adapter; see docs/LOCALSWARM.md"]
async fn current_go_peer_open_and_protected_both_directions() {
    let source = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/small.zim");
    for code in [None, Some(CODE)] {
        let output = tempfile::tempdir().unwrap();
        tokio::time::timeout(Duration::from_secs(20), async {
            let manifest = receive_from_go(&source, code).await;
            send_to_go(manifest, code, output.path()).await;
        }).await.expect("real-peer exchange deadline");
    }
}
