// The portable GUI starts the bundled interpreter, never PATH or a system shell.
#define UNICODE
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

static WCHAR root[32768], python[32768], args[32768];
static STARTUPINFOW si;
static PROCESS_INFORMATION child;

int WINAPI WinMain(HINSTANCE instance, HINSTANCE previous, LPSTR cmd, int show) {
    DWORD n = GetModuleFileNameW(NULL, root, 32768);
    if (!n || n > 32000) goto fail;
    while (n && root[n-1] != L'\\') --n;
    if (!n) goto fail;
    root[n] = 0;
    lstrcpyW(python, root);
    lstrcatW(python, L"runtime\\python.exe");
    lstrcpyW(args, L"\"runtime\\python.exe\" -X utf8 -B \"");
    lstrcatW(args, root);
    lstrcatW(args, L"desktop.py\"");
    lstrcatW(root, L"desktop.py");
    if (GetFileAttributesW(root) == INVALID_FILE_ATTRIBUTES) goto fail;
    root[n] = 0;
    si.cb = sizeof(si);
    if (!CreateProcessW(python, args, NULL, NULL, FALSE, CREATE_NO_WINDOW,
                        NULL, root, &si, &child)) goto fail;
    CloseHandle(child.hThread);
    CloseHandle(child.hProcess);
    ExitProcess(0);
fail:
    MessageBoxW(NULL, L"请先完整解压 Windows 免安装版，确认同目录包含 desktop.py 和 runtime。", L"微课制作台", MB_ICONERROR);
    ExitProcess(1);
}
