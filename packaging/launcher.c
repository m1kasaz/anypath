/*
 * Native macOS Mach-O launcher for AnyPath.app.
 * Embeds CPython (libpython) directly inside the AnyPath process so macOS TCC
 * (Accessibility / Automation), Activity Monitor, and LaunchAgents identify the
 * running process natively as AnyPath.app with zero terminal window or Dock icon.
 */

#define PY_SSIZE_T_CLEAN
#include <Python.h>

#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#ifndef ANYPATH_PROJECT_DIR
#error "ANYPATH_PROJECT_DIR must be defined at compile time"
#endif

#ifndef ANYPATH_PYTHON_HOME
#error "ANYPATH_PYTHON_HOME must be defined at compile time"
#endif

#ifndef ANYPATH_SITE_PACKAGES
#error "ANYPATH_SITE_PACKAGES must be defined at compile time"
#endif

static int acquire_single_instance_lock(void) {
    int fd = open("/tmp/com.m1kasaz.anypath.lock", O_CREAT | O_RDWR, 0600);
    if (fd < 0) {
        return -1;
    }
    if (flock(fd, LOCK_EX | LOCK_NB) != 0) {
        close(fd);
        return -2;
    }
    return fd;
}

static void redirect_logs_if_detached(void) {
    if (isatty(STDOUT_FILENO)) {
        return;
    }
    const char *home = getenv("HOME");
    if (!home) {
        return;
    }
    char log_dir[1024];
    char log_path[1024];
    snprintf(log_dir, sizeof(log_dir), "%s/Library/Logs", home);
    mkdir(log_dir, 0755);
    snprintf(log_path, sizeof(log_path), "%s/AnyPath.log", log_dir);

    int log_fd = open(log_path, O_CREAT | O_WRONLY | O_APPEND, 0644);
    if (log_fd >= 0) {
        dup2(log_fd, STDOUT_FILENO);
        dup2(log_fd, STDERR_FILENO);
        close(log_fd);
    }
}

int main(int argc, char *argv[]) {
    int lock_fd = acquire_single_instance_lock();
    if (lock_fd == -2) {
        /* Another AnyPath instance is already running. */
        return 0;
    }

    redirect_logs_if_detached();
    if (chdir(ANYPATH_PROJECT_DIR) != 0) {
        fprintf(stderr, "AnyPath: failed to chdir to %s\n", ANYPATH_PROJECT_DIR);
    }

    char pythonpath[4096];
    snprintf(
        pythonpath,
        sizeof(pythonpath),
        "%s:%s",
        ANYPATH_PROJECT_DIR,
        ANYPATH_SITE_PACKAGES
    );
    setenv("PYTHONPATH", pythonpath, 1);
    setenv("PYTHONHOME", ANYPATH_PYTHON_HOME, 1);
    setenv("PYTHONUNBUFFERED", "1", 1);

    PyStatus status;
    PyConfig config;
    PyConfig_InitPythonConfig(&config);
    config.parse_argv = 1;

    char *py_argv[] = {
        argc > 0 ? argv[0] : "AnyPath",
        "-m",
        "macos.app"
    };
    status = PyConfig_SetBytesArgv(&config, 3, py_argv);
    if (PyStatus_Exception(status)) {
        PyConfig_Clear(&config);
        Py_ExitStatusException(status);
    }

    status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) {
        Py_ExitStatusException(status);
    }

    int rc = Py_RunMain();
    if (lock_fd >= 0) {
        flock(lock_fd, LOCK_UN);
        close(lock_fd);
    }
    return rc;
}
