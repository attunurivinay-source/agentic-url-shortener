package com.schwab.shortener.service;

import java.security.SecureRandom;
import org.springframework.stereotype.Component;

/**
 * Generates collision-resistant short codes from a URL-safe Base62 alphabet.
 * Uses {@link SecureRandom} (not {@code Math.random}) so codes are not
 * predictable — a short code is effectively a capability token.
 */
@Component
public class CodeGenerator {

    static final String ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
    static final int DEFAULT_LENGTH = 7;

    private final SecureRandom random = new SecureRandom();

    public String generate() {
        return generate(DEFAULT_LENGTH);
    }

    public String generate(int length) {
        if (length < 4) {
            throw new IllegalArgumentException("code length must be >= 4");
        }
        StringBuilder sb = new StringBuilder(length);
        for (int i = 0; i < length; i++) {
            sb.append(ALPHABET.charAt(random.nextInt(ALPHABET.length())));
        }
        return sb.toString();
    }
}
