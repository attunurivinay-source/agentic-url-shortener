package com.schwab.shortener.web.dto;

import java.time.Instant;

/** One recorded click, as exposed by the analytics endpoint. */
public record ClickDto(Instant clickedAt, String userAgent, String referrer) {}
