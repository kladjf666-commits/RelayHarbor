import Foundation

// Authenticate the GUI to launchd's socket using the kernel-supplied audit
// token. Nominate only our own backend PID and its one-use rendezvous nonce.
func requestNetworkHelper(_ token: String, backend: pid_t) -> Bool {
    guard token.utf8.count == 8, token.range(of: "^[a-z0-9_]{8}$", options: .regularExpression) != nil,
          backend > 1 else { return false }
    var address = sockaddr_un()
    address.sun_family = sa_family_t(AF_UNIX)
    address.sun_len = UInt8(MemoryLayout<sockaddr_un>.size)
    let path = "/private/var/run/io.relayharbor.standalone.network.sock"
    withUnsafeMutableBytes(of: &address.sun_path) { $0.copyBytes(from: path.utf8) }
    let fd = socket(AF_UNIX, SOCK_STREAM, 0)
    guard fd >= 0 else { return false }
    defer { close(fd) }
    let rc = withUnsafePointer(to: &address) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
            connect(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
        }
    }
    guard rc == 0 else { return false }
    var pid = backend.bigEndian
    var frame = withUnsafeBytes(of: &pid) { Data($0) }
    frame.append(contentsOf: token.utf8)
    // Keep the connection open until the daemon has read LOCAL_PEERTOKEN.
    var timeout = timeval(tv_sec: 7, tv_usec: 0)
    var ack: UInt8 = 0
    guard setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, socklen_t(MemoryLayout.size(ofValue: timeout))) == 0,
          frame.withUnsafeBytes({ Darwin.write(fd, $0.baseAddress, $0.count) == $0.count }) else { return false }
    return read(fd, &ack, 1) == 1 && ack == 1
}
