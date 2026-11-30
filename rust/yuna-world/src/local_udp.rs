use std::io;
use std::net::{Ipv4Addr, UdpSocket};

pub(crate) fn connect(port: u16) -> io::Result<UdpSocket> {
    let socket = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0))?;
    socket.connect((Ipv4Addr::LOCALHOST, port))?;
    socket.set_nonblocking(true)?;
    Ok(socket)
}

pub(crate) fn send(socket: &UdpSocket, packet: &[u8]) -> io::Result<bool> {
    match socket.send(packet) {
        Ok(bytes) if bytes == packet.len() => Ok(true),
        Ok(_) => Err(io::Error::new(
            io::ErrorKind::WriteZero,
            "truncated datagram",
        )),
        Err(error) if error.kind() == io::ErrorKind::WouldBlock => Ok(false),
        Err(error) => Err(error),
    }
}
