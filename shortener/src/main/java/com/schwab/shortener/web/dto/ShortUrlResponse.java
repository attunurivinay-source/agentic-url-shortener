package com.schwab.shortener.web.dto;

import java.time.Instant;

/** Response for POST /api/shorten. {@code shortUrl} is the full short link. */
public record ShortUrlResponse(
        String code,
        String shortUrl,
        String originalUrl,
        Instant createdAt,
        Instant expiresAt
) {}
