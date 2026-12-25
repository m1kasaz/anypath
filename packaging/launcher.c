/*
 * Native macOS Mach-O launcher for AnyPath.app.
 * Embeds CPython (libpython) directly inside the AnyPath process so macOS TCC
 * (Accessibility / Automation), Activity Monitor, and LaunchAgents identify the
 * running process natively as AnyPath.app with zero terminal window or Dock icon.
 *
 * Build modes:
 *   1. Dev mode (build_app.sh): defines ANYPATH_PROJECT_DIR / PYTHON_HOME / SITE_PACKAGES
 *      so editing files in macos/ takes effect immediately on app restart.
 *   2. Standalone mode (build_dmg.sh): defines ANYPATH_STANDALONE=1 and resolves
 *      Contents/Resources/{app,python,site-packages} dynamically relative to the
 *      executable so AnyPath.app is 100% portable and relocatable across Macs.
 */

#define PY_SSIZE_T_CLEAN
#include <Python.h>

#include <fcntl.h>
#include <libgen.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#ifndef ANYPATH_STANDALONE
#ifndef ANYPATH_PROJECT_DIR
#error "ANYPATH_PROJECT_DIR must be defined when ANYPATH_STANDALONE is not set"
#endif
#ifndef ANYPATH_PYTHON_HOME
#error "ANYPATH_PYTHON_HOME must be defined when ANYPATH_STANDALONE is not set"
#endif
#ifndef ANYPATH_SITE_PACKAGES
#error "ANYPATH_SITE_PACKAGES must be defined when ANYPATH_STANDALONE is not set"
#endif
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

static int resolve_runtime_paths(
    char *app_dir, size_t app_sz,
    char *py_home, size_t py_sz,
    char *site_pkgs, size_t site_sz
) {
#ifdef ANYPATH_STANDALONE
    char raw_exec[PATH_MAX];
    uint32_t buf_sz = sizeof(raw_exec);
    if (_NSGetExecutablePath(raw_exec, &buf_sz) != 0) {
        fprintf(stderr, "AnyPath: _NSGetExecutablePath failed\n");
        return -1;
    }
    char real_exec[PATH_MAX];
    if (realpath(raw_exec, real_exec) == NULL) {
        strncpy(real_exec, raw_exec, sizeof(real_exec) - 1);
        real_exec[sizeof(real_exec) - 1] = '\0';
    }
    /* <Bundle>/Contents/MacOS/AnyPath -> <Bundle>/Contents */
    char macos_dir[PATH_MAX];
    strncpy(macos_dir, real_exec, sizeof(macos_dir) - 1);
    macos_dir[sizeof(macos_dir) - 1] = '\0';
    char *dir1 = dirname(macos_dir);

    char contents_dir[PATH_MAX];
    strncpy(contents_dir, dir1, sizeof(contents_dir) - 1);
    contents_dir[sizeof(contents_dir) - 1] = '\0';
    char *contents = dirname(contents_dir);

    snprintf(app_dir, app_sz, "%s/Resources/app", contents);
    snprintf(py_home, py_sz, "%s/Resources/python", contents);
    snprintf(site_pkgs, site_sz, "%s/Resources/site-packages", contents);
    return 0;
#else
    snprintf(app_dir, app_sz, "%s", ANYPATH_PROJECT_DIR);
    snprintf(py_home, py_sz, "%s", ANYPATH_PYTHON_HOME);
    snprintf(site_pkgs, site_sz, "%s", ANYPATH_SITE_PACKAGES);
    return 0;
#endif
}

int main(int argc, char *argv[]) {
    int self_test = (argc > 1 && strcmp(argv[1], "--self-test") == 0);
    int lock_fd = -1;

    if (!self_test) {
        lock_fd = acquire_single_instance_lock();
        if (lock_fd == -2) {
            /* Another AnyPath instance is already running. */
            return 0;
        }
        redirect_logs_if_detached();
    }

    char app_dir[PATH_MAX];
    char py_home[PATH_MAX];
    char site_pkgs[PATH_MAX];
    if (resolve_runtime_paths(
            app_dir, sizeof(app_dir),
            py_home, sizeof(py_home),
            site_pkgs, sizeof(site_pkgs)) != 0) {
        return 1;
    }

    if (chdir(app_dir) != 0) {
        fprintf(stderr, "AnyPath: failed to chdir to %s\n", app_dir);
    }

    char pythonpath[PATH_MAX * 2 + 16];
    snprintf(pythonpath, sizeof(pythonpath), "%s:%s", app_dir, site_pkgs);
    setenv("PYTHONPATH", pythonpath, 1);
    setenv("PYTHONHOME", py_home, 1);
    setenv("PYTHONUNBUFFERED", "1", 1);
#ifdef ANYPATH_STANDALONE
    /* Never write __pycache__ into a signed read-only .app bundle */
    setenv("PYTHONDONTWRITEBYTECODE", "1", 1);
#endif

    PyStatus status;
    PyConfig config;
    PyConfig_InitPythonConfig(&config);
    config.parse_argv = 1;

    if (self_test) {
        char *py_argv[] = {
            argc > 0 ? argv[0] : "AnyPath",
            "-c",
            "import sys, rumps, AppKit, Quartz, ApplicationServices, "
            "macos.app, macos.hotkey, macos.path_resolver, macos.updater, macos.vault_store, macos.vault_web, macos.web_injector; "
            "print('ANYPATH_BUNDLE_OK', sys.prefix)"
        };
        status = PyConfig_SetBytesArgv(&config, 3, py_argv);
    } else {
        char *py_argv[] = {
            argc > 0 ? argv[0] : "AnyPath",
            "-m",
            "macos.app"
        };
        status = PyConfig_SetBytesArgv(&config, 3, py_argv);
    }

    if (PyStatus_Exception(status)) {
        PyConfig_Clear(&config);
        Py_ExitStatusException(status);
    }

    status = Py_InitializeFromConfig(&config);
    if (PyStatus_Exception(status)) {
        PyConfig_Clear(&config);
        Py_ExitStatusException(status);
    }

    int rc = Py_RunMain();
    if (lock_fd >= 0) {
        flock(lock_fd, LOCK_UN);
        close(lock_fd);
    }
    return rc;
}
