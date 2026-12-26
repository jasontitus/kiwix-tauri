// SPDX-License-Identifier: GPL-3.0-or-later
//! Match the hotspot controller's interface receipt against current kernel state.
#![forbid(unsafe_code)]

use nix::ifaddrs::{getifaddrs, InterfaceAddress};
use nix::net::if_::{if_nametoindex, InterfaceFlags};
use std::{ffi::CString, net::Ipv4Addr};

use super::LOST;

pub(super) struct Receipt<'a> {
    pub(super) lease: &'a str,
    name: CString,
    index: u32,
    address: Ipv4Addr,
    mask: u32,
}

impl<'a> Receipt<'a> {
    pub(super) fn parse(
        reply: &'a serde_json::Value,
        peer: Option<Ipv4Addr>,
    ) -> Result<Self, String> {
        let field = |key| {
            reply
                .get(key)
                .and_then(serde_json::Value::as_str)
                .ok_or("Invalid native hotspot interface receipt")
        };
        let address: Ipv4Addr = field("address")?
            .parse()
            .map_err(|_| "Invalid native hotspot IPv4 address")?;
        if !(address.is_private() || address.is_link_local()) {
            return Err("Invalid native hotspot IPv4 address".into());
        }
        let lease = field("lease")?;
        uuid::Uuid::parse_str(lease).map_err(|_| "Invalid native hotspot lease")?;
        let name = field("interfaceName")?;
        if name.is_empty() || name.len() >= libc::IF_NAMESIZE || !name.is_ascii() {
            return Err("Invalid native hotspot interface name".into());
        }
        let name = CString::new(name).map_err(|_| "Invalid native hotspot interface name")?;
        let index = reply
            .get("interfaceIndex")
            .and_then(serde_json::Value::as_u64)
            .and_then(|i| u32::try_from(i).ok())
            .filter(|i| *i > 0)
            .ok_or("Invalid native hotspot interface index")?;
        let prefix = reply
            .get("prefixLength")
            .and_then(serde_json::Value::as_u64)
            .filter(|p| (1..=32).contains(p))
            .ok_or("Invalid native hotspot IPv4 prefix")?;
        let mask = u32::MAX << (32 - prefix);
        if let Some(peer) = peer {
            let number = u32::from(peer);
            let host = number & !mask;
            if peer == address
                || number & mask != u32::from(address) & mask
                || (prefix < 31 && (host == 0 || host == !mask))
            {
                return Err("The selected peer is not on the owned hotspot interface".into());
            }
        }
        Ok(Self {
            lease,
            name,
            index,
            address,
            mask,
        })
    }

    fn matches(&self, row: &InterfaceAddress) -> bool {
        row.interface_name.as_bytes() == self.name.as_bytes()
            && row
                .flags
                .contains(InterfaceFlags::IFF_UP | InterfaceFlags::IFF_RUNNING)
            && !row
                .flags
                .intersects(InterfaceFlags::IFF_LOOPBACK | InterfaceFlags::IFF_POINTOPOINT)
            && row
                .address
                .as_ref()
                .and_then(|a| a.as_sockaddr_in())
                .map(|a| a.ip())
                == Some(self.address)
            && row
                .netmask
                .as_ref()
                .and_then(|a| a.as_sockaddr_in())
                .map(|a| u32::from(a.ip()))
                == Some(self.mask)
    }

    fn check(&self) -> Result<(), String> {
        if if_nametoindex(self.name.as_c_str()) != Ok(self.index) {
            return Err(LOST.into());
        }
        let mut rows = getifaddrs().map_err(|error| error.to_string())?;
        if !rows.any(|row| self.matches(&row)) {
            return Err(LOST.into());
        }
        Ok(())
    }

    fn on_network(&self, row: &InterfaceAddress) -> bool {
        row.address
            .as_ref()
            .and_then(|a| a.as_sockaddr_in())
            .is_some_and(|a| (u32::from(a.ip()) ^ u32::from(self.address)) & self.mask == 0)
    }

    /// A socket that is bound to the address only still receives packets for it
    /// from every interface. Peers must come from the hotspot's network, and
    /// answers to that network leave through the hotspot, so nobody elsewhere
    /// can finish a handshake. That ends when another interface has an address
    /// in the same network: the answers could leave there.
    #[cfg(any(target_os = "android", target_os = "linux", test))]
    fn check_alone(&self, mut rows: impl Iterator<Item = InterfaceAddress>) -> Result<(), String> {
        if rows.any(|row| {
            row.interface_name.as_bytes() != self.name.as_bytes() && self.on_network(&row)
        }) {
            return Err("Another network of this device uses the same addresses as the temporary Wi-Fi. Turn that network off and try again".into());
        }
        Ok(())
    }

    #[cfg(any(target_os = "android", target_os = "linux"))]
    pub(super) fn bind_socket(&self) -> Result<std::net::UdpSocket, String> {
        self.bind_socket_with(|socket, name| socket.bind_device(Some(name)))
    }

    #[cfg(any(target_os = "android", target_os = "linux"))]
    fn bind_socket_with(
        &self,
        bind_device: impl FnOnce(&socket2::Socket, &[u8]) -> std::io::Result<()>,
    ) -> Result<std::net::UdpSocket, String> {
        use socket2::{Domain, Protocol, Socket, Type};
        self.check()?;
        let socket = Socket::new(Domain::IPV4, Type::DGRAM, Some(Protocol::UDP))
            .map_err(|e| e.to_string())?;
        if socket.r#type().ok() != Some(Type::DGRAM) {
            return Err("The owned hotspot requires a UDP socket".into());
        }
        let tied = match bind_device(&socket, self.name.as_bytes_with_nul()) {
            Ok(()) => {
                if socket
                    .device()
                    .map_err(|_| "Android did not retain the exact hotspot interface binding")?
                    .as_deref()
                    != Some(self.name.as_bytes())
                {
                    return Err("Android did not retain the exact hotspot interface binding".into());
                }
                true
            }
            // Before Linux 5.7 only a privileged process may name a device.
            // This is weaker than the binding above: see `check_alone`, which
            // the listener repeats for every connection.
            Err(error) if error.raw_os_error() == Some(libc::EPERM) => false,
            Err(error) => {
                return Err(format!(
                    "Android cannot bind QUIC to the exact temporary-hotspot interface: {error}"
                ));
            }
        };
        socket
            .bind(&std::net::SocketAddrV4::new(self.address, 0).into())
            .map_err(|e| e.to_string())?;
        self.check()?;
        if !tied {
            self.check_alone(getifaddrs().map_err(|error| error.to_string())?)?;
        }
        Ok(socket.into())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::SocketAddrV4;

    fn reply() -> serde_json::Value {
        serde_json::json!({"address":"192.168.23.1","interfaceName":"ap0","interfaceIndex":4,"prefixLength":24,
            "lease":"fcfaa0d2-e067-4bb7-9beb-9f7a87173c6f"})
    }

    #[test]
    fn route_requires_same_active_interface_address_and_mask() {
        let json = reply();
        let receipt = Receipt::parse(&json, Some("192.168.23.2".parse().unwrap())).unwrap();
        assert_eq!(receipt.lease, json["lease"].as_str().unwrap());
        let row = InterfaceAddress {
            interface_name: "ap0".to_string(),
            flags: InterfaceFlags::IFF_UP | InterfaceFlags::IFF_RUNNING,
            address: Some(SocketAddrV4::new(receipt.address, 0).into()),
            netmask: Some(SocketAddrV4::new(Ipv4Addr::from(receipt.mask), 0).into()),
            broadcast: None,
            destination: None,
        };
        assert!(receipt.matches(&row));
        for flags in [
            InterfaceFlags::IFF_UP,
            InterfaceFlags::IFF_RUNNING,
            row.flags | InterfaceFlags::IFF_LOOPBACK,
            row.flags | InterfaceFlags::IFF_POINTOPOINT,
        ] {
            assert!(!receipt.matches(&InterfaceAddress {
                flags,
                ..row.clone()
            }));
        }
        assert!(!receipt.matches(&InterfaceAddress {
            interface_name: "ap1".into(),
            ..row.clone()
        }));
        assert!(!receipt.matches(&InterfaceAddress {
            address: None,
            ..row.clone()
        }));
        assert!(!receipt.matches(&InterfaceAddress {
            netmask: None,
            ..row.clone()
        }));
        assert!(!receipt.matches(&InterfaceAddress {
            netmask: row.address,
            ..row.clone()
        }));
        for ip in [
            "192.168.23.1",
            "192.168.24.2",
            "192.168.23.0",
            "192.168.23.255",
        ] {
            assert!(Receipt::parse(&json, Some(ip.parse().unwrap())).is_err());
        }
        // Without the device binding no other interface may share the network.
        let other = |name: &str, ip: &str| InterfaceAddress {
            interface_name: name.into(),
            address: Some(SocketAddrV4::new(ip.parse().unwrap(), 0).into()),
            ..row.clone()
        };
        for (rows, alone) in [
            (vec![row.clone(), other("wlan0", "192.168.1.5")], true),
            (vec![row.clone(), other("ap0", "192.168.23.7")], true),
            (vec![row.clone(), other("wlan0", "192.168.23.5")], false),
            (vec![other("wlan0", "192.168.23.1"), row.clone()], false),
        ] {
            assert_eq!(receipt.check_alone(rows.into_iter()).is_ok(), alone);
        }
        let wrong_address = SocketAddrV4::new("192.168.23.2".parse().unwrap(), 0);
        assert!(!receipt.matches(&InterfaceAddress {
            address: Some(wrong_address.into()),
            ..row.clone()
        }));
        let ipv6 = std::net::SocketAddrV6::new(std::net::Ipv6Addr::LOCALHOST, 0, 0, 0);
        assert!(!receipt.matches(&InterfaceAddress {
            netmask: Some(ipv6.into()),
            ..row.clone()
        }));
        assert!(!receipt.matches(&InterfaceAddress {
            address: Some(ipv6.into()),
            ..row.clone()
        }));
        let mut point_to_point = json.clone();
        point_to_point["prefixLength"] = 31.into();
        assert!(Receipt::parse(&point_to_point, Some("192.168.23.0".parse().unwrap())).is_ok());
        point_to_point["prefixLength"] = 32.into();
        assert!(Receipt::parse(&point_to_point, None).is_ok());
        assert!(Receipt::parse(&point_to_point, Some("192.168.23.0".parse().unwrap())).is_err());
        let mut invalid = json;
        invalid["interfaceName"] = "ap0\0other".into();
        assert!(Receipt::parse(&invalid, None).is_err());
    }

    #[test]
    fn retired_interface_index_cannot_be_used() {
        let mut json = reply();
        json["interfaceIndex"] = u32::MAX.into();
        let receipt = Receipt::parse(&json, None).unwrap();
        assert!(receipt.check().is_err());
        #[cfg(any(target_os = "android", target_os = "linux"))]
        assert!(receipt.bind_socket().is_err());
    }

    /// Android 8 to 11 phones often run a kernel that does not let an app name
    /// the interface. The socket must then still own the hotspot address.
    #[test]
    #[cfg(any(target_os = "android", target_os = "linux"))]
    #[ignore = "Needs an interface with a private IPv4 address"]
    fn a_kernel_that_refuses_the_device_still_binds_the_hotspot_address() {
        let (name, address, mask) = if_addrs::get_if_addrs().unwrap().into_iter()
            .find_map(|interface| match &interface.addr {
                if_addrs::IfAddr::V4(row) if row.ip.is_private() && !interface.is_p2p() =>
                    Some((interface.name.clone(), row.ip, row.netmask)),
                _ => None,
            }).expect("an interface with a private IPv4 address");
        let json = serde_json::json!({"address": address.to_string(), "interfaceName": name,
            "interfaceIndex": if_nametoindex(name.as_str()).unwrap(),
            "prefixLength": u32::from(mask).leading_ones(), "lease": reply()["lease"]});
        let receipt = Receipt::parse(&json, None).unwrap();
        let refuse = |code| move |_: &socket2::Socket, _: &[u8]| Err(std::io::Error::from_raw_os_error(code));
        let socket = receipt.bind_socket_with(refuse(libc::EPERM)).unwrap();
        assert_eq!(socket.local_addr().unwrap().ip(), address);
        assert!(receipt.bind_socket_with(refuse(libc::ENODEV)).unwrap_err().contains("exact temporary-hotspot"));
        // A device that was accepted but not retained is still refused.
        assert!(receipt.bind_socket_with(|_, _| Ok(())).unwrap_err().contains("did not retain"));
    }
}
