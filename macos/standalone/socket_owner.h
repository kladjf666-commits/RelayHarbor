#pragma once
#include <arpa/inet.h>
#include <libproc.h>
#include <stdbool.h>
#include <stdlib.h>
#include <stdio.h>
#include <unistd.h>
#include <string.h>
#include <sys/proc_info.h>

static bool loopback(const struct in_sockinfo *socket, bool peer) {
    if (socket->insi_vflag & INI_IPV4) {
        struct in_addr ip = peer ? socket->insi_faddr.ina_46.i46a_addr4
                                 : socket->insi_laddr.ina_46.i46a_addr4;
        return ip.s_addr == htonl(INADDR_LOOPBACK);
    }
    return false;
}

// With a peer port, match the accepted side of this specific connection.
// Before sending credentials, a listening socket alone is insufficient.
static bool owns(int pid, int port, int peer) {
    int needed = proc_pidinfo(pid, PROC_PIDLISTFDS, 0, NULL, 0);
    if (needed <= 0 || needed > 1024 * 1024) return false;
    int capacity = needed + 64 * PROC_PIDLISTFD_SIZE;
    struct proc_fdinfo *fds = malloc((size_t)capacity);
    if (!fds) return false;
    int used = proc_pidinfo(pid, PROC_PIDLISTFDS, 0, fds, capacity);
    bool found = false;
    if (used > 0 && used < capacity) {
        for (int i = 0; i < used / (int)PROC_PIDLISTFD_SIZE; i++) {
            if (fds[i].proc_fdtype != PROX_FDTYPE_SOCKET) continue;
            struct socket_fdinfo info;
            if (proc_pidfdinfo(pid, fds[i].proc_fd, PROC_PIDFDSOCKETINFO,
                               &info, sizeof(info)) != sizeof(info)) continue;
            if (info.psi.soi_kind != SOCKINFO_TCP) continue;
            const struct tcp_sockinfo *tcp = &info.psi.soi_proto.pri_tcp;
            const struct in_sockinfo *ip = &tcp->tcpsi_ini;
            if (ntohs(ip->insi_lport) != port || !loopback(ip, false)) continue;
            if ((!peer && tcp->tcpsi_state == TSI_S_LISTEN) ||
                (peer && tcp->tcpsi_state == TSI_S_ESTABLISHED &&
                 ntohs(ip->insi_fport) == peer && loopback(ip, true))) {
                found = true;
                break;
            }
        }
    }
    free(fds);
    return found;
}
