package com.schwab.shortener.web;

import static org.hamcrest.Matchers.hasSize;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.transaction.annotation.Transactional;

@SpringBootTest
@AutoConfigureMockMvc
@Transactional
class ShortUrlControllerTest {

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private ObjectMapper objectMapper;

    @Test
    void healthIsUp() throws Exception {
        mockMvc.perform(get("/api/health"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("UP"));
    }

    @Test
    void shortenCreatesLinkAndRedirectWorks() throws Exception {
        String body = objectMapper.writeValueAsString(
                Map.of("originalUrl", "https://example.com/some/long/page"));

        String response = mockMvc.perform(post("/api/shorten")
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.code").exists())
                .andExpect(jsonPath("$.shortUrl").exists())
                .andReturn().getResponse().getContentAsString();
        String code = objectMapper.readTree(response).get("code").asText();

        mockMvc.perform(get("/" + code))
                .andExpect(status().isFound())
                .andExpect(header().string("Location", "https://example.com/some/long/page"));
    }

    @Test
    void shortenWithAlias() throws Exception {
        String body = objectMapper.writeValueAsString(
                Map.of("originalUrl", "https://example.com/docs", "customAlias", "docs-2026"));

        mockMvc.perform(post("/api/shorten")
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.code").value("docs-2026"));
    }

    @Test
    void shortenDuplicateAliasConflicts() throws Exception {
        String body = objectMapper.writeValueAsString(
                Map.of("originalUrl", "https://example.com/a", "customAlias", "dup"));
        mockMvc.perform(post("/api/shorten")
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isCreated());

        String second = objectMapper.writeValueAsString(
                Map.of("originalUrl", "https://example.com/b", "customAlias", "dup"));
        mockMvc.perform(post("/api/shorten")
                        .contentType(MediaType.APPLICATION_JSON).content(second))
                .andExpect(status().isConflict());
    }

    @Test
    void shortenInvalidUrlIsBadRequest() throws Exception {
        String body = objectMapper.writeValueAsString(Map.of("originalUrl", "not a url"));
        mockMvc.perform(post("/api/shorten")
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isBadRequest());
    }

    @Test
    void unknownCodeIsNotFound() throws Exception {
        mockMvc.perform(get("/zzzzzzz")).andExpect(status().isNotFound());
    }

    @Test
    void listReturnsCreatedLinks() throws Exception {
        String body = objectMapper.writeValueAsString(Map.of("originalUrl", "https://example.com/l"));
        mockMvc.perform(post("/api/shorten")
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isCreated());

        mockMvc.perform(get("/api/urls"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$", hasSize(1)));
    }
}
