// Abre o FlowFPV no Mac. É o executável principal do .app: assim o macOS enxerga o processo como
// "FlowFPV" (Acessibilidade, Automação, Monitor de Atividade), e não como "python3.12".
// Faz o que o roteiro de shell fazia (atalhos das ferramentas, registro de erros) e liga o Python embutido.
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <fcntl.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define T (PATH_MAX * 2)

int main(int argc, char **argv) {
    char cru[PATH_MAX], exe[PATH_MAX], rec[PATH_MAX], a[T], b[T];
    uint32_t n = sizeof cru;
    if (_NSGetExecutablePath(cru, &n) != 0 || !realpath(cru, exe)) return 70;
    snprintf(a, T, "%s/../../Resources", exe);            // …/Contents/MacOS/FlowFPV → …/Contents/Resources
    if (!realpath(a, rec)) return 70;

    const char *casa = getenv("HOME");
    if (casa) {
        static const char *ferramentas[] = {"ffmpeg", "ffprobe", "mp4_merge", "corgpu", "estabgpu"};
        snprintf(a, T, "%s/Library/Application Support/GyroflowAuto", casa); mkdir(a, 0755);
        // a cópia de teste ("FlowFPV Teste", com o arquivo app3/TESTE) usa atalhos só dela: não mexe nos do app normal
        snprintf(a, T, "%s/app3/TESTE", rec);
        const char *pasta = access(a, F_OK) == 0 ? "bin_teste" : "bin";
        snprintf(a, T, "%s/Library/Application Support/GyroflowAuto/%s", casa, pasta); mkdir(a, 0755);
        for (int i = 0; i < (int)(sizeof ferramentas / sizeof *ferramentas); i++) {
            snprintf(a, T, "%s/bin/%s", rec, ferramentas[i]);
            if (access(a, F_OK) != 0) continue;
            snprintf(b, T, "%s/Library/Application Support/GyroflowAuto/%s/%s", casa, pasta, ferramentas[i]);
            unlink(b);
            symlink(a, b);
        }
        snprintf(a, T, "%s/Library/Logs", casa); mkdir(a, 0755);
        snprintf(a, T, "%s/Library/Logs/GyroflowAuto3.err", casa);
        int reg = open(a, O_WRONLY | O_CREAT | O_APPEND, 0644);
        if (reg >= 0) { dup2(reg, 2); close(reg); }
    }

    PyConfig c;
    PyConfig_InitPythonConfig(&c);
    c.buffered_stdio = 0;
    PyStatus s;
    snprintf(a, T, "%s/python", rec);
    s = PyConfig_SetBytesString(&c, &c.home, a);
    if (PyStatus_Exception(s)) Py_ExitStatusException(s);
    snprintf(a, T, "%s/python/bin/python3.12", rec);       // quem pedir sys.executable recebe um Python de verdade
    s = PyConfig_SetBytesString(&c, &c.executable, a);
    if (PyStatus_Exception(s)) Py_ExitStatusException(s);

    char **args = calloc((size_t)argc + 2, sizeof *args);
    if (!args) return 70;
    snprintf(b, T, "%s/app3/app.py", rec);
    int k = 0;
    args[k++] = exe;
    args[k++] = b;
    for (int i = 1; i < argc; i++)
        if (strncmp(argv[i], "-psn_", 5) != 0) args[k++] = argv[i];
    s = PyConfig_SetBytesArgv(&c, k, args);
    if (PyStatus_Exception(s)) Py_ExitStatusException(s);
    s = Py_InitializeFromConfig(&c);
    if (PyStatus_Exception(s)) Py_ExitStatusException(s);
    PyConfig_Clear(&c);
    return Py_RunMain();
}
