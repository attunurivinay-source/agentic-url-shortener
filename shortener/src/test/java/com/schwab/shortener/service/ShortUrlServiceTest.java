package com.schwab.shortener.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.schwab.shortener.model.ShortUrl;
import com.schwab.shortener.repository.ShortUrlRepository;
import com.schwab.shortener.service.ShortUrlService.AliasConflictException;
import com.schwab.shortener.service.ShortUrlService.LinkExpiredException;
import com.schwab.shortener.service.ShortUrlService.LinkNotFoundException;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.HashSet;
import java.util.Set;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.orm.jpa.DataJpaTest;
import org.springframework.context.annotation.Import;

@DataJpaTest
@Import({ShortUrlService.class, CodeGenerator.class})
class ShortUrlServiceTest {

    @Autowired
    private ShortUrlService service;

    @Autowired
    private ShortUrlRepository repository;

    @Test
    void createGeneratesUniqueCodeAndPersists() {
        ShortUrl created = service.createShortUrl("https://example.com/a-very-long/article", null, null);

        assertThat(created.getCode()).hasSize(7);
        assertThat(created.getOriginalUrl()).isEqualTo("https://example.com/a-very-long/article");
        assertThat(created.getExpiresAt()).isNull();
        assertThat(repository.findByCode(created.getCode())).isPresent();
    }

    @Test
    void createWithTtlSetsExpiry() {
        ShortUrl created = service.createShortUrl("https://example.com/x", null, 30);

        assertThat(created.getExpiresAt()).isNotNull();
        assertThat(created.getExpiresAt()).isAfter(Instant.now().plus(29, ChronoUnit.DAYS));
    }

    @Test
    void createWithCustomAliasUsesAlias() {
        ShortUrl created = service.createShortUrl("https://example.com/docs", "my-docs", null);

        assertThat(created.getCode()).isEqualTo("my-docs");
    }

    @Test
    void createWithDuplicateAliasConflicts() {
        service.createShortUrl("https://example.com/one", "taken", null);

        assertThatThrownBy(() -> service.createShortUrl("https://example.com/two", "taken", null))
                .isInstanceOf(AliasConflictException.class);
    }

    @Test
    void createWithInvalidAliasRejected() {
        assertThatThrownBy(() -> service.createShortUrl("https://example.com/x", "bad alias!", null))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void createRejectsNonHttpSchemes() {
        assertThatThrownBy(() -> service.createShortUrl("ftp://example.com/file", null, null))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void createRejectsLocalhostTargets() {
        assertThatThrownBy(() -> service.createShortUrl("http://localhost:8080/admin", null, null))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> service.createShortUrl("http://192.168.1.10/internal", null, null))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void resolveReturnsTargetAndRecordsClick() {
        ShortUrl created = service.createShortUrl("https://example.com/landing", null, null);

        String target = service.resolve(created.getCode(), "test-agent", "https://referrer.example");
        var stats = service.analytics(created.getCode());

        assertThat(target).isEqualTo("https://example.com/landing");
        assertThat(stats.totalClicks()).isEqualTo(1);
        assertThat(stats.recentClicks()).hasSize(1);
        assertThat(stats.recentClicks().get(0).userAgent()).isEqualTo("test-agent");
    }

    @Test
    void resolveUnknownCodeIsNotFound() {
        assertThatThrownBy(() -> service.resolve("doesnotexist", null, null))
                .isInstanceOf(LinkNotFoundException.class);
    }

    @Test
    void resolveExpiredLinkIsGone() {
        ShortUrl created = service.createShortUrl("https://example.com/old", null, 1);
        created.setExpiresAt(Instant.now().minus(1, ChronoUnit.HOURS));
        repository.save(created);

        assertThatThrownBy(() -> service.resolve(created.getCode(), null, null))
                .isInstanceOf(LinkExpiredException.class);
    }

    @Test
    void generatedCodesAreUniqueAcrossManyCreates() {
        Set<String> codes = new HashSet<>();
        for (int i = 0; i < 200; i++) {
            codes.add(service.createShortUrl("https://example.com/p/" + i, null, null).getCode());
        }
        assertThat(codes).hasSize(200);
    }

    @Test
    void ttlOutOfRangeRejected() {
        assertThatThrownBy(() -> service.createShortUrl("https://example.com/x", null, 0))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> service.createShortUrl("https://example.com/x", null, 366))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
