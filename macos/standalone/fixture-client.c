#include <curl/curl.h>
#include <string.h>

int main(int argc, char **argv) {
    if (argc != 3) return 1;
    CURL *handle = curl_easy_init();
    if (!handle) return 1;
    curl_easy_setopt(handle, CURLOPT_URL, "http://192.0.2.12:48900/proof");
    curl_easy_setopt(handle, CURLOPT_PROXY, argv[1]);
    curl_easy_setopt(handle, CURLOPT_NOPROXY, "");
    curl_easy_setopt(handle, CURLOPT_TIMEOUT, 5L);
    curl_easy_setopt(handle, CURLOPT_FAILONERROR, 1L);
    curl_easy_setopt(handle, CURLOPT_HTTPPROXYTUNNEL, !strcmp(argv[2], "tunnel") ? 1L : 0L);
    CURLcode result = curl_easy_perform(handle);
    curl_easy_cleanup(handle);
    return result;
}
