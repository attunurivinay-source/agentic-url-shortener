package com.schwab.shortener.model;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.FetchType;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.JoinColumn;
import jakarta.persistence.ManyToOne;
import jakarta.persistence.Table;
import java.time.Instant;

/** One recorded click (redirect) on a short link. Analytics source of truth. */
@Entity
@Table(name = "click_events")
public class ClickEvent {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "short_url_id", nullable = false)
    private ShortUrl shortUrl;

    @Column(nullable = false)
    private Instant clickedAt;

    @Column(length = 512)
    private String userAgent;

    @Column(length = 1024)
    private String referrer;

    protected ClickEvent() {
        // JPA
    }

    public ClickEvent(ShortUrl shortUrl, Instant clickedAt, String userAgent, String referrer) {
        this.shortUrl = shortUrl;
        this.clickedAt = clickedAt;
        this.userAgent = userAgent;
        this.referrer = referrer;
    }

    public Long getId() { return id; }
    public ShortUrl getShortUrl() { return shortUrl; }
    public Instant getClickedAt() { return clickedAt; }
    public String getUserAgent() { return userAgent; }
    public String getReferrer() { return referrer; }
}
