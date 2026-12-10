/**
 * @file test_issue_1.c
 * @brief Cross-platform Win32 and POSIX regression & functional test harness for Valkey.
 *
 * Verifies Issue #1 regressions (--maxclients 10000, 64-bit LLP64 detection,
 * BGSAVE stability, and non-blocking accept queues) as well as end-to-end
 * functional server operations (PING, SET/GET, ZADD/ZRANGE, Lua EVAL, RDB
 * SAVE/reload, valkey-check-rdb, valkey-check-aof, and valkey-benchmark) on
 * isolated non-default TCP ports (>= 16379).
 */

#ifdef _WIN32
/** @brief Exclude rarely-used Windows headers before including winsock2.h. */
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
/** @brief Allow standard IPv4 Winsock helpers such as inet_addr. */
#ifndef _WINSOCK_DEPRECATED_NO_WARNINGS
#define _WINSOCK_DEPRECATED_NO_WARNINGS
#endif
#include <direct.h>
#include <windows.h>
#include <winsock2.h>
#include <ws2tcpip.h>
#else
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <signal.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#endif

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/** @brief Base non-default TCP port range start to avoid Redis 6379 collisions. */
#define VALKEY_TEST_BASE_PORT 16379

/** @brief Number of candidate ports to probe above VALKEY_TEST_BASE_PORT. */
#define VALKEY_TEST_PORT_SPAN 1000

/** @brief Maximum captured stdout/stderr buffer size in bytes. */
#define VALKEY_TEST_MAX_OUTPUT 65536

/**
 * @brief Unified typed error codes for the Valkey C test harness.
 */
typedef enum valkey_test_error_t {
    VALKEY_TEST_OK = 0,               /**< Operation succeeded */
    VALKEY_TEST_ERR_USAGE = 1,        /**< Invalid command-line arguments */
    VALKEY_TEST_ERR_SOCKET = 2,       /**< Socket initialization or port probe error */
    VALKEY_TEST_ERR_IO = 3,           /**< File, pipe, or directory I/O error */
    VALKEY_TEST_ERR_PROCESS = 4,      /**< Subprocess creation or crash failure */
    VALKEY_TEST_ERR_TIMEOUT = 5,      /**< Server startup or command timeout */
    VALKEY_TEST_ERR_ASSERTION = 6,    /**< Functional response assertion failed */
    VALKEY_TEST_ERR_BUG_NOT_REPRO = 7 /**< Issue #1 bugs absent (expected clean state) */
} valkey_test_error_t;

/**
 * @brief Cross-platform handle for a background Valkey server subprocess.
 */
typedef struct valkey_server_proc_t {
#ifdef _WIN32
    PROCESS_INFORMATION pi; /**< Win32 process and primary thread handles */
    HANDLE log_handle;      /**< Inherited Win32 file handle for server logs */
#else
    pid_t pid;              /**< POSIX child process identifier */
    int log_fd;             /**< File descriptor for server log output */
#endif
    int running;            /**< Non-zero while the process is active */
    int port;               /**< Bound TCP port assigned to this instance */
    char log_path[512];     /**< Filesystem path to captured server log file */
} valkey_server_proc_t;

/**
 * @brief Sleeps for the specified duration in milliseconds.
 *
 * @param[in] ms Milliseconds to sleep.
 */
static void valkey_sleep_ms(unsigned int ms) {
#ifdef _WIN32
    Sleep((DWORD)ms);
#else
    struct timespec ts;
    ts.tv_sec = (time_t)(ms / 1000U);
    ts.tv_nsec = (long)((ms % 1000U) * 1000000UL);
    nanosleep(&ts, NULL);
#endif
}

/**
 * @brief Initializes platform socket subsystem (Winsock2 on Windows, no-op on POSIX).
 *
 * @return VALKEY_TEST_OK on success, or VALKEY_TEST_ERR_SOCKET on failure.
 */
static valkey_test_error_t valkey_sockets_init(void) {
#ifdef _WIN32
    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) {
        return VALKEY_TEST_ERR_SOCKET;
    }
#endif
    return VALKEY_TEST_OK;
}

/**
 * @brief Cleans up platform socket subsystem.
 */
static void valkey_sockets_cleanup(void) {
#ifdef _WIN32
    WSACleanup();
#endif
}

/**
 * @brief Returns the current process ID as an unsigned integer for temp naming.
 *
 * @return Current process identifier.
 */
static unsigned int valkey_current_pid(void) {
#ifdef _WIN32
    return (unsigned int)GetCurrentProcessId();
#else
    return (unsigned int)getpid();
#endif
}

/**
 * @brief Creates a directory if it does not already exist.
 *
 * @param[in] path Directory path to create.
 * @return VALKEY_TEST_OK on success or if directory exists, VALKEY_TEST_ERR_IO otherwise.
 */
static valkey_test_error_t valkey_ensure_dir(const char *path) {
#ifdef _WIN32
    if (_mkdir(path) == 0 || errno == EEXIST) {
        return VALKEY_TEST_OK;
    }
#else
    if (mkdir(path, 0755) == 0 || errno == EEXIST) {
        return VALKEY_TEST_OK;
    }
#endif
    return VALKEY_TEST_ERR_IO;
}

/**
 * @brief Finds an available non-default loopback TCP port (>= 16379).
 *
 * @param[in] offset Starting offset within the candidate port window.
 * @param[out] out_port Receives the discovered free TCP port.
 * @return VALKEY_TEST_OK on success, or VALKEY_TEST_ERR_SOCKET if none found.
 */
static valkey_test_error_t valkey_find_free_port(unsigned int offset, int *out_port) {
    unsigned int idx;
    if (out_port == NULL) {
        return VALKEY_TEST_ERR_USAGE;
    }
    for (idx = 0; idx < VALKEY_TEST_PORT_SPAN; idx++) {
        int candidate = VALKEY_TEST_BASE_PORT +
                        (int)((offset + idx) % (unsigned int)VALKEY_TEST_PORT_SPAN);
        struct sockaddr_in addr;
#ifdef _WIN32
        SOCKET s = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
        if (s == INVALID_SOCKET) {
            continue;
        }
#else
        int s = socket(AF_INET, SOCK_STREAM, 0);
        if (s < 0) {
            continue;
        }
#endif
        memset(&addr, 0, sizeof(addr));
        addr.sin_family = AF_INET;
        addr.sin_port = htons((unsigned short)candidate);
        addr.sin_addr.s_addr = htonl(0x7f000001UL);

        if (bind(s, (struct sockaddr *)&addr, (int)sizeof(addr)) == 0) {
#ifdef _WIN32
            closesocket(s);
#else
            close(s);
#endif
            *out_port = candidate;
            return VALKEY_TEST_OK;
        }
#ifdef _WIN32
        closesocket(s);
#else
        close(s);
#endif
    }
    return VALKEY_TEST_ERR_SOCKET;
}

/**
 * @brief Starts a background valkey-server instance logging to `log_path`.
 *
 * @param[out] proc Server process state structure to initialize.
 * @param[in] server_exe Path to valkey-server executable.
 * @param[in] port TCP port to bind on 127.0.0.1.
 * @param[in] workdir Working directory passed to `--dir`.
 * @param[in] log_path Destination log file path for server stdout/stderr.
 * @param[in] maxclients_10k Non-zero to pass `--maxclients 10000` (Issue #1 test).
 * @return VALKEY_TEST_OK on success, or a typed error code on failure.
 */
static valkey_test_error_t valkey_start_server(
    valkey_server_proc_t *proc,
    const char *server_exe,
    int port,
    const char *workdir,
    const char *log_path,
    int maxclients_10k) {
    memset(proc, 0, sizeof(*proc));
    proc->port = port;
    snprintf(proc->log_path, sizeof(proc->log_path), "%s", log_path);

#ifdef _WIN32
    {
        SECURITY_ATTRIBUTES sa;
        STARTUPINFOA si;
        char cmdline[2048];

        memset(&sa, 0, sizeof(sa));
        sa.nLength = sizeof(sa);
        sa.bInheritHandle = TRUE;

        proc->log_handle = CreateFileA(
            log_path,
            GENERIC_WRITE,
            FILE_SHARE_READ | FILE_SHARE_WRITE,
            &sa,
            CREATE_ALWAYS,
            FILE_ATTRIBUTE_NORMAL,
            NULL);
        if (proc->log_handle == INVALID_HANDLE_VALUE) {
            printf("Failed to create log file: %s\n", log_path);
            return VALKEY_TEST_ERR_IO;
        }

        memset(&si, 0, sizeof(si));
        si.cb = sizeof(si);
        si.dwFlags = STARTF_USESTDHANDLES;
        si.hStdOutput = proc->log_handle;
        si.hStdError = proc->log_handle;

        if (maxclients_10k) {
            snprintf(
                cmdline,
                sizeof(cmdline),
                "\"%s\" --bind 127.0.0.1 --port %d --dir \"%s\" --maxclients 10000 --save \"\"",
                server_exe,
                port,
                workdir);
        } else {
            snprintf(
                cmdline,
                sizeof(cmdline),
                "\"%s\" --bind 127.0.0.1 --port %d --dir \"%s\" --dbfilename dump.rdb --save \"\" --appendonly no",
                server_exe,
                port,
                workdir);
        }

        if (!CreateProcessA(NULL, cmdline, NULL, NULL, TRUE, 0, NULL, NULL, &si, &proc->pi)) {
            printf("Failed to start server process. Error: %lu\n", GetLastError());
            CloseHandle(proc->log_handle);
            proc->log_handle = INVALID_HANDLE_VALUE;
            return VALKEY_TEST_ERR_PROCESS;
        }
        proc->running = 1;
    }
#else
    {
        char port_buf[32];
        pid_t child;
        int fd = open(log_path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
        if (fd < 0) {
            printf("Failed to create log file: %s\n", log_path);
            return VALKEY_TEST_ERR_IO;
        }
        snprintf(port_buf, sizeof(port_buf), "%d", port);

        child = fork();
        if (child < 0) {
            close(fd);
            printf("Failed to start server process.\n");
            return VALKEY_TEST_ERR_PROCESS;
        }
        if (child == 0) {
            dup2(fd, STDOUT_FILENO);
            dup2(fd, STDERR_FILENO);
            close(fd);
            if (maxclients_10k) {
                char *const args[] = {
                    (char *)server_exe,
                    (char *)"--bind",
                    (char *)"127.0.0.1",
                    (char *)"--port",
                    port_buf,
                    (char *)"--dir",
                    (char *)workdir,
                    (char *)"--maxclients",
                    (char *)"10000",
                    (char *)"--save",
                    (char *)"",
                    NULL};
                execv(server_exe, args);
            } else {
                char *const args[] = {
                    (char *)server_exe,
                    (char *)"--bind",
                    (char *)"127.0.0.1",
                    (char *)"--port",
                    port_buf,
                    (char *)"--dir",
                    (char *)workdir,
                    (char *)"--dbfilename",
                    (char *)"dump.rdb",
                    (char *)"--save",
                    (char *)"",
                    (char *)"--appendonly",
                    (char *)"no",
                    NULL};
                execv(server_exe, args);
            }
            _exit(127);
        }
        proc->pid = child;
        proc->log_fd = fd;
        proc->running = 1;
    }
#endif
    return VALKEY_TEST_OK;
}

/**
 * @brief Checks whether the background server process is still alive.
 *
 * @param[in,out] proc Server process state structure.
 * @return Non-zero if still running, 0 if exited.
 */
static int valkey_server_is_alive(valkey_server_proc_t *proc) {
    if (!proc->running) {
        return 0;
    }
#ifdef _WIN32
    {
        DWORD code = 0;
        if (GetExitCodeProcess(proc->pi.hProcess, &code) && code == STILL_ACTIVE) {
            return 1;
        }
    }
#else
    {
        int status = 0;
        pid_t res = waitpid(proc->pid, &status, WNOHANG);
        if (res == 0) {
            return 1;
        }
    }
#endif
    proc->running = 0;
    return 0;
}

/**
 * @brief Terminates or waits for a background valkey-server instance and closes handles.
 *
 * @param[in,out] proc Server process state structure.
 * @param[in] graceful_wait_ms Milliseconds to wait before forcing termination.
 */
static void valkey_stop_server(valkey_server_proc_t *proc, unsigned int graceful_wait_ms) {
#ifdef _WIN32
    if (proc->pi.hProcess != NULL) {
        if (graceful_wait_ms > 0) {
            WaitForSingleObject(proc->pi.hProcess, (DWORD)graceful_wait_ms);
        }
        TerminateProcess(proc->pi.hProcess, 0);
        WaitForSingleObject(proc->pi.hProcess, 3000);
        CloseHandle(proc->pi.hProcess);
        CloseHandle(proc->pi.hThread);
        proc->pi.hProcess = NULL;
        proc->pi.hThread = NULL;
    }
    if (proc->log_handle != NULL && proc->log_handle != INVALID_HANDLE_VALUE) {
        CloseHandle(proc->log_handle);
        proc->log_handle = INVALID_HANDLE_VALUE;
    }
#else
    if (proc->pid > 0) {
        unsigned int waited = 0;
        int status = 0;
        while (waited < graceful_wait_ms) {
            if (waitpid(proc->pid, &status, WNOHANG) == proc->pid) {
                proc->pid = 0;
                break;
            }
            valkey_sleep_ms(100);
            waited += 100;
        }
        if (proc->pid > 0) {
            kill(proc->pid, SIGTERM);
            valkey_sleep_ms(300);
            if (waitpid(proc->pid, &status, WNOHANG) == 0) {
                kill(proc->pid, SIGKILL);
                waitpid(proc->pid, &status, 0);
            }
            proc->pid = 0;
        }
    }
    if (proc->log_fd >= 0) {
        close(proc->log_fd);
        proc->log_fd = -1;
    }
#endif
    proc->running = 0;
}

/**
 * @brief Runs a synchronous command subprocess and captures combined stdout/stderr.
 *
 * @param[in] argv Null-terminated argument vector (`argv[0]` is the executable path).
 * @param[out] out_buf Buffer receiving null-terminated stdout/stderr text.
 * @param[in] out_cap Capacity of `out_buf` in bytes.
 * @param[out] out_exit_code Optional pointer receiving subprocess exit status.
 * @return VALKEY_TEST_OK on successful execution, or a typed error code if spawn failed.
 */
static valkey_test_error_t valkey_run_command(
    const char *const *argv,
    char *out_buf,
    size_t out_cap,
    int *out_exit_code) {
    if (out_buf != NULL && out_cap > 0) {
        out_buf[0] = '\0';
    }
#ifdef _WIN32
    {
        SECURITY_ATTRIBUTES sa;
        HANDLE read_pipe = NULL;
        HANDLE write_pipe = NULL;
        STARTUPINFOA si;
        PROCESS_INFORMATION pi;
        char cmdline[4096];
        size_t pos = 0;
        size_t i;
        DWORD exit_code = 1;
        size_t total = 0;

        cmdline[0] = '\0';
        for (i = 0; argv[i] != NULL; i++) {
            int written = snprintf(
                cmdline + pos,
                sizeof(cmdline) - pos,
                "%s\"%s\"",
                (i == 0) ? "" : " ",
                argv[i]);
            if (written < 0 || (size_t)written >= sizeof(cmdline) - pos) {
                return VALKEY_TEST_ERR_USAGE;
            }
            pos += (size_t)written;
        }

        memset(&sa, 0, sizeof(sa));
        sa.nLength = sizeof(sa);
        sa.bInheritHandle = TRUE;
        if (!CreatePipe(&read_pipe, &write_pipe, &sa, 0)) {
            return VALKEY_TEST_ERR_IO;
        }
        SetHandleInformation(read_pipe, HANDLE_FLAG_INHERIT, 0);

        memset(&si, 0, sizeof(si));
        si.cb = sizeof(si);
        si.dwFlags = STARTF_USESTDHANDLES;
        si.hStdOutput = write_pipe;
        si.hStdError = write_pipe;
        memset(&pi, 0, sizeof(pi));

        if (!CreateProcessA(NULL, cmdline, NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi)) {
            CloseHandle(read_pipe);
            CloseHandle(write_pipe);
            return VALKEY_TEST_ERR_PROCESS;
        }
        CloseHandle(write_pipe);

        for (;;) {
            char chunk[1024];
            DWORD nread = 0;
            BOOL ok = ReadFile(read_pipe, chunk, sizeof(chunk), &nread, NULL);
            if (!ok || nread == 0) {
                break;
            }
            if (out_buf != NULL && out_cap > 1 && total < out_cap - 1) {
                size_t copy_len = (size_t)nread;
                if (copy_len > out_cap - 1 - total) {
                    copy_len = out_cap - 1 - total;
                }
                memcpy(out_buf + total, chunk, copy_len);
                total += copy_len;
                out_buf[total] = '\0';
            }
        }
        CloseHandle(read_pipe);

        WaitForSingleObject(pi.hProcess, 15000);
        GetExitCodeProcess(pi.hProcess, &exit_code);
        CloseHandle(pi.hProcess);
        CloseHandle(pi.hThread);

        if (out_exit_code != NULL) {
            *out_exit_code = (int)exit_code;
        }
    }
#else
    {
        int pipefd[2];
        pid_t pid;
        int status = 0;
        size_t total = 0;

        if (pipe(pipefd) != 0) {
            return VALKEY_TEST_ERR_IO;
        }
        pid = fork();
        if (pid < 0) {
            close(pipefd[0]);
            close(pipefd[1]);
            return VALKEY_TEST_ERR_PROCESS;
        }
        if (pid == 0) {
            close(pipefd[0]);
            dup2(pipefd[1], STDOUT_FILENO);
            dup2(pipefd[1], STDERR_FILENO);
            close(pipefd[1]);
            execv(argv[0], (char *const *)(const void *)argv);
            _exit(127);
        }
        close(pipefd[1]);
        for (;;) {
            char chunk[1024];
            ssize_t nread = read(pipefd[0], chunk, sizeof(chunk));
            if (nread <= 0) {
                break;
            }
            if (out_buf != NULL && out_cap > 1 && total < out_cap - 1) {
                size_t copy_len = (size_t)nread;
                if (copy_len > out_cap - 1 - total) {
                    copy_len = out_cap - 1 - total;
                }
                memcpy(out_buf + total, chunk, copy_len);
                total += copy_len;
                out_buf[total] = '\0';
            }
        }
        close(pipefd[0]);
        waitpid(pid, &status, 0);
        if (out_exit_code != NULL) {
            *out_exit_code = WIFEXITED(status) ? WEXITSTATUS(status) : 1;
        }
    }
#endif
    return VALKEY_TEST_OK;
}

/**
 * @brief Reads an entire file into a newly heap-allocated null-terminated string.
 *
 * @param[in] path Path to file to read.
 * @param[out] out_text Receives newly allocated buffer (caller must `free`).
 * @return VALKEY_TEST_OK on success, or VALKEY_TEST_ERR_IO on failure.
 */
static valkey_test_error_t valkey_read_file(const char *path, char **out_text) {
    FILE *f = fopen(path, "rb");
    long fsize;
    char *buf;
    size_t nread;

    if (f == NULL) {
        return VALKEY_TEST_ERR_IO;
    }
    if (fseek(f, 0, SEEK_END) != 0) {
        fclose(f);
        return VALKEY_TEST_ERR_IO;
    }
    fsize = ftell(f);
    if (fsize < 0) {
        fclose(f);
        return VALKEY_TEST_ERR_IO;
    }
    if (fseek(f, 0, SEEK_SET) != 0) {
        fclose(f);
        return VALKEY_TEST_ERR_IO;
    }
    buf = (char *)malloc((size_t)fsize + 1U);
    if (buf == NULL) {
        fclose(f);
        return VALKEY_TEST_ERR_IO;
    }
    nread = fread(buf, 1U, (size_t)fsize, f);
    buf[nread] = '\0';
    fclose(f);
    *out_text = buf;
    return VALKEY_TEST_OK;
}

/**
 * @brief Polls `valkey-cli PING` until the server responds with `PONG` or times out.
 *
 * @param[in,out] proc Running server process handle.
 * @param[in] cli_exe Path to `valkey-cli` executable.
 * @param[in] port TCP port to ping.
 * @param[in] timeout_ms Maximum wait duration in milliseconds.
 * @return VALKEY_TEST_OK when ready, or a typed error code on crash/timeout.
 */
static valkey_test_error_t valkey_wait_for_ready(
    valkey_server_proc_t *proc,
    const char *cli_exe,
    int port,
    unsigned int timeout_ms) {
    char port_str[32];
    char out[1024];
    unsigned int elapsed = 0;

    snprintf(port_str, sizeof(port_str), "%d", port);
    while (elapsed < timeout_ms) {
        int rc = 1;
        const char *argv_ping[7];
        if (!valkey_server_is_alive(proc)) {
            printf("Server crashed on startup.\n");
            return VALKEY_TEST_ERR_PROCESS;
        }
        argv_ping[0] = cli_exe;
        argv_ping[1] = "-h";
        argv_ping[2] = "127.0.0.1";
        argv_ping[3] = "-p";
        argv_ping[4] = port_str;
        argv_ping[5] = "PING";
        argv_ping[6] = NULL;
        if (valkey_run_command(argv_ping, out, sizeof(out), &rc) == VALKEY_TEST_OK &&
            rc == 0 && strstr(out, "PONG") != NULL) {
            return VALKEY_TEST_OK;
        }
        valkey_sleep_ms(250);
        elapsed += 250;
    }
    return VALKEY_TEST_ERR_TIMEOUT;
}

/**
 * @brief Executes the Issue #1 regression check (--maxclients 10000, BGSAVE, accept burst).
 *
 * @param[in] server_exe Path to `valkey-server` executable.
 * @param[in] cli_exe Path to `valkey-cli` executable.
 * @return VALKEY_TEST_OK if all 4 bugs replicated, or VALKEY_TEST_ERR_BUG_NOT_REPRO when fixed.
 */
static valkey_test_error_t run_issue_1_regression(const char *server_exe, const char *cli_exe) {
    valkey_server_proc_t srv;
    valkey_test_error_t err;
    int port = 0;
    char workdir[256];
    char log_path[512];
    char port_str[32];
    char cli_out[1024];
    char *logs = NULL;
    int cli_rc = 0;
    int missing_bugs = 0;
    int i;
#ifdef _WIN32
    SOCKET sockets[10];
#else
    int sockets[10];
#endif
    struct sockaddr_in addr;

    snprintf(workdir, sizeof(workdir), "valkey_issue1_%u", valkey_current_pid());
    if (valkey_ensure_dir(workdir) != VALKEY_TEST_OK) {
        return VALKEY_TEST_ERR_IO;
    }
    snprintf(log_path, sizeof(log_path), "%s/server_test.log", workdir);

    err = valkey_find_free_port(valkey_current_pid() % 200U, &port);
    if (err != VALKEY_TEST_OK) {
        return err;
    }

    printf("Testing with server: %s (port %d)\n", server_exe, port);
    err = valkey_start_server(&srv, server_exe, port, workdir, log_path, 1);
    if (err != VALKEY_TEST_OK) {
        return err;
    }

    err = valkey_wait_for_ready(&srv, cli_exe, port, 10000);
    if (err != VALKEY_TEST_OK) {
        valkey_stop_server(&srv, 0);
        if (valkey_read_file(log_path, &logs) == VALKEY_TEST_OK) {
            printf("--- SERVER LOGS ---\n%s\n-------------------\n", logs);
            free(logs);
        }
        return err;
    }

    printf("Sending BGSAVE...\n");
    snprintf(port_str, sizeof(port_str), "%d", port);
    {
        const char *argv_bgsave[7];
        argv_bgsave[0] = cli_exe;
        argv_bgsave[1] = "-h";
        argv_bgsave[2] = "127.0.0.1";
        argv_bgsave[3] = "-p";
        argv_bgsave[4] = port_str;
        argv_bgsave[5] = "BGSAVE";
        argv_bgsave[6] = NULL;
        valkey_run_command(argv_bgsave, cli_out, sizeof(cli_out), &cli_rc);
    }
    valkey_sleep_ms(1500);

    printf("Connecting 10 sockets to trigger accept queue...\n");
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons((unsigned short)port);
    addr.sin_addr.s_addr = htonl(0x7f000001UL);

    for (i = 0; i < 10; i++) {
        sockets[i] = socket(AF_INET, SOCK_STREAM, 0);
        connect(sockets[i], (struct sockaddr *)&addr, (int)sizeof(addr));
    }
    valkey_sleep_ms(500);

    for (i = 0; i < 10; i++) {
#ifdef _WIN32
        if (sockets[i] != INVALID_SOCKET) {
            closesocket(sockets[i]);
        }
#else
        if (sockets[i] >= 0) {
            close(sockets[i]);
        }
#endif
    }

    {
        const char *argv_stop[8];
        argv_stop[0] = cli_exe;
        argv_stop[1] = "-h";
        argv_stop[2] = "127.0.0.1";
        argv_stop[3] = "-p";
        argv_stop[4] = port_str;
        argv_stop[5] = "SHUTDOWN";
        argv_stop[6] = "NOSAVE";
        argv_stop[7] = NULL;
        valkey_run_command(argv_stop, cli_out, sizeof(cli_out), &cli_rc);
    }
    valkey_stop_server(&srv, 2000);

    if (valkey_read_file(log_path, &logs) != VALKEY_TEST_OK) {
        printf("Failed to open %s for reading.\n", log_path);
        return VALKEY_TEST_ERR_IO;
    }

    printf("--- SERVER LOGS ---\n%s\n-------------------\n", logs);

    if (strstr(logs, "32 bit instance detected") == NULL) {
        printf(" - Expected '32 bit instance detected' but it was not found.\n");
        missing_bugs++;
    }
    if (strstr(logs, "Server can't set maximum open files") == NULL) {
        printf(" - Expected 'Server can't set maximum open files' error but it was not found.\n");
        missing_bugs++;
    }
    if (strstr(logs, "Background saving error") == NULL &&
        strstr(logs, "CHILD EXIT CODE: 0x1") == NULL) {
        printf(" - Expected BGSAVE error/crash but it was not found.\n");
        missing_bugs++;
    }
    if (strstr(logs, "Accepting client connection: Resource temporarily unavailable") == NULL &&
        strstr(logs, "Accepting client connection") == NULL) {
        printf(" - Expected spurious 'Accepting client connection' log but it was not found.\n");
        missing_bugs++;
    }

    free(logs);

    if (missing_bugs == 0) {
        printf("All bugs successfully replicated!\n");
        return VALKEY_TEST_OK;
    }
    printf("Failed to replicate some bugs.\n");
    return VALKEY_TEST_ERR_BUG_NOT_REPRO;
}

/**
 * @brief Executes end-to-end functional tests across server, CLI, Lua, RDB, and benchmark.
 *
 * @param[in] server_exe Path to `valkey-server` executable.
 * @param[in] cli_exe Path to `valkey-cli` executable.
 * @param[in] bench_exe Path to `valkey-benchmark` executable.
 * @param[in] check_rdb_exe Path to `valkey-check-rdb` executable.
 * @param[in] check_aof_exe Path to `valkey-check-aof` executable.
 * @return VALKEY_TEST_OK when every functional check passes, or a typed error code.
 */
static valkey_test_error_t run_functional_suite(
    const char *server_exe,
    const char *cli_exe,
    const char *bench_exe,
    const char *check_rdb_exe,
    const char *check_aof_exe) {
    valkey_server_proc_t srv;
    valkey_test_error_t err;
    int port = 0;
    int reload_port = 0;
    int exit_code = 0;
    char workdir[256];
    char log_path[512];
    char rdb_path[512];
    char port_str[32];
    char *out = (char *)malloc(VALKEY_TEST_MAX_OUTPUT);

    if (out == NULL) {
        return VALKEY_TEST_ERR_IO;
    }

    snprintf(workdir, sizeof(workdir), "valkey_func_%u", valkey_current_pid());
    if (valkey_ensure_dir(workdir) != VALKEY_TEST_OK) {
        free(out);
        return VALKEY_TEST_ERR_IO;
    }
    snprintf(log_path, sizeof(log_path), "%s/functional_server.log", workdir);
    snprintf(rdb_path, sizeof(rdb_path), "%s/dump.rdb", workdir);
    remove(rdb_path);

    err = valkey_find_free_port(300U + (valkey_current_pid() % 200U), &port);
    if (err != VALKEY_TEST_OK) {
        free(out);
        return err;
    }
    snprintf(port_str, sizeof(port_str), "%d", port);

    err = valkey_start_server(&srv, server_exe, port, workdir, log_path, 0);
    if (err != VALKEY_TEST_OK) {
        free(out);
        return err;
    }

    err = valkey_wait_for_ready(&srv, cli_exe, port, 15000);
    if (err != VALKEY_TEST_OK) {
        char *logs = NULL;
        valkey_stop_server(&srv, 0);
        if (valkey_read_file(log_path, &logs) == VALKEY_TEST_OK) {
            printf("Startup failure logs:\n%s\n", logs);
            free(logs);
        }
        free(out);
        return err;
    }

    /* 1. SET / GET */
    {
        const char *argv_set[] = {
            cli_exe, "-h", "127.0.0.1", "-p", port_str, "SET", "oot_key", "valkey_win_ok", NULL};
        const char *argv_get[] = {
            cli_exe, "-h", "127.0.0.1", "-p", port_str, "GET", "oot_key", NULL};
        if (valkey_run_command(argv_set, out, VALKEY_TEST_MAX_OUTPUT, &exit_code) != VALKEY_TEST_OK ||
            exit_code != 0 || strstr(out, "OK") == NULL) {
            printf("SET failed (%d): %s\n", exit_code, out);
            valkey_stop_server(&srv, 0);
            free(out);
            return VALKEY_TEST_ERR_ASSERTION;
        }
        if (valkey_run_command(argv_get, out, VALKEY_TEST_MAX_OUTPUT, &exit_code) != VALKEY_TEST_OK ||
            exit_code != 0 || strstr(out, "valkey_win_ok") == NULL) {
            printf("GET failed (%d): %s\n", exit_code, out);
            valkey_stop_server(&srv, 0);
            free(out);
            return VALKEY_TEST_ERR_ASSERTION;
        }
    }

    /* 2. ZADD / ZRANGE */
    {
        const char *argv_zadd[] = {
            cli_exe, "-h", "127.0.0.1", "-p", port_str,
            "ZADD", "oot_zset", "10", "member_a", "20", "member_b", NULL};
        const char *argv_zrange[] = {
            cli_exe, "-h", "127.0.0.1", "-p", port_str,
            "ZRANGE", "oot_zset", "0", "-1", NULL};
        if (valkey_run_command(argv_zadd, out, VALKEY_TEST_MAX_OUTPUT, &exit_code) != VALKEY_TEST_OK ||
            exit_code != 0 || strstr(out, "2") == NULL) {
            printf("ZADD failed (%d): %s\n", exit_code, out);
            valkey_stop_server(&srv, 0);
            free(out);
            return VALKEY_TEST_ERR_ASSERTION;
        }
        if (valkey_run_command(argv_zrange, out, VALKEY_TEST_MAX_OUTPUT, &exit_code) != VALKEY_TEST_OK ||
            exit_code != 0 || strstr(out, "member_a") == NULL || strstr(out, "member_b") == NULL) {
            printf("ZRANGE failed (%d): %s\n", exit_code, out);
            valkey_stop_server(&srv, 0);
            free(out);
            return VALKEY_TEST_ERR_ASSERTION;
        }
    }

    /* 3. Lua EVAL */
    {
        const char *argv_eval[] = {
            cli_exe, "-h", "127.0.0.1", "-p", port_str,
            "EVAL",
            "redis.call('SET', KEYS[1], ARGV[1]); return redis.call('GET', KEYS[1])",
            "1",
            "oot_lua_key",
            "lua_eval_verified",
            NULL};
        if (valkey_run_command(argv_eval, out, VALKEY_TEST_MAX_OUTPUT, &exit_code) != VALKEY_TEST_OK ||
            exit_code != 0 || strstr(out, "lua_eval_verified") == NULL) {
            printf("Lua EVAL failed (%d): %s\n", exit_code, out);
            valkey_stop_server(&srv, 0);
            free(out);
            return VALKEY_TEST_ERR_ASSERTION;
        }
    }

    /* 4. valkey-benchmark smoke run */
    {
        const char *argv_bench[] = {
            bench_exe, "-h", "127.0.0.1", "-p", port_str,
            "-n", "40", "-c", "4", "-t", "ping,set,get", "-q", NULL};
        if (valkey_run_command(argv_bench, out, VALKEY_TEST_MAX_OUTPUT, &exit_code) != VALKEY_TEST_OK ||
            exit_code != 0 || strstr(out, "GET") == NULL) {
            printf("valkey-benchmark failed (%d): %s\n", exit_code, out);
            valkey_stop_server(&srv, 0);
            free(out);
            return VALKEY_TEST_ERR_ASSERTION;
        }
    }

    /* 5. RDB SAVE + clean shutdown */
    {
        const char *argv_save[] = {
            cli_exe, "-h", "127.0.0.1", "-p", port_str, "SAVE", NULL};
        const char *argv_shutdown[] = {
            cli_exe, "-h", "127.0.0.1", "-p", port_str, "SHUTDOWN", "NOSAVE", NULL};
        if (valkey_run_command(argv_save, out, VALKEY_TEST_MAX_OUTPUT, &exit_code) != VALKEY_TEST_OK ||
            exit_code != 0 || strstr(out, "OK") == NULL) {
            printf("SAVE failed (%d): %s\n", exit_code, out);
            valkey_stop_server(&srv, 0);
            free(out);
            return VALKEY_TEST_ERR_ASSERTION;
        }
        valkey_run_command(argv_shutdown, out, VALKEY_TEST_MAX_OUTPUT, &exit_code);
        valkey_stop_server(&srv, 3000);
    }

    /* 6. Verify dump.rdb via valkey-check-rdb and check valkey-check-aof invocation */
    {
        const char *argv_chk_rdb[] = {check_rdb_exe, rdb_path, NULL};
        const char *argv_chk_aof[] = {check_aof_exe, NULL};
        if (valkey_run_command(argv_chk_rdb, out, VALKEY_TEST_MAX_OUTPUT, &exit_code) != VALKEY_TEST_OK ||
            exit_code != 0) {
            printf("valkey-check-rdb failed (%d): %s\n", exit_code, out);
            free(out);
            return VALKEY_TEST_ERR_ASSERTION;
        }
        if (valkey_run_command(argv_chk_aof, out, VALKEY_TEST_MAX_OUTPUT, &exit_code) != VALKEY_TEST_OK ||
            strstr(out, "Usage:") == NULL) {
            printf("valkey-check-aof usage check failed (%d): %s\n", exit_code, out);
            free(out);
            return VALKEY_TEST_ERR_ASSERTION;
        }
    }

    /* 7. Restart server and verify RDB reload persisted SET, ZADD, and Lua keys */
    err = valkey_find_free_port(600U + (valkey_current_pid() % 200U), &reload_port);
    if (err != VALKEY_TEST_OK) {
        free(out);
        return err;
    }
    snprintf(port_str, sizeof(port_str), "%d", reload_port);
    snprintf(log_path, sizeof(log_path), "%s/reload_server.log", workdir);

    err = valkey_start_server(&srv, server_exe, reload_port, workdir, log_path, 0);
    if (err != VALKEY_TEST_OK) {
        free(out);
        return err;
    }
    err = valkey_wait_for_ready(&srv, cli_exe, reload_port, 15000);
    if (err != VALKEY_TEST_OK) {
        valkey_stop_server(&srv, 0);
        free(out);
        return err;
    }

    {
        const char *argv_get1[] = {
            cli_exe, "-h", "127.0.0.1", "-p", port_str, "GET", "oot_key", NULL};
        const char *argv_get2[] = {
            cli_exe, "-h", "127.0.0.1", "-p", port_str, "GET", "oot_lua_key", NULL};
        const char *argv_zrange[] = {
            cli_exe, "-h", "127.0.0.1", "-p", port_str, "ZRANGE", "oot_zset", "0", "-1", NULL};
        const char *argv_shutdown[] = {
            cli_exe, "-h", "127.0.0.1", "-p", port_str, "SHUTDOWN", "NOSAVE", NULL};

        if (valkey_run_command(argv_get1, out, VALKEY_TEST_MAX_OUTPUT, &exit_code) != VALKEY_TEST_OK ||
            exit_code != 0 || strstr(out, "valkey_win_ok") == NULL) {
            printf("Reloaded GET oot_key failed (%d): %s\n", exit_code, out);
            valkey_stop_server(&srv, 0);
            free(out);
            return VALKEY_TEST_ERR_ASSERTION;
        }
        if (valkey_run_command(argv_get2, out, VALKEY_TEST_MAX_OUTPUT, &exit_code) != VALKEY_TEST_OK ||
            exit_code != 0 || strstr(out, "lua_eval_verified") == NULL) {
            printf("Reloaded GET oot_lua_key failed (%d): %s\n", exit_code, out);
            valkey_stop_server(&srv, 0);
            free(out);
            return VALKEY_TEST_ERR_ASSERTION;
        }
        if (valkey_run_command(argv_zrange, out, VALKEY_TEST_MAX_OUTPUT, &exit_code) != VALKEY_TEST_OK ||
            exit_code != 0 || strstr(out, "member_a") == NULL || strstr(out, "member_b") == NULL) {
            printf("Reloaded ZRANGE failed (%d): %s\n", exit_code, out);
            valkey_stop_server(&srv, 0);
            free(out);
            return VALKEY_TEST_ERR_ASSERTION;
        }

        valkey_run_command(argv_shutdown, out, VALKEY_TEST_MAX_OUTPUT, &exit_code);
        valkey_stop_server(&srv, 3000);
    }

    free(out);
    printf("All Valkey functional E2E tests passed!\n");
    return VALKEY_TEST_OK;
}

/**
 * @brief Entry point for Issue #1 regression and functional Valkey test modes.
 *
 * @param[in] argc Argument count.
 * @param[in] argv Argument vector.
 * @return Process exit code corresponding to `valkey_test_error_t`.
 */
int main(int argc, char *argv[]) {
    valkey_test_error_t rc;

    if (argc >= 2 && strcmp(argv[1], "--functional") == 0) {
        if (argc < 7) {
            printf(
                "Usage: test_issue_1 --functional <server_exe> <cli_exe> "
                "<benchmark_exe> <check_rdb_exe> <check_aof_exe>\n");
            return (int)VALKEY_TEST_ERR_USAGE;
        }
        rc = valkey_sockets_init();
        if (rc != VALKEY_TEST_OK) {
            return (int)rc;
        }
        rc = run_functional_suite(argv[2], argv[3], argv[4], argv[5], argv[6]);
        valkey_sockets_cleanup();
        return (int)rc;
    }

    if (argc < 3) {
        printf("Usage: test_issue_1 <server_exe> <cli_exe>\n");
        return (int)VALKEY_TEST_ERR_USAGE;
    }

    rc = valkey_sockets_init();
    if (rc != VALKEY_TEST_OK) {
        return (int)rc;
    }
    rc = run_issue_1_regression(argv[1], argv[2]);
    valkey_sockets_cleanup();
    return (int)rc;
}
