<?php

$matches_orderflow_webhook = static function ($host, $url) {
    $parts = wp_parse_url($url);

    return $host === 'backend'
        && is_array($parts)
        && ($parts['scheme'] ?? '') === 'http'
        && ($parts['host'] ?? '') === 'backend'
        && (int) ($parts['port'] ?? 0) === 8000
        && in_array($parts['path'] ?? '', [
            '/webhooks/woocommerce/order-created',
            '/webhooks/woocommerce/order-updated',
        ], true);
};

add_filter(
    'http_request_host_is_external',
    static function ($external, $host, $url) use ($matches_orderflow_webhook) {
        return $matches_orderflow_webhook($host, $url) ? true : $external;
    },
    10,
    3
);

add_filter(
    'http_allowed_safe_ports',
    static function ($ports, $host, $url) use ($matches_orderflow_webhook) {
        if ($matches_orderflow_webhook($host, $url)) {
            $ports[] = 8000;
        }

        return array_values(array_unique($ports));
    },
    10,
    3
);
