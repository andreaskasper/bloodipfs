// Runs a command and writes "seconds cpu_seconds peak_rss_kb" to the file in $MEASURE. Starting it
// straight from Python would count Python's own memory: a child begins as a copy of its parent.
#include <stdio.h>
#include <stdlib.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

int main(int argc, char **argv) {
    struct timespec a, b;
    struct rusage u;
    int st;
    if (argc < 2 || !getenv("MEASURE")) return 2;
    clock_gettime(CLOCK_MONOTONIC, &a);
    pid_t p = fork();
    if (p == 0) { execvp(argv[1], argv + 1); _exit(127); }
    if (wait4(p, &st, 0, &u) < 0) return 2;
    clock_gettime(CLOCK_MONOTONIC, &b);
    FILE *f = fopen(getenv("MEASURE"), "w");
    if (!f) return 2;
    fprintf(f, "%.3f %.3f %ld\n", (b.tv_sec - a.tv_sec) + (b.tv_nsec - a.tv_nsec) / 1e9,
            u.ru_utime.tv_sec + u.ru_utime.tv_usec / 1e6 + u.ru_stime.tv_sec + u.ru_stime.tv_usec / 1e6, u.ru_maxrss);
    fclose(f);
    return WIFEXITED(st) ? WEXITSTATUS(st) : 1;
}
