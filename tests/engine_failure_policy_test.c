#include "../src/engine_failure_policy.h"
#include <assert.h>
#include <stdio.h>
int main(void)
{
    assert(tl_explicit_denial(L"ERROR: HTTP Error 403: Forbidden"));
    assert(tl_explicit_denial(L"HTTP ERROR 429: Too Many Requests"));
    assert(tl_explicit_denial(L"Sign in to confirm you are not a bot"));
    assert(tl_explicit_denial(L"Private video"));
    assert(tl_explicit_denial(L"This video is unavailable"));
    assert(tl_explicit_denial(L"This video is not available"));
    assert(!tl_explicit_denial(L"Requested format is not available"));
    assert(!tl_explicit_denial(L"HTTP Error 404"));
    assert(!tl_explicit_denial(L""));
    assert(!tl_explicit_denial(NULL));
    puts("10 failure-policy checks passed");
    return 0;
}
