#ifndef TL_ENGINE_FAILURE_POLICY_H
#define TL_ENGINE_FAILURE_POLICY_H
#include <wchar.h>

/* English yt-dlp errors: only explicit denials suppress format probing.
 * A generic extraction failure remains eligible for the existing fallback. */
static inline int tl_error_contains(const wchar_t *text, const char *needle)
{
    const wchar_t *a;
    const char *b;
    if (!text || !needle || !*needle) return 0;
    for (; *text; ++text) {
        for (a = text, b = needle; *a && *b; ++a, ++b) {
            wchar_t c = *a;
            if (c >= L'A' && c <= L'Z') c += L'a' - L'A';
            if (c != *b) break;
        }
        if (!*b) return 1;
    }
    return 0;
}

static inline int tl_explicit_denial(const wchar_t *text)
{
    return tl_error_contains(text, "http error 403") ||
           tl_error_contains(text, "http error 429") ||
           tl_error_contains(text, "too many requests") ||
           tl_error_contains(text, "sign in to confirm") ||
           tl_error_contains(text, "login required") ||
           tl_error_contains(text, "private video") ||
           tl_error_contains(text, "video unavailable") ||
           tl_error_contains(text, "video is unavailable") ||
           tl_error_contains(text, "video is not available") ||
           tl_error_contains(text, "video not available") ||
           tl_error_contains(text, "not available in your country") ||
           tl_error_contains(text, "age-restricted");
}
#endif
