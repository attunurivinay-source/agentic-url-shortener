package com.schwab.shortener.web.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/** POST /api/shorten body. {@code customAlias} is optional. */
public record CreateShortUrlRequest(
        @NotBlank(message = "originalUrl must not be blank")
        @Size(max = 2048, message = "originalUrl is too long")
        String originalUrl,
        String customAlias
) {}
