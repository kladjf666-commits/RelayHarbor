#include "socket_owner.h"

// Identify the client end, never the proxy process. A shared descriptor is ambiguous.
static int identify(int port, int peer) {
    int bytes = proc_listpids(PROC_UID_ONLY, getuid(), NULL, 0);
    if (bytes <= 0 || bytes > 1024 * 1024) return 1;
    int capacity = bytes + 256 * sizeof(pid_t);
    pid_t *pids = malloc(capacity);
    if (!pids) return 1;
    int used = proc_listpids(PROC_UID_ONLY, getuid(), pids, capacity);
    pid_t owner = 0;
    if (used > 0 && used < capacity) {
        for (int i = 0; i < used / (int)sizeof(pid_t); i++) {
            pid_t pid = pids[i];
            if (pid <= 1 || !owns(pid, port, peer)) continue;
            if (owner) { owner = 0; break; }
            owner = pid;
        }
    }
    free(pids);
    char path[PROC_PIDPATHINFO_MAXSIZE];
    if (!owner || proc_pidpath(owner, path, sizeof(path)) <= 0 ||
        path[0] != '/' || !owns(owner, port, peer)) return 1;
    return fwrite(path, 1, strlen(path), stdout) == strlen(path) ? 0 : 1;
}

int main(int argc, char **argv) {
    if (argc != 4) return 2;
    int port = atoi(argv[2]), peer = atoi(argv[3]);
    if (port < 1 || port > 65535 || peer < 0 || peer > 65535) return 2;
    if (strcmp(argv[1], "--client") == 0 && peer) return identify(port, peer);
    int pid = atoi(argv[1]);
    return pid > 1 && owns(pid, port, peer) ? 0 : 1;
}
