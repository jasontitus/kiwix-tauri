//! LocalSwarm PROTOCOL.md §4.1 (6963ddf): CPace255 with mutual key
//! confirmation, bound to the swarm and this connection's TLS exporter.
#![forbid(unsafe_code)]

use crypto_bigint::{const_monty_params, ctutils::CtSelect, modular::ConstMontyForm, U256};
use curve25519_dalek::montgomery::MontgomeryPoint;
use hmac::{Hmac, KeyInit, Mac};
use sha2::{Digest, Sha256, Sha512};
use subtle::ConstantTimeEq;
use zeroize::{Zeroize, Zeroizing};

pub const EXPORTER_LABEL: &[u8] = b"EXPORTER-LocalSwarm-share-code";
const SERVER_TAG: &[u8] = b"localswarm-share-code-v1:server";
const CLIENT_TAG: &[u8] = b"localswarm-share-code-v1:client";
const MAX_CODE_LEN: usize = 256;
const CODE_TOO_LONG: &str = "A share code can have at most 256 letters or digits";

pub fn normalize_code(input: &str) -> Result<String, String> {
    let mut out = String::with_capacity(input.len().min(MAX_CODE_LEN));
    for byte in input.bytes() {
        match byte {
            b' ' | b'-' => (),
            b'0'..=b'9' | b'a'..=b'z' | b'A'..=b'Z' => {
                if out.len() == MAX_CODE_LEN {
                    out.zeroize();
                    return Err(CODE_TOO_LONG.into());
                }
                out.push(char::from(byte.to_ascii_lowercase()));
            }
            _ => {
                out.zeroize();
                return Err("Share codes accept only ASCII letters, digits, spaces and hyphens".into());
            }
        }
    }
    Ok(out)
}

pub fn normalize_seed_code(input: &str) -> Result<String, String> {
    let mut code = normalize_code(input)?;
    if !input.is_empty() && code.len() < 6 {
        code.zeroize();
        return Err("A protected share code needs at least six letters or digits".into());
    }
    Ok(code)
}

/// RFC 9380 §6.7.1 with Z=2; decodeUCoordinate is RFC 7748 §5. No field
/// implementation here: inversion, residue testing and conditional selection
/// all use the fixed-width constant-time RustCrypto operations (not *_vartime).
fn elligator2(mut input: [u8; 32]) -> [u8; 32] {
    const_monty_params!(P, U256, "7fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffed");
    type F = ConstMontyForm<P, { U256::LIMBS }>;
    const A: F = F::new(&U256::from_u32(486662));
    input[31] &= 0x7f;
    let u = F::new(&U256::from_le_slice(&input));
    let u2 = u.square();
    // An exceptional 1 + Z*u² = 0 maps to x1 = -A, not zero.
    let x1 = -A * (F::ONE + u2 + u2).invert().unwrap_or(F::ONE);
    let gx1 = ((x1 + A) * x1 + F::ONE) * x1;
    let x2 = -x1 - A;
    let x = x1.ct_select(&x2, gx1.jacobi_symbol().is_minus_one());
    input.copy_from_slice(x.retrieve().to_le_bytes().as_ref());
    input
}

/// Hash an unsigned LEB128 length and return the number of prefix bytes.
fn hash_len(hash: &mut Sha512, mut len: usize) -> usize {
    let mut bytes = [0; usize::BITS.div_ceil(7) as usize];
    let mut n = 0;
    loop {
        let low = (len & 0x7f) as u8;
        len >>= 7;
        bytes[n] = if len == 0 { low } else { low | 0x80 };
        n += 1;
        if len == 0 { break; }
    }
    hash.update(&bytes[..n]);
    n
}

fn hash_field(hash: &mut Sha512, field: &[u8]) -> usize {
    let prefix = hash_len(hash, field.len());
    hash.update(field);
    prefix + field.len()
}

// `ci` is the encoded channel identifier, in slices to avoid allocating or
// copying it just to feed the hash. It is ONE outer length-prefixed field.
fn generator(code: &[u8], ci: &[&[u8]], sid: &[u8; 16]) -> [u8; 32] {
    let mut hash = Sha512::new();
    let domain_len = hash_field(&mut hash, b"CPace255");
    let password_len = hash_field(&mut hash, code);
    let zpad = (127 - domain_len).saturating_sub(password_len);
    hash_field(&mut hash, &[0; 128][..zpad]);
    hash_len(&mut hash, ci.iter().map(|s| s.len()).sum());
    for part in ci { hash.update(part); }
    hash_field(&mut hash, sid);
    let mut digest: [u8; 64] = hash.finalize().into();
    let input = digest[..32].try_into().expect("SHA-512 prefix is 32 bytes");
    digest.zeroize();
    elligator2(input)
}

fn channel<'a>(swarm: &'a str, exporter: &'a [u8; 32]) -> [&'a [u8]; 4] {
    // lv_cat("localswarm-v1", 64 bytes of swarm id, 32 bytes of exporter).
    [b"\x0dlocalswarm-v1\x40", swarm.as_bytes(), b"\x20", exporter]
}

fn exchange_generator(code: &str, swarm: &str, exporter: &[u8; 32], sid: &[u8; 16]) -> Result<[u8; 32], String> {
    if code.len() > MAX_CODE_LEN { return Err(CODE_TOO_LONG.into()); }
    if code.is_empty() || !code.bytes().all(|b| b.is_ascii_digit() || b.is_ascii_lowercase()) {
        return Err("A normalized share code is required".into());
    }
    if !super::valid_hash(swarm) { return Err("Invalid share-code swarm id".into()); }
    Ok(generator(code.as_bytes(), &channel(swarm, exporter), sid))
}

fn fill_random(bytes: &mut [u8]) -> Result<(), String> {
    getrandom::fill(bytes).map_err(|_| "Cannot generate a secure LocalSwarm exchange secret".into())
}

fn x25519(scalar: &[u8; 32], point: &[u8; 32]) -> Result<Zeroizing<[u8; 32]>, String> {
    let shared = Zeroizing::new(MontgomeryPoint(*point).mul_clamped(*scalar).to_bytes());
    if bool::from(shared.ct_eq(&[0; 32])) { return Err("Invalid share-code exchange point".into()); }
    Ok(shared)
}

fn session_key(sid: &[u8; 16], k: &[u8; 32], ya: &[u8; 32], ada: &[u8], yb: &[u8; 32], adb: &[u8]) -> Zeroizing<[u8; 64]> {
    let mut hash = Sha512::new();
    for field in [&b"CPace255_ISK"[..], sid, k, ya, ada, yb, adb] { hash_field(&mut hash, field); }
    Zeroizing::new(hash.finalize().into())
}

fn tag(isk: &[u8; 64], label: &[u8]) -> [u8; 32] {
    let mut mac = Hmac::<Sha256>::new(isk.into());
    mac.update(label);
    mac.finalize().into_bytes().into()
}

struct Ephemeral {
    scalar: Zeroizing<[u8; 32]>,
    share: [u8; 32],
}

impl Ephemeral {
    fn new(code: &str, swarm: &str, exporter: &[u8; 32], sid: &[u8; 16]) -> Result<Self, String> {
        let g = Zeroizing::new(exchange_generator(code, swarm, exporter, sid)?);
        let mut scalar = Zeroizing::new([0; 32]);
        fill_random(scalar.as_mut())?;
        let share = *x25519(&scalar, &g)?;
        Ok(Self { scalar, share })
    }
}

pub struct ClientExchange {
    secret: Ephemeral,
    sid: [u8; 16],
}

impl ClientExchange {
    pub fn start(code: &str, swarm: &str, exporter: &[u8; 32]) -> Result<(Self, [u8; 16], [u8; 32]), String> {
        let mut sid = [0; 16];
        fill_random(&mut sid)?;
        let secret = Ephemeral::new(code, swarm, exporter, &sid)?;
        let share = secret.share;
        Ok((Self { secret, sid }, sid, share))
    }

    /// Consumes the exchange. Never release a client tag until Tb verifies.
    pub fn finish(self, share: &[u8; 32], server_tag: &[u8; 32]) -> Result<[u8; 32], String> {
        let k = x25519(&self.secret.scalar, share)?;
        let isk = session_key(&self.sid, &k, &self.secret.share, b"client", share, b"server");
        let expected = Zeroizing::new(tag(&isk, SERVER_TAG));
        if !bool::from(expected.ct_eq(server_tag)) { return Err("Share code confirmation failed".into()); }
        Ok(tag(&isk, CLIENT_TAG))
    }
}

/// After replying, retain only the expected confirmation, not the scalar/ISK.
/// The pending confirmation is consumed regardless of whether it matches.
pub struct ServerExchange(Zeroizing<[u8; 32]>);

impl ServerExchange {
    pub fn reply(code: &str, swarm: &str, exporter: &[u8; 32], sid: &[u8; 16], client_share: &[u8; 32]) -> Result<(Self, [u8; 32], [u8; 32]), String> {
        let secret = Ephemeral::new(code, swarm, exporter, sid)?;
        let k = x25519(&secret.scalar, client_share)?;
        let isk = session_key(sid, &k, client_share, b"client", &secret.share, b"server");
        Ok((Self(Zeroizing::new(tag(&isk, CLIENT_TAG))), secret.share, tag(&isk, SERVER_TAG)))
    }

    pub fn confirm(self, client_tag: &[u8; 32]) -> bool {
        self.0.ct_eq(client_tag).into()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn bytes<const N: usize>(hex: &str) -> [u8; N] {
        let mut out = [0; N];
        hex::decode_to_slice(hex, &mut out).unwrap();
        out
    }

    #[test]
    fn reference_vectors() {
        // Verbatim peer-go/testdata/share_code_vectors.json, LocalSwarm
        // 6963ddf (Apache-2.0, Copyright 2026 Jason Titus; see NOTICE and
        // LICENSE-APACHE). Passwords here test raw CPace, before UI policy.
        let vectors: serde_json::Value = serde_json::from_str(include_str!("testdata/share_code_vectors.json")).unwrap();
        let maps = vectors["elligator2"].as_array().unwrap();
        assert_eq!(maps.len(), 26);
        for v in maps {
            let input = bytes(v["in"].as_str().unwrap());
            assert_eq!(elligator2(input), bytes(v["out"].as_str().unwrap()));
        }
        let exchanges = vectors["exchanges"].as_array().unwrap();
        assert_eq!(exchanges.len(), 4);
        for v in exchanges {
            let text = |key: &str| v[key].as_str().unwrap();
            let sid = bytes(text("session_id"));
            let exporter = bytes(text("tls_exporter"));
            let g = generator(text("code").as_bytes(), &channel(text("swarm_id"), &exporter), &sid);
            assert_eq!(g, bytes(text("generator")));
            let a = bytes(text("client_scalar"));
            let b = bytes(text("server_scalar"));
            let ya = x25519(&a, &g).unwrap();
            let yb = x25519(&b, &g).unwrap();
            assert_eq!(*ya, bytes(text("client_share")));
            assert_eq!(*yb, bytes(text("server_share")));
            let k = x25519(&a, &yb).unwrap();
            assert_eq!(*k, *x25519(&b, &ya).unwrap());
            let isk = session_key(&sid, &k, &ya, b"client", &yb, b"server");
            assert_eq!(*isk, bytes(text("isk")));
            assert_eq!(tag(&isk, CLIENT_TAG), bytes(text("client_tag")));
            assert_eq!(tag(&isk, SERVER_TAG), bytes(text("server_tag")));
        }
    }

    #[test]
    fn draft_14_appendix_b1() {
        // https://datatracker.ietf.org/doc/html/draft-irtf-cfrg-cpace-14#appendix-B.1
        let ci = bytes::<26>("6f630b425f726573706f6e6465720b415f696e69746961746f72");
        let sid = bytes("7e4b4791d6a8ef019b936c79fb7f2c57");
        let g = generator(b"Password", &[&ci], &sid);
        assert_eq!(g, bytes("64e8099e3ea682cfdc5cb665c057ebb514d06bf23ebc9f743b51b82242327074"));
        let a = bytes("21b4f4bd9e64ed355c3eb676a28ebedaf6d8f17bdc365995b319097153044080");
        let b = bytes("848b0779ff415f0af4ea14df9dd1d3c29ac41d836c7808896c4eba19c51ac40a");
        let ya = x25519(&a, &g).unwrap();
        let yb = x25519(&b, &g).unwrap();
        assert_eq!(*ya, bytes("1b02dad6dbd29a07b6d28c9e04cb2f184f0734350e32bb7e62ff9dbcfdb63d15"));
        assert_eq!(*yb, bytes("20cda5955f82c4931545bcbf40758ce1010d7db4db2a907013d79c7a8fcf957f"));
        let k = x25519(&a, &yb).unwrap();
        let expected_k = bytes("f97fdfcfff1c983ed6283856a401de3191ca919902b323c5f950c9703df7297a");
        assert_eq!(*k, expected_k);
        assert_eq!(*x25519(&b, &ya).unwrap(), expected_k);
        assert_eq!(*session_key(&sid, &k, &ya, b"ADa", &yb, b"ADb"),
            bytes("a051ee5ee2499d16da3f69f430218b8ea94a18a45b67f9e86495b382c33d14a5c38cecc0cc834f960e39e0d1bf7d76b9ef5d54eecc5e0f386c97ad12da8c3d5f"));
    }

    #[test]
    fn normalization_and_open_share_policy() {
        assert_eq!(normalize_code(" A-z - 09").unwrap(), "az09");
        assert_eq!(normalize_seed_code("").unwrap(), "");
        assert_eq!(normalize_seed_code("12-AB cd").unwrap(), "12abcd");
        let max = "a".repeat(256);
        assert_eq!(normalize_code(&" A- ".repeat(256)).unwrap(), max);
        assert_eq!(normalize_code(&"A-".repeat(257)).unwrap_err(), CODE_TOO_LONG);
        assert_eq!(exchange_generator(&"a".repeat(257), &"0".repeat(64), &[0;32], &[0;16]).unwrap_err(), CODE_TOO_LONG);
        for bad in ["---  ", "12345", " ---a-- "] { assert!(normalize_seed_code(bad).is_err()); }
        for bad in ["12345\t6", "İ234567", "６234567", "12_3456", "12\u{a0}3456", "12345\n6", "1\x0023456"] {
            assert!(normalize_code(bad).is_err());
        }
    }

    #[test]
    fn both_roles_refuse_low_order_inputs() {
        let swarm = "b".repeat(64);
        let exporter = [7; 32];
        let mut one = [0; 32]; one[0] = 1;
        let mut p = [0xff; 32]; p[0] = 0xed; p[31] = 0x7f;
        let mut p_plus_one = p; p_plus_one[0] += 1;
        for bad in [[0; 32], one, p, p_plus_one] {
            let (client, sid, _) = ClientExchange::start("123456", &swarm, &exporter).unwrap();
            assert!(ServerExchange::reply("123456", &swarm, &exporter, &sid, &bad).is_err());
            assert!(client.finish(&bad, &[0;32]).is_err());
        }
    }

    #[test]
    fn confirmation_is_mutual_and_context_bound() {
        let swarm = "b".repeat(64);
        let other_swarm = "a".repeat(64);
        let exporter = [7; 32];
        for (code, channel_swarm, channel_exporter) in [
            ("123456", &swarm, exporter), ("123457", &swarm, exporter),
            ("123456", &other_swarm, exporter), ("123456", &swarm, [8; 32]),
        ] {
            let (client, sid, ya) = ClientExchange::start("123456", &swarm, &exporter).unwrap();
            let (server, yb, tb) = ServerExchange::reply(code, channel_swarm, &channel_exporter, &sid, &ya).unwrap();
            let ta = client.finish(&yb, &tb);
            if code == "123456" && channel_swarm == &swarm && channel_exporter == exporter {
                assert!(server.confirm(&ta.unwrap()));
            } else {
                assert!(ta.is_err());
                assert!(!server.confirm(&tb)); // server tag cannot be reflected as client confirmation
            }
        }
        for bad in ["", "123-456", " A12345"] { assert!(ClientExchange::start(bad, &swarm, &exporter).is_err()); }
        assert!(ClientExchange::start("123456", "not-a-swarm-id", &exporter).is_err());
    }
}
