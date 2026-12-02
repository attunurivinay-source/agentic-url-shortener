package com.schwab.shortener.web;

import com.schwab.shortener.model.ShortUrl;
import com.schwab.shortener.service.ShortUrlService;
import com.schwab.shortener.web.dto.AnalyticsResponse;
import com.schwab.shortener.web.dto.CreateShortUrlRequest;
import com.schwab.shortener.web.dto.ShortUrlResponse;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import java.net.URI;
import java.util.List;
import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.support.ServletUriComponentsBuilder;

/**
 * Public HTTP API of the shortener.
 *
 * <ul>
 *   <li>POST /api/shorten — create a short link (201)</li>
 *   <li>GET /{code} — redirect to the original URL (302), 404 unknown, 410 expired</li>
 *   <li>GET /api/analytics/{code} — click counts + recent clicks</li>
 *   <li>GET /api/urls — list all links (demo/admin convenience)</li>
 *   <li>GET /api/health — liveness probe</li>
 * </ul>
 */
@RestController
public class ShortUrlController {

    private final ShortUrlService service;

    public ShortUrlController(ShortUrlService service) {
        this.service = service;
    }

    @PostMapping("/api/shorten")
    public ResponseEntity<ShortUrlResponse> shorten(@Valid @RequestBody CreateShortUrlRequest request,
                                                    HttpServletRequest httpRequest) {
        ShortUrl created = service.createShortUrl(
                request.originalUrl(), request.customAlias(), request.ttlDays());
        String base = ServletUriComponentsBuilder.fromRequestUri(httpRequest)
                .replacePath(null).build().toUriString();
        ShortUrlResponse body = new ShortUrlResponse(created.getCode(), base + "/" + created.getCode(),
                created.getOriginalUrl(), created.getCreatedAt(), created.getExpiresAt());
        return ResponseEntity.status(HttpStatus.CREATED).body(body);
    }

    @GetMapping("/{code:[A-Za-z0-9_-]+}")
    public ResponseEntity<Void> redirect(@PathVariable String code, HttpServletRequest httpRequest) {
        String target = service.resolve(code,
                httpRequest.getHeader("User-Agent"), httpRequest.getHeader("Referer"));
        return ResponseEntity.status(HttpStatus.FOUND)
                .location(URI.create(target)).build();
    }

    @GetMapping("/api/analytics/{code}")
    public AnalyticsResponse analytics(@PathVariable String code) {
        return service.analytics(code);
    }

    @GetMapping("/api/urls")
    public List<ShortUrlResponse> listAll(HttpServletRequest httpRequest) {
        String base = ServletUriComponentsBuilder.fromRequestUri(httpRequest)
                .replacePath(null).build().toUriString();
        return service.listAll().stream()
                .map(u -> new ShortUrlResponse(u.getCode(), base + "/" + u.getCode(),
                        u.getOriginalUrl(), u.getCreatedAt(), u.getExpiresAt()))
                .toList();
    }

    @GetMapping("/api/health")
    public Map<String, String> health() {
        return Map.of("status", "UP");
    }
}
