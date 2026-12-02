package com.schwab.shortener.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.schwab.shortener.model.ShortUrl;
import com.schwab.shortener.service.ShortUrlService.AliasConflictException;
import com.schwab.shortener.service.ShortUrlService.LinkNotFoundException;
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

    @Test
    void createGeneratesUniqueCodeAndPersists() {
        ShortUrl created = service.createShortUrl("https://example.com/a-very-long/article", null);

        assertThat(created.getCode()).hasSize(7);
        assertThat(created.getOriginalUrl()).isEqualTo("https://example.com/a-very-long/article");
    }

    @Test
    void createWithCustomAliasUsesAlias() {
        ShortUrl created = service.createShortUrl("https://example.com/docs", "my-docs");

        assertThat(created.getCode()).isEqualTo("my-docs");
    }

    @Test
    void createWithDuplicateAliasConflicts() {
        service.createShortUrl("https://example.com/one", "taken");

        assertThatThrownBy(() -> service.createShortUrl("https://example.com/two", "taken"))
                .isInstanceOf(AliasConflictException.class);
    }

    @Test
    void createWithInvalidAliasRejected() {
        assertThatThrownBy(() -> service.createShortUrl("https://example.com/x", "bad alias!"))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void createRejectsNonHttpSchemes() {
        assertThatThrownBy(() -> service.createShortUrl("ftp://example.com/file", null))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void createRejectsLocalhostTargets() {
        assertThatThrownBy(() -> service.createShortUrl("http://localhost:8080/admin", null))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> service.createShortUrl("http://192.168.1.10/internal", null))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void resolveReturnsTarget() {
        ShortUrl created = service.createShortUrl("https://example.com/landing", null);

        assertThat(service.resolve(created.getCode())).isEqualTo("https://example.com/landing");
    }

    @Test
    void resolveUnknownCodeIsNotFound() {
        assertThatThrownBy(() -> service.resolve("doesnotexist"))
                .isInstanceOf(LinkNotFoundException.class);
    }

    @Test
    void generatedCodesAreUniqueAcrossManyCreates() {
        Set<String> codes = new HashSet<>();
        for (int i = 0; i < 200; i++) {
            codes.add(service.createShortUrl("https://example.com/p/" + i, null).getCode());
        }
        assertThat(codes).hasSize(200);
    }
}
