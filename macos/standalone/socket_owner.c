#include "socket_owner.h"

// Same per-socket ownership proof as check-socket, without spawning a process.
bool rh_owns(int pid, int port, int peer) {
    return pid > 1 && port > 0 && port <= 65535 && peer >= 0 && peer <= 65535
        && owns(pid, port, peer);
}
