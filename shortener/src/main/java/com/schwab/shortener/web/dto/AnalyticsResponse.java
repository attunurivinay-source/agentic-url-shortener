package com.schwab.shortener.web.dto;

import java.time.Instant;
import java.util.List;

/** Response for GET /api/analytics/{code}. */
public record AnalyticsResponse(
        String code,
        String originalUrl,
        Instant createdAt,
        Instant expiresAt,
        long totalClicks,
        List<ClickDto> recentClicks
) {}
