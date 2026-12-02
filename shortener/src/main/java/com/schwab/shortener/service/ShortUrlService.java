package com.schwab.shortener.service;

import com.schwab.shortener.model.ShortUrl;
import com.schwab.shortener.repository.ShortUrlRepository;
import java.net.URI;
import java.time.Instant;
import java.util.List;
import java.util.regex.Pattern;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * Core domain logic for the shortener: creation (validation, alias handling,
 * collision-safe code generation) and redirect resolution.
 */
@Service
public class ShortUrlService {

    /** Custom aliases: 3–32 chars, letters/digits/dash/underscore. */
    public static final Pattern ALIAS_PATTERN = Pattern.compile("^[A-Za-z0-9_-]{3,32}$");
    private static final int MAX_CODE_ATTEMPTS = 10;

    private final ShortUrlRepository shortUrlRepository;
    private final CodeGenerator codeGenerator;

    public ShortUrlService(ShortUrlRepository shortUrlRepository,
                           CodeGenerator codeGenerator) {
        this.shortUrlRepository = shortUrlRepository;
        this.codeGenerator = codeGenerator;
    }

    @Transactional
    public ShortUrl createShortUrl(String originalUrl, String customAlias) {
        String target = validateTargetUrl(originalUrl);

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

        ShortUrl shortUrl = new ShortUrl(code, target, Instant.now());
        return shortUrlRepository.save(shortUrl);
    }

    /** Resolve a code to its target URL. */
    @Transactional(readOnly = true)
    public String resolve(String code) {
        ShortUrl shortUrl = shortUrlRepository.findByCode(code)
                .orElseThrow(() -> new LinkNotFoundException("no link for code '" + code + "'"));
        return shortUrl.getOriginalUrl();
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

    /** 409 — the requested custom alias is already taken. */
    public static class AliasConflictException extends RuntimeException {
        public AliasConflictException(String message) { super(message); }
    }
}
