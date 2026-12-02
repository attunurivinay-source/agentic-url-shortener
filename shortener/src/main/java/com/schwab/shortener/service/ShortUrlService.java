package com.schwab.shortener.service;

import com.schwab.shortener.model.ClickEvent;
import com.schwab.shortener.model.ShortUrl;
import com.schwab.shortener.repository.ClickEventRepository;
import com.schwab.shortener.repository.ShortUrlRepository;
import com.schwab.shortener.web.dto.AnalyticsResponse;
import com.schwab.shortener.web.dto.ClickDto;
import java.net.URI;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.regex.Pattern;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * Core domain logic for the shortener: creation (validation, alias handling,
 * collision-safe code generation, expiry), redirect resolution (expiry + click
 * recording), and analytics.
 */
@Service
public class ShortUrlService {

    /** Custom aliases: 3–32 chars, letters/digits/dash/underscore. */
    public static final Pattern ALIAS_PATTERN = Pattern.compile("^[A-Za-z0-9_-]{3,32}$");
    public static final int MAX_TTL_DAYS = 365;
    private static final int MAX_CODE_ATTEMPTS = 10;

    private final ShortUrlRepository shortUrlRepository;
    private final ClickEventRepository clickEventRepository;
    private final CodeGenerator codeGenerator;

    public ShortUrlService(ShortUrlRepository shortUrlRepository,
                           ClickEventRepository clickEventRepository,
                           CodeGenerator codeGenerator) {
        this.shortUrlRepository = shortUrlRepository;
        this.clickEventRepository = clickEventRepository;
        this.codeGenerator = codeGenerator;
    }

    @Transactional
    public ShortUrl createShortUrl(String originalUrl, String customAlias, Integer ttlDays) {
        String target = validateTargetUrl(originalUrl);
        Instant expiresAt = resolveExpiry(ttlDays);

        String code;
        if (customAlias != null && !customAlias.isBlank()) {
            if (!ALIAS_PATTERN.matcher(customAlias).matches()) {
                throw new IllegalArgumentException(
                        "custom alias must be 3-32 chars of letters, digits, '-' or '_'");
            }
            if (shortUrlRepository.existsByCode(customAlias)) {
                throw new AliasConflictException("alias '" + customAlias + "' is already taken");
            }
            code = customAlias;
        } else {
            code = generateUniqueCode();
        }

        ShortUrl shortUrl = new ShortUrl(code, target, Instant.now(), expiresAt);
        return shortUrlRepository.save(shortUrl);
    }

    /** Resolve a code to its target URL, recording the click. */
    @Transactional
    public String resolve(String code, String userAgent, String referrer) {
        ShortUrl shortUrl = shortUrlRepository.findByCode(code)
                .orElseThrow(() -> new LinkNotFoundException("no link for code '" + code + "'"));
        if (shortUrl.isExpired()) {
            throw new LinkExpiredException("link '" + code + "' expired at " + shortUrl.getExpiresAt());
        }
        shortUrl.setClickCount(shortUrl.getClickCount() + 1);
        shortUrlRepository.save(shortUrl);
        clickEventRepository.save(new ClickEvent(shortUrl, Instant.now(), userAgent, referrer));
        return shortUrl.getOriginalUrl();
    }

    @Transactional(readOnly = true)
    public AnalyticsResponse analytics(String code) {
        ShortUrl shortUrl = shortUrlRepository.findByCode(code)
                .orElseThrow(() -> new LinkNotFoundException("no link for code '" + code + "'"));
        List<ClickDto> recent = clickEventRepository
                .findTop10ByShortUrlOrderByClickedAtDesc(shortUrl).stream()
                .map(e -> new ClickDto(e.getClickedAt(), e.getUserAgent(), e.getReferrer()))
                .toList();
        return new AnalyticsResponse(shortUrl.getCode(), shortUrl.getOriginalUrl(),
                shortUrl.getCreatedAt(), shortUrl.getExpiresAt(),
                clickEventRepository.countByShortUrl(shortUrl), recent);
    }

    @Transactional(readOnly = true)
    public List<ShortUrl> listAll() {
        return shortUrlRepository.findAll();
    }

    private String generateUniqueCode() {
        for (int attempt = 0; attempt < MAX_CODE_ATTEMPTS; attempt++) {
            String candidate = codeGenerator.generate();
            if (!shortUrlRepository.existsByCode(candidate)) {
                return candidate;
            }
        }
        // Extremely unlikely (62^7 space); lengthen and try again rather than fail.
        for (int attempt = 0; attempt < MAX_CODE_ATTEMPTS; attempt++) {
            String candidate = codeGenerator.generate(CodeGenerator.DEFAULT_LENGTH + 3);
            if (!shortUrlRepository.existsByCode(candidate)) {
                return candidate;
            }
        }
        throw new IllegalStateException("could not generate a unique short code");
    }

    private Instant resolveExpiry(Integer ttlDays) {
        if (ttlDays == null) {
            return null; // never expires
        }
        if (ttlDays < 1 || ttlDays > MAX_TTL_DAYS) {
            throw new IllegalArgumentException("ttlDays must be between 1 and " + MAX_TTL_DAYS);
        }
        return Instant.now().plus(ttlDays, ChronoUnit.DAYS);
    }

    /**
     * Validate the target URL. Only http/https with a public host are accepted.
     * Localhost / private-network targets are rejected (SSRF guardrail): a
     * short link must never become a probe into internal infrastructure.
     */
    static String validateTargetUrl(String originalUrl) {
        if (originalUrl == null || originalUrl.isBlank()) {
            throw new IllegalArgumentException("originalUrl must not be blank");
        }
        if (originalUrl.length() > 2048) {
            throw new IllegalArgumentException("originalUrl is too long (max 2048 chars)");
        }
        final URI uri;
        try {
            uri = URI.create(originalUrl.trim());
        } catch (IllegalArgumentException e) {
            throw new IllegalArgumentException("originalUrl is not a valid URL", e);
        }
        String scheme = uri.getScheme();
        if (scheme == null || !(scheme.equalsIgnoreCase("http") || scheme.equalsIgnoreCase("https"))) {
            throw new IllegalArgumentException("originalUrl must use http or https");
        }
        String host = uri.getHost();
        if (host == null || host.isBlank()) {
            throw new IllegalArgumentException("originalUrl must have a host");
        }
        String lowerHost = host.toLowerCase();
        if (lowerHost.equals("localhost") || lowerHost.equals("::1")
                || lowerHost.startsWith("127.") || lowerHost.startsWith("10.")
                || lowerHost.startsWith("192.168.")
                || lowerHost.matches("172\\.(1[6-9]|2[0-9]|3[0-1])\\..*")) {
            throw new IllegalArgumentException("originalUrl must not point at a private/local host");
        }
        return uri.toString();
    }

    /** 404 — no link for the requested code. */
    public static class LinkNotFoundException extends RuntimeException {
        public LinkNotFoundException(String message) { super(message); }
    }

    /** 410 — the link existed but its expiry passed. */
    public static class LinkExpiredException extends RuntimeException {
        public LinkExpiredException(String message) { super(message); }
    }

    /** 409 — the requested custom alias is already taken. */
    public static class AliasConflictException extends RuntimeException {
        public AliasConflictException(String message) { super(message); }
    }
}
