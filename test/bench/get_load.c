// Gateway load: get_load PORT CONNECTIONS SECONDS PATHS_FILE
// Keeps one request in flight per connection, picks paths at random and counts whole answers.
//   cc -O2 -o get_load get_load.c
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/tcp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

typedef struct {
    int fd, n;
    long left;  // body bytes to come, -1 while the head is incomplete
    uint64_t t;
    char head[8192];
} Conn;

static uint64_t now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000000ull + t.tv_nsec;
}
static uint32_t rs = 2463534242u;
static uint32_t rnd(void) { rs ^= rs << 13; rs ^= rs >> 17; rs ^= rs << 5; return rs; }

static char *paths[200000];
static int npaths;
static uint32_t hist[1000000];

static void ask(Conn *c) {
    char b[1024];
    int n = snprintf(b, sizeof b, "GET %s HTTP/1.1\r\nHost: 127.0.0.1\r\nUser-Agent: load\r\n\r\n", paths[rnd() % npaths]);
    c->left = -1;
    c->n = 0;
    c->t = now();
    if (send(c->fd, b, n, MSG_NOSIGNAL) != n) { perror("send"); exit(1); }
}

int main(int argc, char **argv) {
    if (argc != 5) { fprintf(stderr, "get_load PORT CONNECTIONS SECONDS PATHS_FILE\n"); return 2; }
    char line[2048];
    FILE *f = fopen(argv[4], "r");
    while (f && fgets(line, sizeof line, f) && npaths < 200000) { line[strcspn(line, "\n")] = 0; paths[npaths++] = strdup(line); }
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(atoi(argv[1])), .sin_addr.s_addr = htonl(0x7f000001)};
    int ep = epoll_create1(0), conns = atoi(argv[2]), one = 1;
    Conn *cs = calloc(conns, sizeof(Conn));
    uint64_t start = now(), end = start + (uint64_t)(atof(argv[3]) * 1e9), done = 0, bad = 0, bytes = 0;
    for (int i = 0; i < conns; i++) {
        cs[i].fd = socket(AF_INET, SOCK_STREAM, 0);
        if (connect(cs[i].fd, (void *)&a, sizeof a)) { perror("connect"); return 1; }
        setsockopt(cs[i].fd, 6, TCP_NODELAY, &one, 4);
        struct epoll_event e = {EPOLLIN, {.ptr = &cs[i]}};
        epoll_ctl(ep, EPOLL_CTL_ADD, cs[i].fd, &e);
        ask(&cs[i]);
    }
    static char b[1 << 20];
    struct epoll_event ev[512];
    while (now() < end) {
        int k = epoll_wait(ep, ev, 512, 100);
        for (int i = 0; i < k; i++) {
            Conn *c = ev[i].data.ptr;
            if (c->left < 0) {
                int r = recv(c->fd, c->head + c->n, sizeof c->head - 1 - c->n, 0);
                if (r <= 0) { fprintf(stderr, "closed\n"); return 1; }
                bytes += r;
                c->n += r;
                c->head[c->n] = 0;
                char *z = strstr(c->head, "\r\n\r\n"), *l = strcasestr(c->head, "content-length: ");
                if (!z) continue;
                if (!l || memcmp(c->head, "HTTP/1.1 200", 12)) { bad++; fprintf(stderr, "%.60s\n", c->head); return 1; }
                c->left = atol(l + 16) - (c->head + c->n - z - 4);
            } else {
                long r = recv(c->fd, b, sizeof b, 0);
                if (r <= 0) { fprintf(stderr, "closed\n"); return 1; }
                bytes += r;
                c->left -= r;
            }
            if (c->left == 0) {
                uint64_t us = (now() - c->t) / 1000;
                hist[us < 999999 ? us : 999999]++;
                done++;
                ask(c);
            }
        }
    }
    double s = (now() - start) / 1e9;
    uint64_t sum = 0, p50 = 0, p99 = 0;
    for (int i = 0; i < 1000000; i++) {
        sum += hist[i];
        if (!p50 && sum * 2 >= done) p50 = i;
        if (!p99 && sum * 100 >= done * 99) p99 = i;
    }
    printf("%.0f requests/s  %.0f MiB/s  p50 %lu us  p99 %lu us\n", done / s, bytes / s / 1048576, p50, p99);
    return bad != 0;
}
