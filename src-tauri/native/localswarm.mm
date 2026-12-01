// SPDX-License-Identifier: GPL-3.0-or-later
// Network.framework transport only. Framing, authentication and archive consent stay in Rust.
// includePeerToPeer / QUIC configuration follows LocalSwarm (Apache-2.0; see localswarm/NOTICE).
#import <Foundation/Foundation.h>
#import <Network/Network.h>
#import <Security/Security.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <dns_sd.h>
#include <string>
#include <array>
#include <variant>
#include <algorithm>
#include <atomic>
#include <memory>
#include <mutex>
#include <unordered_map>
#include <limits>
#include <condition_variable>
#include <cerrno>
#include <cstddef>
#include <cstdint>

using Completion = void (^)(int, size_t);
using Accepted = void (^)(uint64_t);

// Match the Rust value records in apple_transport.rs. The ABI carries
// initialized bytes and lengths, independent of the caller's stack storage.
struct BonjourInstance { uint8_t length; uint8_t bytes[63]; };
struct AddressValue { uint8_t length; uint8_t bytes[16]; };
struct RouteValue { uint8_t length; uint8_t bytes[255]; };
static_assert(sizeof(BonjourInstance) == 64 && offsetof(BonjourInstance, bytes) == 1);
static_assert(sizeof(AddressValue) == 17 && offsetof(AddressValue, bytes) == 1);
static_assert(sizeof(RouteValue) == 256 && offsetof(RouteValue, bytes) == 1);
// Only process-local IDs cross the Rust boundary. Odd/even domains distinguish
// connections and listeners. Retired and exhausted IDs are never recycled.
template<class T>
class HandleTable {
    std::mutex mutex;
    uint64_t next;
    std::unordered_map<uint64_t, std::shared_ptr<T>> entries;
public:
    explicit HandleTable(uint64_t first): next(first) {}

    uint64_t insert(const std::shared_ptr<T>& value) {
        std::lock_guard<std::mutex> lock(mutex);
        if (!next) return 0;
        const auto id = next;
        entries.emplace(id, value);
        next = id > std::numeric_limits<uint64_t>::max() - 2 ? 0 : id + 2;
        return id;
    }
    std::shared_ptr<T> get(uint64_t id) {
        std::lock_guard<std::mutex> lock(mutex);
        auto it = entries.find(id);
        return it == entries.end() ? nullptr : it->second;
    }
    std::shared_ptr<T> take(uint64_t id) {
        std::lock_guard<std::mutex> lock(mutex);
        auto entry = entries.extract(id);
        return entry.empty() ? nullptr : std::move(entry.mapped());
    }
};

static dispatch_queue_t queue() {
    static dispatch_queue_t value = dispatch_queue_create("org.kiwix.localswarm.quic", DISPATCH_QUEUE_SERIAL);
    return value;
}
static sec_identity_t identity;
static NSData *certificate;
static std::once_flag identityOnce;
static std::atomic<bool> identityReady{false};

#if TARGET_OS_OSX
// Apple documents SecIdentityCreate as public Security API available since
// macOS 10.12 (developer.apple.com/documentation/security/secidentitycreate(_:_:_:)),
// but SDKs up to at least macOS 15.5 (Xcode 16.4) do not declare it. This
// matches the documented signature (nullable allocator and result, Create
// rule) and is a compatible redeclaration where a newer SDK declares it.
CF_ASSUME_NONNULL_BEGIN
extern "C" SecIdentityRef _Nullable SecIdentityCreate(CFAllocatorRef _Nullable allocator,
                                                      SecCertificateRef certificate,
                                                      SecKeyRef privateKey);
CF_ASSUME_NONNULL_END

// The identity is only usable for TLS if its own private key signs data that
// the pinned certificate's public key verifies. Checked once before use, so a
// mismatched or unusable key fails closed instead of at every handshake.
static bool identity_signs(SecIdentityRef candidate, SecCertificateRef leaf) {
    SecKeyRef privateKey = nullptr;
    if (SecIdentityCopyPrivateKey(candidate, &privateKey) != errSecSuccess || !privateKey) return false;
    SecKeyRef publicKey = SecCertificateCopyKey(leaf);
    const SecKeyAlgorithm algorithm = kSecKeyAlgorithmECDSASignatureMessageX962SHA256;
    NSData *message = [@"org.kiwix.localswarm identity self-check" dataUsingEncoding:NSUTF8StringEncoding];
    NSData *signature = publicKey && SecKeyIsAlgorithmSupported(privateKey, kSecKeyOperationTypeSign, algorithm)
        ? CFBridgingRelease(SecKeyCreateSignature(privateKey, algorithm, (__bridge CFDataRef)message, nullptr))
        : nil;
    bool valid = signature && SecKeyVerifySignature(publicKey, algorithm, (__bridge CFDataRef)message,
                                                     (__bridge CFDataRef)signature, nullptr);
    if (publicKey) CFRelease(publicKey);
    CFRelease(privateKey);
    return valid;
}
#endif

static bool import_identity(NSData *p12, NSData *expected) {
    @autoreleasepool {
#if TARGET_OS_OSX
        // SecIdentityCreate pairs the pinned certificate with a non-permanent
        // in-memory EC key. No keychain item, ACL or temporary file is created,
        // so nothing persists or needs cleanup (no keychain access intended).
        // SecPKCS12Import imports into the default keychain on macOS unless
        // kSecImportToMemoryOnly is set, which needs macOS 15 (minimum: 13.3).
        (void)p12;
        NSData *keyData = [[NSData alloc] initWithBase64EncodedString:
            @"BMmKB08ZHj337ZVv1rqu+liHOmXlxj3MTDR5ozCmPE0R1xaZNjXbfO2Rw/fbN7W0SrKOFDoUVIiWvf5g0E4ALKDz/tTOlQpFA+XiilAsaH8isuY+k95px2uGaP/1PRGTCw=="
            options:0];
        SecCertificateRef leaf = SecCertificateCreateWithData(nullptr, (__bridge CFDataRef)expected);
        NSDictionary *attributes = @{
            (__bridge id)kSecAttrKeyType: (__bridge id)kSecAttrKeyTypeECSECPrimeRandom,
            (__bridge id)kSecAttrKeyClass: (__bridge id)kSecAttrKeyClassPrivate,
            (__bridge id)kSecAttrIsPermanent: @NO,
        };
        SecKeyRef key = SecKeyCreateWithData((__bridge CFDataRef)keyData, (__bridge CFDictionaryRef)attributes, nullptr);
        SecIdentityRef imported = leaf && key ? SecIdentityCreate(nullptr, leaf, key) : nullptr;
        if (imported && identity_signs(imported, leaf)) {
            identity = sec_identity_create(imported);
            certificate = expected;
        }
        if (imported) CFRelease(imported);
        if (key) CFRelease(key);
        if (leaf) CFRelease(leaf);
        return identity != nil;
#else
        CFArrayRef items = nullptr;
        NSMutableDictionary *options = [@{(__bridge id)kSecImportExportPassphrase: @"localswarm"} mutableCopy];
        OSStatus result = SecPKCS12Import((__bridge CFDataRef)p12, (__bridge CFDictionaryRef)options, &items);
        if (result != errSecSuccess || !items || CFArrayGetCount(items) != 1) { if (items) CFRelease(items); return false; }
        CFDictionaryRef item = (CFDictionaryRef)CFArrayGetValueAtIndex(items, 0);
        SecIdentityRef imported = (SecIdentityRef)CFDictionaryGetValue(item, kSecImportItemIdentity);
        SecCertificateRef leaf = nullptr;
        bool valid = imported && SecIdentityCopyCertificate(imported, &leaf) == errSecSuccess;
        if (valid) {
            NSData *actual = CFBridgingRelease(SecCertificateCopyData(leaf));
            valid = [actual isEqualToData:expected];
            CFRelease(leaf);
        }
        if (valid) { identity = sec_identity_create(imported); certificate = expected; }
        CFRelease(items);
        return valid && identity != nil;
#endif
    }
}

extern "C" bool kiwix_swarm_identity(NSData *p12, NSData *expected) {
    if (!p12 || !expected) return false;
    // Connect and listen may run on other threads. Publish the pair once,
    // after both the Security identity and immutable certificate are stored.
    std::call_once(identityOnce, [&] {
        identityReady.store(import_identity([p12 copy], [expected copy]), std::memory_order_release);
    });
    return identityReady.load(std::memory_order_acquire);
}

static nw_parameters_t parameters(bool peerToPeer = true) {
    if (!identityReady.load(std::memory_order_acquire)) return nil;
    nw_parameters_t params = nw_parameters_create_quic(^(nw_protocol_options_t quic) {
        sec_protocol_options_t tls = nw_quic_copy_sec_protocol_options(quic);
        sec_protocol_options_add_tls_application_protocol(tls, "localswarm-v1");
        sec_protocol_options_set_local_identity(tls, identity);
        sec_protocol_options_set_verify_block(tls, ^(sec_protocol_metadata_t, sec_trust_t trust, sec_protocol_verify_complete_t complete) {
            SecTrustRef value = sec_trust_copy_ref(trust);
            CFArrayRef chain = SecTrustCopyCertificateChain(value);
            bool valid = chain && CFArrayGetCount(chain) == 1;
            if (valid) {
                SecCertificateRef leaf = (SecCertificateRef)CFArrayGetValueAtIndex(chain, 0);
                NSData *actual = CFBridgingRelease(SecCertificateCopyData(leaf));
                valid = [actual isEqualToData:certificate];
            }
            if (chain) CFRelease(chain);
            CFRelease(value);
            complete(valid);
        }, queue());
        nw_quic_set_initial_max_streams_bidirectional(quic, 1);
        nw_quic_set_initial_max_streams_unidirectional(quic, 0);
        nw_quic_set_initial_max_data(quic, 64 * 1024 * 1024);
        nw_quic_set_initial_max_stream_data_bidirectional_local(quic, 32 * 1024 * 1024);
        nw_quic_set_initial_max_stream_data_bidirectional_remote(quic, 32 * 1024 * 1024);
        nw_quic_set_initial_max_stream_data_unidirectional(quic, 0);
        nw_quic_set_idle_timeout(quic, 120000);
    });
    nw_parameters_set_include_peer_to_peer(params, peerToPeer);
    nw_parameters_prohibit_interface_type(params, nw_interface_type_cellular);
    nw_parameters_set_local_only(params, true);
    return params;
}

static bool direct_name(const char *name) {
    return name && (!strncmp(name, "awdl", 4) || !strncmp(name, "llw", 3));
}
static bool direct_interface(nw_interface_t interface) {
    return direct_name(nw_interface_get_name(interface));
}
static bool sharing_interface(nw_interface_t interface) {
    auto type = nw_interface_get_type(interface);
    return direct_interface(interface) || type == nw_interface_type_wifi || type == nw_interface_type_wired;
}
// Network endpoints, DNS-SD callbacks and getifaddrs entries lend their socket
// addresses. Keep only a complete, aligned copy of a supported IP family.
struct SocketAddress {
    std::variant<std::monostate, sockaddr_in, sockaddr_in6> value;
    const sockaddr_in *v4() const { return std::get_if<sockaddr_in>(&value); }
    const sockaddr_in6 *v6() const { return std::get_if<sockaddr_in6>(&value); }
    int family() const { return v4() ? AF_INET : v6() ? AF_INET6 : AF_UNSPEC; }
};

static SocketAddress copy_socket_address(const sockaddr *address) {
    if (!address) return {};
    const auto *bytes = reinterpret_cast<const uint8_t *>(address);
    const auto length = bytes[offsetof(sockaddr, sa_len)];
    if (length < offsetof(sockaddr, sa_data)) return {};
    const auto family = bytes[offsetof(sockaddr, sa_family)];
    if (family == AF_INET && length >= sizeof(sockaddr_in)) {
        sockaddr_in value;
        memcpy(&value, address, sizeof(value));
        value.sin_len = sizeof(value);
        return {value};
    }
    if (family == AF_INET6 && length >= sizeof(sockaddr_in6)) {
        sockaddr_in6 value;
        memcpy(&value, address, sizeof(value));
        value.sin6_len = sizeof(value);
        return {value};
    }
    return {};
}

static SocketAddress copy_endpoint_address(nw_endpoint_t endpoint) {
    // get_address returns storage owned by this Network.framework object.
    // ARC must retain it through memcpy, including in optimized builds.
    __attribute__((objc_precise_lifetime)) nw_endpoint_t owner = endpoint;
    if (!owner || nw_endpoint_get_type(owner) != nw_endpoint_type_address) return {};
    return copy_socket_address(nw_endpoint_get_address(owner));
}

// Darwin can embed the link-local scope in IP bytes 2–3. For the Rust IP
// identity, the separately checked interface index already supplies that scope.
static in6_addr address_without_scope(in6_addr address) {
    if (IN6_IS_ADDR_LINKLOCAL(&address)) {
        address.s6_addr[2] = 0;
        address.s6_addr[3] = 0;
    }
    return address;
}
static size_t copy_ip_identity(const SocketAddress &source, uint8_t *buffer) {
    if (const auto *ip = source.v4()) {
        memcpy(buffer, &ip->sin_addr, sizeof(in_addr));
        return sizeof(in_addr);
    }
    if (const auto *ip = source.v6()) {
        const auto value = address_without_scope(ip->sin6_addr);
        memcpy(buffer, &value, sizeof(value));
        return sizeof(value);
    }
    return 0;
}
static bool ip_identity_matches(const SocketAddress &address, const uint8_t *bytes, size_t length) {
    std::array<uint8_t, sizeof(in6_addr)> actual;
    return copy_ip_identity(address, actual.data()) == length &&
        memcmp(actual.data(), bytes, length) == 0;
}
static bool scope_matches_interface(const SocketAddress &address, uint32_t index) {
    const auto *ip = address.v6();
    if (!ip || !IN6_IS_ADDR_LINKLOCAL(&ip->sin6_addr)) return true;
    const auto embedded = (uint32_t(ip->sin6_addr.s6_addr[2]) << 8) | ip->sin6_addr.s6_addr[3];
    return (!ip->sin6_scope_id || ip->sin6_scope_id == index) && (!embedded || embedded == index);
}
// Routing netmasks are allowed to omit trailing zero bytes. The peer and
// local socket records must carry complete IP addresses. Check scope before
// treating Darwin's embedded and explicit link-local representations as equal.
static bool on_link_address(const SocketAddress &peer, const SocketAddress &own,
                            const sockaddr *mask, uint32_t index) {
    const auto family = peer.family();
    if (!mask || mask->sa_len < offsetof(sockaddr, sa_data) ||
        family == AF_UNSPEC || family != own.family()) return false;
    if (mask->sa_family != family && mask->sa_family != AF_UNSPEC) return false;
    size_t offset;
    if (const auto *ip4 = peer.v4()) {
        const auto host = ntohl(ip4->sin_addr.s_addr);
        if (!host || (host >> 24) == 127 || (host >> 28) == 14 || host == 0xffffffff) return false;
        offset = offsetof(sockaddr_in, sin_addr);
    } else {
        const auto &ip = peer.v6()->sin6_addr;
        if (IN6_IS_ADDR_UNSPECIFIED(&ip) || IN6_IS_ADDR_LOOPBACK(&ip) ||
            IN6_IS_ADDR_MULTICAST(&ip) || IN6_IS_ADDR_V4MAPPED(&ip)) return false;
        if (IN6_IS_ADDR_LINKLOCAL(&ip) != IN6_IS_ADDR_LINKLOCAL(&own.v6()->sin6_addr) ||
            !scope_matches_interface(peer, index) || !scope_matches_interface(own, index)) return false;
        offset = offsetof(sockaddr_in6, sin6_addr);
    }
    if (mask->sa_len <= offset) return false;
    std::array<uint8_t, sizeof(in6_addr)> peerBytes, ownBytes;
    const auto width = copy_ip_identity(peer, peerBytes.data());
    copy_ip_identity(own, ownBytes.data());
    const auto bits = reinterpret_cast<const uint8_t *>(mask) + offset;
    const auto count = std::min(width, size_t(mask->sa_len) - offset);
    bool nonzero = false;
    for (size_t i = 0; i < count; ++i) {
        if ((peerBytes[i] & bits[i]) != (ownBytes[i] & bits[i])) return false;
        nonzero |= bits[i] != 0;
    }
    return nonzero;
}
static bool local_address(const SocketAddress &remote, __attribute__((objc_precise_lifetime)) nw_interface_t interface,
                          const SocketAddress *local = nullptr) {
    if (remote.family() == AF_UNSPEC || !interface || !sharing_interface(interface)) return false;
    const char *name = nw_interface_get_name(interface);
    if (!name) return false;
    const auto index = nw_interface_get_index(interface);
    if (!index || (local && !scope_matches_interface(*local, index))) return false;
    std::array<uint8_t, sizeof(in6_addr)> localBytes;
    const auto localSize = local ? copy_ip_identity(*local, localBytes.data()) : 0;
    if (local && !localSize) return false;
    ifaddrs *addresses = nullptr;
    if (getifaddrs(&addresses) != 0) return false;
    bool onLink = false, assigned = !local;
    for (auto entry = addresses; entry; entry = entry->ifa_next) {
        if (!entry->ifa_name || strcmp(entry->ifa_name, name) || !(entry->ifa_flags & IFF_UP)) continue;
        const auto own = copy_socket_address(entry->ifa_addr);
        if (!onLink) onLink = on_link_address(remote, own, entry->ifa_netmask, index);
        if (!assigned) assigned = scope_matches_interface(own, index) && ip_identity_matches(own, localBytes.data(), localSize);
        if (onLink && assigned) break;
    }
    freeifaddrs(addresses);
    return onLink && assigned;
}
static nw_interface_t on_link_interface(nw_path_t path, const SocketAddress &remote, __attribute__((objc_precise_lifetime)) nw_interface_t bound, uint32_t requiredIndex, const SocketAddress *local = nullptr) {
    if (!path || nw_path_get_status(path) != nw_path_status_satisfied ||
        nw_path_uses_interface_type(path, nw_interface_type_cellular)) return nil;
    const auto boundIndex = bound ? nw_interface_get_index(bound) : 0;
    const char *boundName = bound ? nw_interface_get_name(bound) : nullptr;
    if ((requiredIndex && requiredIndex != boundIndex) ||
        (bound && (!boundIndex || !boundName))) return nil;
    __block nw_interface_t selected = nil;
    nw_path_enumerate_interfaces(path, ^bool(nw_interface_t interface) {
        const auto index = nw_interface_get_index(interface);
        if (bound || local) {
            const char *name = nw_interface_get_name(interface);
            if (!index || !name || if_nametoindex(name) != index) return true;
            if (bound && (index != boundIndex || strcmp(name, boundName))) return true;
        }
        if (local_address(remote, interface, local)) {
            // An unbound inbound receipt needs a unique interface for both
            // effective IPs. Enumeration order cannot identify the chosen link.
            if (selected && nw_interface_get_index(selected) != index) {
                selected = nil;
                return false;
            }
            selected = interface;
            return !bound && local != nullptr;
        }
        return true;
    });
    return selected;
}
static std::string numeric_address(const SocketAddress &address) {
    char text[INET6_ADDRSTRLEN] = {};
    if (const auto *ip = address.v4()) {
        if (inet_ntop(AF_INET, &ip->sin_addr, text, sizeof(text))) return text;
    } else if (const auto *ip = address.v6()) {
        const auto value = address_without_scope(ip->sin6_addr);
        if (inet_ntop(AF_INET6, &value, text, sizeof(text))) return text;
    }
    return "";
}
/// Bounded evidence of the live path: selected interface and both effective endpoints.
static std::string route_text(nw_path_t path, nw_interface_t bound, uint32_t requiredIndex) {
    if (!path) return "";
    const auto local = copy_endpoint_address(nw_path_copy_effective_local_endpoint(path));
    const auto remote = copy_endpoint_address(nw_path_copy_effective_remote_endpoint(path));
    if (local.family() == AF_UNSPEC || local.family() != remote.family()) return "";
    __attribute__((objc_precise_lifetime)) nw_interface_t interface = on_link_interface(path, remote, bound, requiredIndex, &local);
    const char *name = interface ? nw_interface_get_name(interface) : nullptr;
    if (!name) return "";
    const auto own = numeric_address(local);
    const auto peer = numeric_address(remote);
    if (own.empty() || peer.empty()) return "";
    return std::string(name) + (direct_name(name) ? " (peer-to-peer) " : " (infrastructure) ") +
        own + " -> " + peer;
}

struct RouteQuery {
    uintptr_t id = 0;
    DNSServiceRef ref = nullptr;
};

struct Connection {
    nw_connection_t value;
    nw_connection_group_t transportGroup = nil; // Accepted streams borrow TLS from this exact transport.
    nw_protocol_metadata_t outgoingQUIC = nil; // Retain through failure: metadata cannot be copied after cancellation.
    nw_browser_t browser;
    nw_interface_t interface;
    std::array<nw_interface_t, 32> routes {};
    size_t routeCount = 0, nextRoute = 0;
    uint64_t resolutionEpoch = 0;
    uint32_t requiredIndex = 0;
    RouteQuery resolve, addresses;
    std::string instance;
    bool peerToPeer = false, stopping = false, connectionStopped = false, browserStopped = true;
    uint8_t remoteAuthReason = 0; // Only a recognized protocol enum survives metadata teardown.
    bool isolatedTransport = false;
    // Library streams own one admitted transport. Only an explicit Rust close
    // after serving has drained may retire it; stream failure alone cannot.
    dispatch_block_t retireTransport = nil;
    bool transportStopped = true;
    uint16_t port = 0;
    std::mutex mutex;
    std::condition_variable stopped;
    bool cancelled = false;
    bool ready = false; // All fields except cancelled are confined to queue().
    bool readEnded = false;
    Completion completion = nullptr;
    explicit Connection(nw_connection_t value): value(value) {}
};
using SwarmConnectionHandle = std::shared_ptr<Connection>;
[[clang::no_destroy]] static HandleTable<Connection> connections(1);

// All operations on this registry, including SDK delivery and deallocation,
// run on the transport's serial queue. DNS-SD echoes the integer unchanged.
static uintptr_t nextQueryId = 1;
[[clang::no_destroy]] static std::unordered_map<uintptr_t, std::weak_ptr<Connection>> queryOwners;

static void retire_query(RouteQuery &query) {
    if (!query.id) return;
    DNSServiceRef ref = query.ref;
    queryOwners.erase(query.id);
    query = {};
    DNSServiceRefDeallocate(ref);
}

template<class Start>
static bool start_query(const SwarmConnectionHandle &handle, RouteQuery &query, Start start) {
    if (query.id || !nextQueryId) return false;
    const uintptr_t id = nextQueryId++;
    DNSServiceRef ref = nullptr;
    // The output ref is defined only on success. Callbacks are delivered
    // after queue assignment, never by polling these references.
    if (start(&ref, reinterpret_cast<void *>(id)) || !ref) return false;
    query = {id, ref};
    queryOwners.emplace(id, handle);
    if (!DNSServiceSetDispatchQueue(ref, queue())) return true;
    retire_query(query);
    return false;
}

static SwarmConnectionHandle query_owner(void *context, RouteQuery Connection::*slot,
                                         DNSServiceRef ref, DNSServiceErrorType error) {
    const auto id = reinterpret_cast<uintptr_t>(context);
    auto it = queryOwners.find(id);
    if (it == queryOwners.end()) return nullptr;
    auto owner = it->second.lock();
    if (!owner) return nullptr;
    const auto &active = (*owner).*slot;
    if (active.id != id || (!error && active.ref != ref)) return nullptr;
    return owner;
}

static void clear_resolution(const SwarmConnectionHandle &handle) {
    ++handle->resolutionEpoch;
    retire_query(handle->resolve);
    retire_query(handle->addresses);
}
static void finished_connection(const SwarmConnectionHandle &handle) {
    if (!handle->stopping || !handle->connectionStopped || !handle->browserStopped) return;
    if (handle->completion) {
        auto callback = handle->completion; handle->completion = nullptr;
        callback(-1, 0);
    }
    if (!handle->transportStopped) return;
    { std::lock_guard<std::mutex> lock(handle->mutex); handle->cancelled = true; }
    handle->stopped.notify_all();
}
static void cancel_connection(const SwarmConnectionHandle &handle) {
    handle->stopping = true; handle->ready = false;
    clear_resolution(handle);
    if (handle->browser && !handle->browserStopped) nw_browser_cancel(handle->browser);
    if (handle->value && !handle->connectionStopped) nw_connection_cancel(handle->value);
    finished_connection(handle);
}
static bool selected_path(const SwarmConnectionHandle &handle, nw_path_t path) {
    if (!path) return false;
    const auto remote = copy_endpoint_address(nw_path_copy_effective_remote_endpoint(path));
    return on_link_interface(path, remote, handle->interface, handle->requiredIndex) != nil;
}
static nw_protocol_metadata_t quic_metadata(const SwarmConnectionHandle &handle) {
    auto quic = nw_protocol_copy_quic_definition();
    return handle->transportGroup ? nw_connection_group_copy_protocol_metadata(handle->transportGroup, quic)
        : handle->value ? nw_connection_copy_protocol_metadata(handle->value, quic) : nil;
}
static uint8_t auth_reason(const char *reason) {
    if (!reason) return 0;
    // These six wire values are the entire FFI contract. Never store or log
    // the sender's string, and never scan an unbounded close description.
    static constexpr const char *known[] = {
        "wrong-pin", "pin-required", "not-pin-protected", "auth-throttled", "busy", "code-retired"
    };
    for (uint8_t i = 0; i < std::size(known); ++i) {
        if (!strncmp(reason, known[i], strlen(known[i]) + 1)) return i + 1;
    }
    return 0;
}
static void capture_auth_reason(const SwarmConnectionHandle &handle, nw_content_context_t context = nil) {
    // Only outgoing swarm dials need diagnostics. The pointer is borrowed
    // from this exact transport's metadata and never leaves the queue.
    if (handle->remoteAuthReason || handle->instance.empty() || handle->isolatedTransport) return;
    if (context) {
        __attribute__((objc_precise_lifetime)) nw_protocol_metadata_t metadata =
            nw_content_context_copy_protocol_metadata(context, nw_protocol_copy_quic_definition());
        if (metadata) handle->remoteAuthReason = auth_reason(nw_quic_get_application_error_reason(metadata));
        if (handle->remoteAuthReason) return;
    }
    if (handle->outgoingQUIC) {
        handle->remoteAuthReason = auth_reason(nw_quic_get_application_error_reason(handle->outgoingQUIC));
        if (handle->remoteAuthReason) return;
    }
    __attribute__((objc_precise_lifetime)) nw_protocol_metadata_t metadata = quic_metadata(handle);
    if (metadata) handle->remoteAuthReason = auth_reason(nw_quic_get_application_error_reason(metadata));
}
static void start_connection(SwarmConnectionHandle handle) {
    handle->connectionStopped = false;
    nw_connection_set_queue(handle->value, queue());
    nw_connection_set_path_changed_handler(handle->value, ^(nw_path_t path) {
        if (handle->ready && !selected_path(handle, path)) cancel_connection(handle);
    });
    nw_connection_set_state_changed_handler(handle->value, ^(nw_connection_state_t state, __unused nw_error_t error) {
        if (state == nw_connection_state_ready) {
            handle->ready = !handle->stopping && selected_path(handle, nw_connection_copy_current_path(handle->value));
            if (!handle->ready) { cancel_connection(handle); return; }
            if (!handle->instance.empty() && !handle->isolatedTransport) handle->outgoingQUIC = quic_metadata(handle);
            if (handle->completion) {
                auto callback = handle->completion; handle->completion = nullptr;
                callback(0, 0);
            }
        } else if (state == nw_connection_state_failed) {
            capture_auth_reason(handle);
            cancel_connection(handle);
        } else if (state == nw_connection_state_cancelled) {
            capture_auth_reason(handle);
            handle->outgoingQUIC = nil;
            handle->connectionStopped = true;
            nw_connection_set_path_changed_handler(handle->value, nil);
            nw_connection_set_state_changed_handler(handle->value, nil);
            handle->transportGroup = nil;
            handle->value = nil; // Break the connection/handler ownership cycle after its final callback.
            cancel_connection(handle);
        }
    });
    nw_connection_start(handle->value);
}
static void resolve_next(SwarmConnectionHandle handle);
static void schedule_next(SwarmConnectionHandle handle, int64_t delay) {
    if (handle->nextRoute >= handle->routeCount) return;
    auto epoch = handle->resolutionEpoch;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, delay), queue(), ^{
        if (!handle->stopping && !handle->value && handle->resolutionEpoch == epoch) resolve_next(handle);
    });
}
// DNS-SD owns the input until this callback returns. Copy a complete address
// before inspecting its IP fields and pass the canonical size on to Network.
static bool copy_resolved_address(const sockaddr *address, uint16_t port, uint32_t index,
                                  sockaddr_storage &target) {
    const auto copy = copy_socket_address(address);
    if (const auto *ip = copy.v4()) {
        auto value = *ip;
        value.sin_port = port; // DNS-SD supplies network byte order.
        memcpy(&target, &value, sizeof(value));
        return true;
    }
    if (const auto *ip = copy.v6()) {
        if (!scope_matches_interface(copy, index)) return false;
        auto value = *ip;
        value.sin6_port = port;
        if (IN6_IS_ADDR_LINKLOCAL(&value.sin6_addr)) {
            if (!index) return false;
            value.sin6_addr = address_without_scope(value.sin6_addr);
            value.sin6_scope_id = index;
        }
        memcpy(&target, &value, sizeof(value));
        return true;
    }
    return false;
}
static void resolved_address(DNSServiceRef ref, DNSServiceFlags flags, uint32_t index, DNSServiceErrorType error,
                             const char *, const sockaddr *address, uint32_t ttl, void *context) {
    auto handle = query_owner(context, &Connection::addresses, ref, error);
    if (!handle || handle->stopping || handle->value) return;
    if (error) { schedule_next(handle, 300 * NSEC_PER_MSEC); return; }
    sockaddr_storage target {};
    if (!(flags & kDNSServiceFlagsAdd) || !ttl || index != nw_interface_get_index(handle->interface) ||
        !copy_resolved_address(address, handle->port, index, target) ||
        !local_address(copy_socket_address((const sockaddr *)&target), handle->interface)) {
        schedule_next(handle, 300 * NSEC_PER_MSEC);
        return;
    }
    auto params = parameters(handle->peerToPeer);
    if (!params) { cancel_connection(handle); return; }
    nw_parameters_require_interface(params, handle->interface);
    auto stack = nw_parameters_copy_default_protocol_stack(params);
    nw_ip_options_set_hop_limit(nw_protocol_stack_copy_internet_protocol(stack), 1);
    auto endpoint = nw_endpoint_create_address((sockaddr *)&target);
    clear_resolution(handle);
    // No QUIC packet is sent until numeric on-link validation and binding above.
    if (!endpoint) { cancel_connection(handle); return; }
    if (handle->isolatedTransport) {
        // Network.framework may otherwise join another request's QUIC
        // transport. A fresh privacy context is the public cache boundary;
        // its logging description is not its identity. Never reuse a context
        // across library requests or fall back to the process-wide context.
        auto privacy = nw_privacy_context_create("Nearby library request");
        if (!privacy) { cancel_connection(handle); return; }
        nw_parameters_set_privacy_context(params, privacy);
    }
    handle->value = nw_connection_create(endpoint, params);
    if (!handle->value) { cancel_connection(handle); return; }
    start_connection(handle);
    nw_browser_cancel(handle->browser);
}
static void resolved_service(DNSServiceRef ref, DNSServiceFlags, uint32_t index, DNSServiceErrorType error,
                             const char *, const char *host, uint16_t port, uint16_t, const unsigned char *, void *context) {
    auto handle = query_owner(context, &Connection::resolve, ref, error);
    if (!handle || handle->stopping || handle->value) return;
    if (error || !host || !port || index != nw_interface_get_index(handle->interface)) {
        cancel_connection(handle); return;
    }
    size_t length = strnlen(host, 1009);
    if (length < 7 || length >= 1009 || strcasecmp(host + length - 7, ".local.")) {
        cancel_connection(handle); return;
    }
    // DNS-SD resolve subscriptions remain active through TXT/SRV changes. Retire
    // this one before admitting exactly one address operation; copy its borrowed
    // hostname before deallocation invalidates the callback payload.
    std::string resolvedHost(host, length);
    retire_query(handle->resolve);
    handle->port = port; // DNS-SD supplies network byte order.
    if (!start_query(handle, handle->addresses, [&](DNSServiceRef *out, void *cookie) {
        return DNSServiceGetAddrInfo(out, kDNSServiceFlagsIncludeP2P | kDNSServiceFlagsIncludeAWDL,
            index, kDNSServiceProtocol_IPv4 | kDNSServiceProtocol_IPv6, resolvedHost.c_str(),
            resolved_address, cookie);
    })) cancel_connection(handle);
}
static void resolve_next(SwarmConnectionHandle handle) {
    clear_resolution(handle);
    if (handle->stopping || handle->value) return;
    if (handle->nextRoute >= handle->routeCount) { cancel_connection(handle); return; }
    handle->interface = handle->routes[handle->nextRoute++];
    if (!start_query(handle, handle->resolve, [&](DNSServiceRef *out, void *cookie) {
        return DNSServiceResolve(out, kDNSServiceFlagsIncludeP2P | kDNSServiceFlagsIncludeAWDL,
            nw_interface_get_index(handle->interface), handle->instance.c_str(),
            "_localswarm._tcp", "local.", resolved_service, cookie);
    })) { clear_resolution(handle); schedule_next(handle, 0); }
    else schedule_next(handle, NSEC_PER_SEC);
}
extern "C" uint64_t kiwix_swarm_connect(BonjourInstance instance, bool peerToPeer, bool isolatedTransport, uint32_t requiredIndex) {
    if (!identityReady.load(std::memory_order_acquire) || !instance.length || instance.length > sizeof(instance.bytes)
        || memchr(instance.bytes, 0, instance.length)) return 0;
    auto handle = std::make_shared<Connection>(nil);
    handle->connectionStopped = true;
    handle->instance.assign(reinterpret_cast<const char *>(instance.bytes), instance.length);
    handle->peerToPeer = peerToPeer;
    handle->requiredIndex = isolatedTransport ? requiredIndex : 0;
    handle->isolatedTransport = isolatedTransport;
    return connections.insert(handle);
}
extern "C" uint32_t kiwix_swarm_interface_index(uint64_t id) {
    auto handle = connections.get(id);
    if (!handle) return 0;
    __block uint32_t index = 0;
    dispatch_sync(queue(), ^{
        if (!handle->ready || handle->stopping || !handle->interface) return;
        if (selected_path(handle, nw_connection_copy_current_path(handle->value))) {
            index = nw_interface_get_index(handle->interface);
        }
    });
    return index;
}
extern "C" AddressValue kiwix_swarm_local_address(uint64_t id) {
    auto handle = connections.get(id);
    if (!handle) return {};
    __block AddressValue address {};
    dispatch_sync(queue(), ^{
        if (!handle->ready || handle->stopping || !handle->value) return;
        auto path = nw_connection_copy_current_path(handle->value);
        if (!path) return;
        const auto local = copy_endpoint_address(nw_path_copy_effective_local_endpoint(path));
        const auto remote = copy_endpoint_address(nw_path_copy_effective_remote_endpoint(path));
        if (local.family() == AF_UNSPEC || local.family() != remote.family() ||
            !on_link_interface(path, remote, handle->interface, handle->requiredIndex, &local)) return;
        address.length = static_cast<uint8_t>(copy_ip_identity(local, address.bytes));
    });
    return address;
}
extern "C" bool kiwix_swarm_remote_endpoint(uint64_t id, AddressValue *ip, uint16_t *port, uint32_t *scope) {
    auto handle = connections.get(id);
    if (!handle) return false;
    __block bool ok = false;
    dispatch_sync(queue(), ^{
        if (!handle->ready || handle->stopping || !handle->value) return;
        auto path = nw_connection_copy_current_path(handle->value);
        if (!path) return;
        const auto local = copy_endpoint_address(nw_path_copy_effective_local_endpoint(path));
        const auto remote = copy_endpoint_address(nw_path_copy_effective_remote_endpoint(path));
        auto interface = on_link_interface(path, remote, handle->interface, handle->requiredIndex, &local);
        if (!interface || local.family() == AF_UNSPEC || remote.family() != local.family()) return;
        *port = ntohs(remote.v4() ? remote.v4()->sin_port : remote.v6()->sin6_port);
        *scope = remote.v6() && IN6_IS_ADDR_LINKLOCAL(&remote.v6()->sin6_addr) ? nw_interface_get_index(interface) : 0;
        ip->length = static_cast<uint8_t>(copy_ip_identity(remote, ip->bytes));
        ok = *port != 0;
    });
    return ok;
}
extern "C" uint8_t kiwix_swarm_remote_auth_reason(uint64_t id) {
    auto handle = connections.get(id);
    if (!handle) return 0;
    __block uint8_t reason = 0;
    dispatch_sync(queue(), ^{
        capture_auth_reason(handle);
        reason = handle->remoteAuthReason;
    });
    return reason;
}
extern "C" bool kiwix_swarm_share_code_exporter(uint64_t id, uint8_t *output) {
    auto handle = connections.get(id);
    if (!handle) return false;
    __block bool ok = false;
    dispatch_sync(queue(), ^{
        if (!handle->ready || handle->stopping || !handle->value ||
            !selected_path(handle, nw_connection_copy_current_path(handle->value))) return;
        auto metadata = quic_metadata(handle);
        if (!metadata) return;
        auto tls = nw_quic_copy_sec_protocol_metadata(metadata);
        if (!tls) return;
        static constexpr char label[] = "EXPORTER-LocalSwarm-share-code";
        auto secret = sec_protocol_metadata_create_secret(tls, sizeof(label) - 1, label, 32);
        if (!secret || dispatch_data_get_size(secret) != 32) return;
        const void *bytes = nullptr;
        size_t length = 0;
        __attribute__((objc_precise_lifetime)) dispatch_data_t mapped = dispatch_data_create_map(secret, &bytes, &length);
        if (!mapped || !bytes || length != 32) return;
        memcpy(output, bytes, length);
        ok = true;
    });
    return ok;
}
extern "C" bool kiwix_swarm_interface_has_address(uint32_t index, AddressValue address) {
    const auto length = address.length;
    if (!index || (length != 4 && length != 16)) return false;
    std::array<uint8_t, sizeof(in6_addr)> expected {};
    if (length == sizeof(in6_addr)) {
        sockaddr_in6 ip {};
        memcpy(&ip.sin6_addr, address.bytes, sizeof(ip.sin6_addr));
        if (!scope_matches_interface(SocketAddress{ip}, index)) return false;
        const auto value = address_without_scope(ip.sin6_addr);
        memcpy(expected.data(), &value, sizeof(value));
    } else {
        memcpy(expected.data(), address.bytes, length);
    }
    ifaddrs *addresses = nullptr;
    if (getifaddrs(&addresses) != 0) return false;
    bool found = false;
    for (auto item = addresses; item && !found; item = item->ifa_next) {
        if (!item->ifa_name || !(item->ifa_flags & IFF_UP) || if_nametoindex(item->ifa_name) != index) continue;
        const auto own = copy_socket_address(item->ifa_addr);
        found = scope_matches_interface(own, index) && ip_identity_matches(own, expected.data(), length);
    }
    freeifaddrs(addresses);
    return found;
}
extern "C" void kiwix_swarm_start(uint64_t id, Completion completion) {
    auto handle = connections.get(id);
    if (!handle) { completion(-1, 0); return; }
    dispatch_async(queue(), ^{
        if (handle->stopping) { completion(-1, 0); return; }
        handle->completion = completion;
        if (handle->value) { start_connection(handle); return; }
        auto params = nw_parameters_create();
        nw_parameters_set_include_peer_to_peer(params, handle->peerToPeer);
        nw_parameters_prohibit_interface_type(params, nw_interface_type_cellular);
        auto descriptor = nw_browse_descriptor_create_bonjour_service("_localswarm._tcp", "local.");
        handle->browser = nw_browser_create(descriptor, params);
        if (!handle->browser) { cancel_connection(handle); return; }
        handle->browserStopped = false;
        nw_browser_set_queue(handle->browser, queue());
        nw_browser_set_state_changed_handler(handle->browser, ^(nw_browser_state_t state, nw_error_t) {
            if (state == nw_browser_state_failed) cancel_connection(handle);
            else if (state == nw_browser_state_cancelled) {
                handle->browserStopped = true;
                nw_browser_set_browse_results_changed_handler(handle->browser, nil);
                nw_browser_set_state_changed_handler(handle->browser, nil);
                handle->browser = nil; // The cancelled browser must not retain its captured owner.
                finished_connection(handle);
            }
        });
        nw_browser_set_browse_results_changed_handler(handle->browser, ^(nw_browse_result_t, nw_browse_result_t result, bool) {
            if (!result || handle->stopping || handle->value) return;
            auto endpoint = nw_browse_result_copy_endpoint(result);
            const char *name = nw_endpoint_get_bonjour_service_name(endpoint);
            if (!name || handle->instance != name) return;
            nw_browse_result_enumerate_interfaces(result, ^bool(nw_interface_t interface) {
                if (!sharing_interface(interface) || direct_interface(interface) != handle->peerToPeer) return true;
                auto index = nw_interface_get_index(interface);
                if (handle->requiredIndex && index != handle->requiredIndex) return true;
                for (size_t i = 0; i < handle->routeCount; ++i)
                    if (nw_interface_get_index(handle->routes[i]) == index) return true;
                if (handle->routeCount < handle->routes.size()) handle->routes[handle->routeCount++] = interface;
                return true;
            });
            if (!handle->routeCount) return;
            if (!handle->interface) resolve_next(handle);
            else schedule_next(handle, NSEC_PER_SEC);
        });
        nw_browser_start(handle->browser);
    });
}
// Network.framework lends its immutable dispatch data for the callback.
using ReadCompletion = void (*)(uint64_t, int, dispatch_data_t);
extern "C" void kiwix_swarm_read(uint64_t id, size_t maximum, uint64_t request, ReadCompletion completion) {
    auto handle = connections.get(id);
    if (!handle) { completion(request, -1, nil); return; }
    dispatch_async(queue(), ^{
        if (!handle->ready) { completion(request, -1, nil); return; }
        if (handle->readEnded) { completion(request, 0, nil); return; }
        nw_connection_receive(handle->value, 1, (uint32_t)maximum, ^(dispatch_data_t data, nw_content_context_t context, bool complete, nw_error_t error) {
            if (error || (complete && context && nw_content_context_get_is_final(context))) capture_auth_reason(handle, context);
            if (!handle->ready) { completion(request, -1, nil); return; }
            const bool empty = !data || dispatch_data_get_size(data) == 0;
            if (error) {
                // A receive queued before the final callback can still reach the OS.
                const bool exhausted = empty && handle->readEnded &&
                    nw_error_get_error_domain(error) == nw_error_domain_posix && nw_error_get_error_code(error) == ENODATA;
                completion(request, exhausted ? 0 : -1, nil);
                return;
            }
            if (complete && context && nw_content_context_get_is_final(context)) {
                // The final payload and FIN can arrive together. Deliver the bytes
                // now and retain EOF for the next read on this same stream.
                handle->readEnded = true;
            } else if (empty && complete && context) {
                // Let the live Rust reader request the next message. A cancelled
                // reader must never re-arm its operation from this native queue.
                completion(request, 1, nil);
                return;
            }
            completion(request, empty && !handle->readEnded ? -1 : 0, data);
        });
    });
}
extern "C" void kiwix_swarm_write(uint64_t id, dispatch_data_t data, Completion completion) {
    auto handle = connections.get(id);
    if (!handle) { completion(-1, 0); return; }
    const size_t length = dispatch_data_get_size(data);
    // ARC retains the immutable bytes and the completion across queue handoffs.
    dispatch_async(queue(), ^{
        if (!handle->ready) { completion(-1, 0); return; }
        nw_connection_send(handle->value, data, NW_CONNECTION_DEFAULT_MESSAGE_CONTEXT, false, ^(nw_error_t error) {
            completion(error ? -1 : 0, length);
        });
    });
}
static void queue_cancel_connection(SwarmConnectionHandle handle) {
    dispatch_async(queue(), ^{
        auto retire = handle->retireTransport;
        handle->retireTransport = nil;
        if (retire) retire();
        cancel_connection(handle);
    });
}
extern "C" void kiwix_swarm_cancel(uint64_t id) {
    if (auto handle = connections.get(id)) queue_cancel_connection(handle);
}
extern "C" void kiwix_swarm_join(uint64_t id) {
    auto handle = connections.get(id);
    if (!handle) return;
    queue_cancel_connection(handle);
    std::unique_lock<std::mutex> lock(handle->mutex);
    handle->stopped.wait(lock, [&] { return handle->cancelled; });
}
extern "C" void kiwix_swarm_release(uint64_t id) {
    if (auto handle = connections.take(id)) queue_cancel_connection(handle);
}
extern "C" RouteValue kiwix_swarm_route(uint64_t id) {
    auto handle = connections.get(id);
    if (!handle) return {};
    __block std::string text;
    dispatch_sync(queue(), ^{
        if (!handle->ready || !handle->value || handle->stopping) return;
        text = route_text(nw_connection_copy_current_path(handle->value), handle->interface, handle->requiredIndex);
    });
    RouteValue route {};
    route.length = static_cast<uint8_t>(std::min(text.size(), sizeof(route.bytes)));
    memcpy(route.bytes, text.data(), route.length);
    return route;
}

struct Listener {
    nw_listener_t value;
    std::mutex mutex;
    std::condition_variable stopped;
    bool cancelled = false;
    bool stopping = false, listenerStopped = false;
    enum class GroupPhase : uint8_t { AwaitingStream, Active, Retiring };
    std::array<nw_connection_group_t, 16> groups {};
    std::array<uint64_t, 16> groupEpochs {};
    std::array<GroupPhase, 16> groupPhases {};
    std::array<std::weak_ptr<Connection>, 16> requests {};
    bool oneRequest;
    size_t groupCount = 0;
    Completion ready = nullptr;
    Accepted accept;
    Listener(nw_listener_t value, Accepted accept, Completion ready, bool oneRequest):
        value(value), oneRequest(oneRequest), ready(ready), accept(accept) {}
};
using ListenerHandle = std::shared_ptr<Listener>;
[[clang::no_destroy]] static HandleTable<Listener> listeners(2);
static void finished_listener(const ListenerHandle &listener) {
    if (!listener->listenerStopped || listener->groupCount) return;
    { std::lock_guard<std::mutex> lock(listener->mutex); listener->cancelled = true; }
    listener->stopped.notify_all();
}
static void cancel_listener(const ListenerHandle &listener) {
    listener->stopping = true;
    for (size_t index = 0; index < listener->groups.size(); ++index) {
        if (listener->groups[index]) nw_connection_group_cancel(listener->groups[index]);
    }
    if (listener->value && !listener->listenerStopped) nw_listener_cancel(listener->value);
    finished_listener(listener);
}
extern "C" uint64_t kiwix_swarm_listen(Accepted accept, Completion ready, bool oneRequest) {
    auto params = parameters();
    auto value = params ? nw_listener_create(params) : nil;
    if (!value) { ready(-1, 0); return 0; }
    auto listener = std::make_shared<Listener>(value, accept, ready, oneRequest);
    const auto id = listeners.insert(listener);
    if (!id) { ready(-1, 0); return 0; }
    nw_listener_set_queue(value, queue());
    // A multiplex listener owns QUIC transports separately from their incoming
    // application streams. Bound and retain the transports here; Rust receives
    // only their actual incoming byte streams, not a transport placeholder.
    nw_listener_set_new_connection_group_handler(value, ^(nw_connection_group_t group) {
        size_t slot = 0;
        while (slot < listener->groups.size() && listener->groups[slot]) ++slot;
        if (listener->stopping || !listener->accept || slot == listener->groups.size()) {
            nw_connection_group_cancel(group); return;
        }
        listener->groups[slot] = group;
        ++listener->groupCount;
        void *key = (__bridge void *)group;
        const auto epoch = ++listener->groupEpochs[slot];
        listener->groupPhases[slot] = Listener::GroupPhase::AwaitingStream;
        nw_connection_group_set_queue(group, queue());
        nw_connection_group_set_receive_handler(group, 1, true,
            ^(__unused dispatch_data_t content, __unused nw_content_context_t context, __unused bool complete) {
                auto current = listener->groups[slot];
                if ((__bridge void *)current == key && listener->groupEpochs[slot] == epoch) {
                    listener->groupPhases[slot] = Listener::GroupPhase::Retiring;
                    nw_connection_group_cancel(current);
                }
            });
        nw_connection_group_set_new_connection_handler(group, ^(nw_connection_t incoming) {
            if (listener->stopping || !listener->accept || (__bridge void *)listener->groups[slot] != key ||
                listener->groupEpochs[slot] != epoch || listener->groupPhases[slot] == Listener::GroupPhase::Retiring ||
                (listener->oneRequest && listener->groupPhases[slot] != Listener::GroupPhase::AwaitingStream)) {
                nw_connection_cancel(incoming); return;
            }
            auto request = std::make_shared<Connection>(incoming);
            if (!listener->oneRequest) request->transportGroup = listener->groups[slot];
            const auto id = connections.insert(request);
            if (!id) {
                nw_connection_cancel(incoming);
                listener->groupPhases[slot] = Listener::GroupPhase::Retiring;
                nw_connection_group_cancel(listener->groups[slot]);
                return;
            }
            listener->groupPhases[slot] = Listener::GroupPhase::Active;
            if (listener->oneRequest) {
                listener->requests[slot] = request;
                request->transportStopped = false;
                std::weak_ptr<Listener> weak = listener;
                request->retireTransport = ^{
                    auto owner = weak.lock();
                    if (!owner || owner->groupEpochs[slot] != epoch ||
                        (__bridge void *)owner->groups[slot] != key ||
                        owner->groupPhases[slot] == Listener::GroupPhase::Retiring) return;
                    // Cancelling an accepted nw_connection closes only its
                    // stream. Retire the owning QUIC transport after Rust has
                    // consumed the application ACK and drained source work.
                    owner->groupPhases[slot] = Listener::GroupPhase::Retiring;
                    nw_connection_group_cancel(owner->groups[slot]);
                };
            }
            listener->accept(id);
        });
        nw_connection_group_set_state_changed_handler(group,
            ^(nw_connection_group_state_t state, __unused nw_error_t error) {
                auto current = listener->groups[slot];
                if ((__bridge void *)current != key || listener->groupEpochs[slot] != epoch) return;
                if (state == nw_connection_group_state_failed) {
                    listener->groupPhases[slot] = Listener::GroupPhase::Retiring;
                    nw_connection_group_cancel(current);
                } else if (state == nw_connection_group_state_cancelled) {
                    listener->groups[slot] = nil;
                    listener->groupPhases[slot] = Listener::GroupPhase::Retiring;
                    --listener->groupCount;
                    if (auto request = listener->requests[slot].lock()) {
                        request->transportStopped = true;
                        finished_connection(request);
                    }
                    listener->requests[slot].reset();
                    finished_listener(listener);
                }
            });
        nw_connection_group_start(group);
        // A completed handshake without an application stream must not hold
        // one of the bounded admission slots for the transport's idle timeout.
        // The weak owner and generation fence cannot retain or cancel a later
        // listener/transport that happens to reuse this slot or object address.
        std::weak_ptr<Listener> weak = listener;
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 8 * NSEC_PER_SEC), queue(), ^{
            auto active = weak.lock();
            if (active && !active->stopping && active->groupEpochs[slot] == epoch &&
                active->groupPhases[slot] == Listener::GroupPhase::AwaitingStream &&
                (__bridge void *)active->groups[slot] == key) {
                active->groupPhases[slot] = Listener::GroupPhase::Retiring;
                nw_connection_group_cancel(active->groups[slot]);
            }
        });
    });
    nw_listener_set_state_changed_handler(value, ^(nw_listener_state_t state, __unused nw_error_t error) {
        if (state == nw_listener_state_ready && listener->ready && !listener->stopping) {
            auto callback = listener->ready; listener->ready = nullptr;
            callback(0, nw_listener_get_port(listener->value));
        } else if (state == nw_listener_state_failed) { cancel_listener(listener); }
        else if (state == nw_listener_state_cancelled) {
            listener->stopping = true;
            listener->listenerStopped = true;
            listener->value = nil;
            if (listener->ready) { auto callback = listener->ready; listener->ready = nullptr; callback(-1, 0); }
            // All accept callbacks precede cancellation on this queue. Closing
            // the Rust sender wakes its supervisor after initial readiness too.
            listener->accept = nil;
            for (size_t index = 0; index < listener->groups.size(); ++index) {
                if (listener->groups[index]) nw_connection_group_cancel(listener->groups[index]);
            }
            finished_listener(listener);
        }
    });
    nw_listener_start(value);
    return id;
}
extern "C" void kiwix_swarm_listener_cancel(uint64_t id) {
    auto listener = listeners.get(id);
    if (!listener) return;
    dispatch_async(queue(), ^{ cancel_listener(listener); });
}
extern "C" void kiwix_swarm_listener_join(uint64_t id) {
    auto handle = listeners.get(id);
    if (!handle) return;
    dispatch_async(queue(), ^{ cancel_listener(handle); });
    std::unique_lock<std::mutex> lock(handle->mutex);
    handle->stopped.wait(lock, [&] { return handle->cancelled; });
}
extern "C" void kiwix_swarm_listener_release(uint64_t id) {
    if (auto handle = listeners.take(id)) dispatch_async(queue(), ^{ cancel_listener(handle); });
}
