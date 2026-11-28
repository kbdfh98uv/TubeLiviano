#include "engine.h"
#include <winhttp.h>
#include <stdlib.h>
#include <string.h>

#define SEARCH_BYTES (128 * 1024)
typedef struct {
    HANDLE ready, closed;
    DWORD status, bytes;
} Transfer;

static void CALLBACK notification(HINTERNET h, DWORD_PTR context, DWORD status,
                                  void *data, DWORD length)
{
    Transfer *t = (Transfer *)context;
    (void)h; (void)data;
    if (!t) return;
    if (status == WINHTTP_CALLBACK_STATUS_HANDLE_CLOSING) {
        SetEvent(t->closed);
    } else if (status == WINHTTP_CALLBACK_STATUS_SENDREQUEST_COMPLETE ||
               status == WINHTTP_CALLBACK_STATUS_HEADERS_AVAILABLE ||
               status == WINHTTP_CALLBACK_STATUS_READ_COMPLETE ||
               status == WINHTTP_CALLBACK_STATUS_REQUEST_ERROR) {
        t->bytes = length;
        t->status = status;
        SetEvent(t->ready);
    }
}

static BOOL completed(Transfer *t, DWORD expected, HANDLE cancel, DWORD start, DWORD timeout)
{
    HANDLE events[2] = {cancel, t->ready};
    DWORD elapsed = GetTickCount() - start;
    return elapsed < timeout &&
        WaitForMultipleObjects(2, events, FALSE, timeout - elapsed) == WAIT_OBJECT_0 + 1 &&
        t->status == expected;
}

/* The worker owns all handles. On cancellation close the request and retain its
 * buffers until the final callback, including any outstanding asynchronous read. */
BOOL bridge_search(const WCHAR *url, HANDLE cancel, DWORD timeout, int limit,
                   EngineResult *results, int *count, WCHAR *error, size_t cap)
{
    HINTERNET session = NULL, connection = NULL, request = NULL;
    Transfer t = {0};
    DWORD_PTR context = (DWORD_PTR)&t;
    URL_COMPONENTS u = {0};
    WCHAR hostname[256];
    DWORD start = GetTickCount(), used = 0, code = 0, size = sizeof(code);
    DWORD disable = WINHTTP_DISABLE_REDIRECTS | WINHTTP_DISABLE_COOKIES | WINHTTP_DISABLE_AUTHENTICATION;
    char *data = NULL;
    BOOL registered = FALSE, ok = FALSE;
    *count = 0;
    lstrcpynW(error, L"No se pudo consultar el puente. Compruebe la dirección y la red.", (int)cap);
    u.dwStructSize = sizeof(u);
    u.lpszHostName = hostname; u.dwHostNameLength = 256;
    u.dwUrlPathLength = (DWORD)-1;
    if (!WinHttpCrackUrl(url, 0, 0, &u) || u.nScheme != INTERNET_SCHEME_HTTP) goto done;
    session = WinHttpOpen(L"TubeLiviano/0.6.0", WINHTTP_ACCESS_TYPE_NO_PROXY, NULL, NULL, WINHTTP_FLAG_ASYNC);
    if (!session || !WinHttpSetTimeouts(session, 8000, 8000, 8000, (int)timeout)) goto done;
    connection = WinHttpConnect(session, hostname, u.nPort, 0);
    if (!connection) goto done;
    request = WinHttpOpenRequest(connection, L"GET", u.lpszUrlPath, NULL, NULL, NULL, WINHTTP_FLAG_ESCAPE_DISABLE);
    if (!request || !WinHttpSetOption(request, WINHTTP_OPTION_DISABLE_FEATURE, &disable, sizeof(disable))) goto done;
    t.ready = CreateEventW(NULL, FALSE, FALSE, NULL);
    t.closed = CreateEventW(NULL, TRUE, FALSE, NULL);
    if (!t.ready || !t.closed || !WinHttpSetOption(request, WINHTTP_OPTION_CONTEXT_VALUE, &context, sizeof(context))) goto done;
    if (WinHttpSetStatusCallback(request, notification, WINHTTP_CALLBACK_FLAG_ALL_COMPLETIONS |
            WINHTTP_CALLBACK_FLAG_HANDLES, 0) == WINHTTP_INVALID_STATUS_CALLBACK) goto done;
    registered = TRUE;
    if (!WinHttpSendRequest(request, NULL, 0, NULL, 0, 0, context) ||
        !completed(&t, WINHTTP_CALLBACK_STATUS_SENDREQUEST_COMPLETE, cancel, start, timeout) ||
        !WinHttpReceiveResponse(request, NULL) ||
        !completed(&t, WINHTTP_CALLBACK_STATUS_HEADERS_AVAILABLE, cancel, start, timeout) ||
        !WinHttpQueryHeaders(request, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                             NULL, &code, &size, NULL)) goto done;
    if (code != 200) {
        if (code == 401) lstrcpynW(error, L"El puente rechazó el token de sesión.", (int)cap);
        else if (code == 503) lstrcpynW(error, L"El puente está ocupado.", (int)cap);
        else if (code == 404) lstrcpynW(error, L"Actualice el servidor puente a la versión 0.6.0.", (int)cap);
        goto done;
    }
    data = malloc(SEARCH_BYTES + 1);
    if (!data) goto done;
    for (;;) {
        DWORD room = SEARCH_BYTES + 1 - used, chunk = room < 8192 ? room : 8192;
        if (!WinHttpReadData(request, data + used, chunk, NULL) ||
            !completed(&t, WINHTTP_CALLBACK_STATUS_READ_COMPLETE, cancel, start, timeout)) goto done;
        if (!t.bytes) break;
        if (t.bytes > room || used + t.bytes > SEARCH_BYTES || memchr(data + used, 0, t.bytes)) goto done;
        used += t.bytes;
    }
    data[used] = 0;
    ok = engine_parse_results(data, limit, results, count, error, cap);
done:
    if (request) WinHttpCloseHandle(request);
    if (registered) WaitForSingleObject(t.closed, INFINITE);
    if (connection) WinHttpCloseHandle(connection);
    if (session) WinHttpCloseHandle(session);
    if (t.ready) CloseHandle(t.ready);
    if (t.closed) CloseHandle(t.closed);
    free(data);
    return ok;
}
