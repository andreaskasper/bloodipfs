// Gets a mounted FUSE filesystem's descriptor. Root asks the kernel; everybody else asks fusermount3,
// a small setuid program that comes with FUSE, which hands the descriptor over a socket.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

static int run(char *const argv[], char *const env[], int keep) {
    static const char *names[] = {"fusermount3", "fusermount"};
    for (int i = 0; i < 2; i++) {
        posix_spawn_file_actions_t fa;
        posix_spawn_file_actions_init(&fa);
        // dup2 onto itself clears close-on-exec for the child only.
        if (keep >= 0) posix_spawn_file_actions_adddup2(&fa, keep, keep);
        pid_t pid;
        int r = posix_spawnp(&pid, names[i], &fa, NULL, argv, env);
        posix_spawn_file_actions_destroy(&fa);
        if (r == ENOENT) continue;
        if (r) return -r;
        int st;
        while (waitpid(pid, &st, 0) < 0)
            if (errno != EINTR) return -errno;
        return WIFEXITED(st) && WEXITSTATUS(st) == 0 ? 0 : -EPERM;
    }
    return -ENOENT;
}

// Returns the descriptor, or -1 with errno: ENOENT if there is no fusermount3.
int bipfs_fuse_mount(const char *dir, size_t len, int allow_other) {
    if (!len || dir[len - 1]) { errno = EINVAL; return -1; }
    if (geteuid() == 0) {
        int fd = open("/dev/fuse", O_RDWR | O_CLOEXEC | O_NONBLOCK);
        if (fd < 0) return -1;
        char opts[128];
        snprintf(opts, sizeof opts, "fd=%d,rootmode=40000,user_id=0,group_id=0,max_read=1048576%s", fd, allow_other ? ",allow_other" : "");
        if (mount("bloodfs", dir, "fuse.bloodfs", MS_RDONLY | MS_NOSUID | MS_NODEV, opts) == 0) return fd;
        int e = errno;
        close(fd);
        errno = e;
        return -1;
    }
    int sv[2];
    if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, sv)) return -1;
    char comm[32];
    snprintf(comm, sizeof comm, "_FUSE_COMMFD=%d", sv[1]);
    int n = 0;
    while (environ[n]) n++;
    char **env = calloc(n + 2, sizeof *env);
    if (!env) { close(sv[0]); close(sv[1]); errno = ENOMEM; return -1; }
    memcpy(env, environ, n * sizeof *env);
    env[n] = comm;
    char *argv[] = {"fusermount3", "-o", allow_other ? "ro,nosuid,nodev,fsname=bloodfs,subtype=bloodfs,max_read=1048576,allow_other" : "ro,nosuid,nodev,fsname=bloodfs,subtype=bloodfs,max_read=1048576", "--", (char *)dir, NULL};
    int r = run(argv, env, sv[1]);
    free(env);
    close(sv[1]);
    int fd = -1;
    if (r == 0) {
        char byte;
        struct iovec iov = {&byte, 1};
        union { char buf[CMSG_SPACE(sizeof(int))]; struct cmsghdr align; } u;
        struct msghdr m = {.msg_iov = &iov, .msg_iovlen = 1, .msg_control = u.buf, .msg_controllen = sizeof u.buf};
        ssize_t k;
        do k = recvmsg(sv[0], &m, MSG_CMSG_CLOEXEC); while (k < 0 && errno == EINTR);
        struct cmsghdr *c = k > 0 ? CMSG_FIRSTHDR(&m) : NULL;
        if (c && c->cmsg_level == SOL_SOCKET && c->cmsg_type == SCM_RIGHTS) memcpy(&fd, CMSG_DATA(c), sizeof fd);
        if (fd >= 0) fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK);
        else r = -EPROTO;
    }
    close(sv[0]);
    if (fd < 0) errno = -r;
    return fd;
}

int bipfs_fuse_unmount(const char *dir, size_t len) {
    if (!len || dir[len - 1]) { errno = EINVAL; return -1; }
    if (geteuid() == 0) return umount2(dir, MNT_DETACH);
    char *argv[] = {"fusermount3", "-u", "-q", "-z", "--", (char *)dir, NULL};
    int r = run(argv, environ, -1);
    if (r) errno = -r;
    return r ? -1 : 0;
}

unsigned bipfs_uid(void) { return geteuid(); }
unsigned bipfs_gid(void) { return getegid(); }
