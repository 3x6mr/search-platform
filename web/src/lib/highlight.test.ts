import { describe, expect, it } from "vitest";
import { markTerms, queryTerms, termsRegex } from "./highlight";

describe("highlight", () => {
  it("extracts terms from websearch syntax", () => {
    expect(queryTerms('"quarterly revenue" or profit -loss')).toEqual(["quarterly", "revenue", "profit"]);
  });

  it("marks whole words ignoring case and accents", () => {
    const re = termsRegex(queryTerms("cafe resume"));
    expect(markTerms("Le Café Résumé, cafeteria", re)).toBe("Le <mark>Café</mark> <mark>Résumé</mark>, cafeteria");
  });

  it("escapes PDF text so it can never become markup", () => {
    const re = termsRegex(["amp"]);
    expect(markTerms('<img src=x onerror="alert(1)"> & amp', re)).toBe(
      "&lt;img src=x onerror=&quot;alert(1)&quot;&gt; &amp; <mark>amp</mark>",
    );
  });

  it("handles Arabic", () => {
    const re = termsRegex(["العربي"]);
    expect(markTerms("مرحبا العربي", re)).toBe("مرحبا <mark>العربي</mark>");
  });
});
