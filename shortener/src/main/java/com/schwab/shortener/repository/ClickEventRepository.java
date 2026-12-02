package com.schwab.shortener.repository;

import com.schwab.shortener.model.ClickEvent;
import com.schwab.shortener.model.ShortUrl;
import java.util.List;
import org.springframework.data.jpa.repository.JpaRepository;

public interface ClickEventRepository extends JpaRepository<ClickEvent, Long> {
    long countByShortUrl(ShortUrl shortUrl);
    List<ClickEvent> findTop10ByShortUrlOrderByClickedAtDesc(ShortUrl shortUrl);
}
