/* The program inside "Home Drive.app". It loads the Python that ships in the app and runs
 * desktop/app.py in this same process, so the Dock and menu bar show the app, not Python. */
#include <dlfcn.h>
#include <libgen.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(void) {
    char raw[PATH_MAX], exe[PATH_MAX], res[PATH_MAX], path[PATH_MAX + 64];
    uint32_t size = sizeof raw;
    if (_NSGetExecutablePath(raw, &size) != 0 || !realpath(raw, exe)) return 1;

    /* .../Contents/MacOS/Home Drive  ->  .../Contents/Resources */
    char *slash = strrchr(exe, '/');
    if (!slash) return 1;
    *slash = 0;
    slash = strrchr(exe, '/');
    if (!slash) return 1;
    *slash = 0;
    if (snprintf(res, sizeof res, "%s/Resources", exe) >= (int)sizeof res) return 1;

#define PUT(name, tail) (snprintf(path, sizeof path, "%s" tail, res), setenv(name, path, 1))
    PUT("PYTHONHOME", "/python");
    PUT("PYTHONEXECUTABLE", "/python/bin/python3.13");
    PUT("DRIVE_PYTHON", "/python/bin/python3.13");
    PUT("TCL_LIBRARY", "/python/lib/tcl9.0");
    PUT("TK_LIBRARY", "/python/lib/tk9.0");
    setenv("PYTHONNOUSERSITE", "1", 1);
    setenv("PYTHONDONTWRITEBYTECODE", "1", 1); /* writing into a signed app breaks it */
    unsetenv("PYTHONPATH");
    unsetenv("PYTHONSTARTUP");

    snprintf(path, sizeof path, "%s/python/lib/libpython3.13.dylib", res);
    void *lib = dlopen(path, RTLD_NOW | RTLD_GLOBAL);
    int (*run)(int, char **) = lib ? (int (*)(int, char **))dlsym(lib, "Py_BytesMain") : NULL;
    if (!run) {
        fprintf(stderr, "Python could not be loaded: %s\n", dlerror());
        return 1;
    }
    char script[PATH_MAX + 64];
    snprintf(script, sizeof script, "%s/app/desktop/app.py", res);
    char *args[] = {path, script, NULL};
    snprintf(path, sizeof path, "%s/python/bin/python3.13", res);
    return run(2, args);
}
