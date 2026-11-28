#ifndef TL_PERF_TRACE_H
#define TL_PERF_TRACE_H
#include <windows.h>
#include <stdio.h>

/* Opt-in diagnostic. Only fixed event names and monotonic ticks are recorded. */
static inline BOOL perf_enabled(void)
{
    return GetEnvironmentVariableW(L"TUBELIVIANO_TRACE", NULL, 0) > 1;
}
static inline void perf_mark(const char *event)
{
    WCHAR path[MAX_PATH];
    char row[128];
    DWORD size, written, stamp = GetTickCount();
    size = GetEnvironmentVariableW(L"TUBELIVIANO_TRACE", path, MAX_PATH);
    if (!size || size >= MAX_PATH) return;
    HANDLE file = CreateFileW(path, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE,
                              NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE) return;
    int n = _snprintf(row, sizeof(row), "%lu\t%lu\t%s\r\n", (unsigned long)stamp,
                      (unsigned long)GetCurrentProcessId(), event);
    if (n > 0 && n < (int)sizeof(row)) WriteFile(file, row, n, &written, NULL);
    CloseHandle(file);
}
#endif
