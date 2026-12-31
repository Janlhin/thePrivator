import { describe, expect, it } from "vitest";

import { currentLanguage, readPreference, resolve, writePreference } from "./language";
import { t } from "./index";
import { ZH } from "./messages/zh";
import { ZH_LABELS } from "./messages/zh-labels";

const sourceModules: Record<string, string> = import.meta.glob("../**/*.{ts,tsx}", {
  query: "?raw",
  import: "default",
  eager: true,
});

const TEST_SOURCE_PATTERN = /\.(test|spec)\.tsx?$/;

/**
 * Strings looked up through `t()` indirectly: data-module labels and English
 * draft error messages whose consumer calls `t(error)` at render time.
 */
const INDIRECT_KEYS: readonly string[] = [
  "Select",
  "Actions",
  "Saved proxy credential state is unsupported and was reset to no credentials.",
  "Unsupported proxy mode; choose Direct or Fixed server.",
  "Proxy host is required.",
  "Proxy host cannot contain whitespace.",
  "Proxy host must be a host name or IP address, not a URL, path, argv, or userinfo value.",
  "Proxy port must be a whole number between 1 and 65535.",
  "Saved proxy credentials are masked; enter replacement credentials or choose no credentials before checking or saving.",
  "Credential fields are only valid when replacing proxy credentials.",
  "Replacement proxy username and password are both required.",
  "Replacement proxy credentials cannot contain control characters.",
  "Replacement proxy credentials must be {max} characters or fewer.",
  "Direct proxy mode cannot include proxy credentials.",
];

function placeholders(value: string): string[] {
  return [...value.matchAll(/\{(\w+)\}/g)].map((match) => match[1] ?? "").sort();
}

/** Every English string handed to `t()` (or `translate()`) from UI source. */
function callSiteKeys(source: string): string[] {
  const keys: string[] = [];
  for (const match of source.matchAll(/\b(?:t|translate)\(\s*"((?:[^"\\\n]|\\.)*)"/g)) {
    if (match[1] !== undefined) keys.push(match[1]);
  }
  // rowMenuHelpers.count(one, many, value) interpolates both templates.
  for (const match of source.matchAll(/\bcount\(\s*"((?:[^"\\\n]|\\.)*)"\s*,\s*"((?:[^"\\\n]|\\.)*)"/g)) {
    if (match[1] !== undefined) keys.push(match[1]);
    if (match[2] !== undefined) keys.push(match[2]);
  }
  // Sidebar, ProfilesPage and BatchTransfer choose a templated string in a ternary.
  const ternary =
    /\?\s*"((?:[^"\\\n]|\\.)*\{[^{}"\\\n]+\}(?:[^"\\\n]|\\.)*)"\s*:\s*"((?:[^"\\\n]|\\.)*\{[^{}"\\\n]+\}(?:[^"\\\n]|\\.)*)"/g;
  for (const match of source.matchAll(ternary)) {
    if (match[1] !== undefined) keys.push(match[1]);
    if (match[2] !== undefined) keys.push(match[2]);
  }
  return keys;
}

describe("the Chinese dictionary", () => {
  it("keeps every placeholder the English string carries", () => {
    const mismatched = Object.entries(ZH).filter(([key, value]) => {
      const expected = placeholders(key).join(",");
      const actual = placeholders(value).join(",");
      return expected !== actual;
    });
    expect(mismatched.map(([key]) => key)).toEqual([]);
  });

  it("has no empty translation", () => {
    expect(Object.entries(ZH).filter(([, value]) => value.trim().length === 0)).toEqual([]);
  });

  it("translates the strings the first screen shows", () => {
    // A handful the interface cannot do without: a Chinese build that fell back
    // to English here would look broken before the vault even opens.
    for (const key of ["Unlock", "Cancel", "Save", "Settings", "Profiles"]) {
      expect(ZH[key]).toBeTruthy();
    }
  });
});

describe("the data-driven label dictionary", () => {
  it("keeps placeholders and has no empty translation", () => {
    const empty = Object.entries(ZH_LABELS).filter(([, value]) => value.trim().length === 0);
    const mismatched = Object.entries(ZH_LABELS).filter(([key, value]) => {
      return placeholders(key).join(",") !== placeholders(value).join(",");
    });
    expect(empty.map(([key]) => key)).toEqual([]);
    expect(mismatched.map(([key]) => key)).toEqual([]);
  });

  it("covers copy the interface looks up at render time", () => {
    // Sidebar, table headers and the fingerprint form read their labels from
    // data modules; a gap here shows English inside an otherwise Chinese window.
    for (const key of ["All profiles", "Favorites", "Trash", "Platform", "Last launched", "User agent"]) {
      expect(ZH_LABELS[key]).toBeTruthy();
    }
  });
});

describe("translation coverage", () => {
  it("translates every key the UI passes to t()", () => {
    const entries = Object.entries(sourceModules).filter(
      ([path]) => !TEST_SOURCE_PATTERN.test(path) && !path.startsWith("../i18n/messages/"),
    );
    const dictionary: Readonly<Record<string, string>> = { ...ZH_LABELS, ...ZH };
    const allSource = entries.map(([, text]) => text).join("\n");
    const keys = new Set<string>(entries.flatMap(([, text]) => callSiteKeys(text)));

    for (const key of INDIRECT_KEYS) {
      // Guards the list itself: a stale indirect key cannot hide a real gap.
      expect(allSource, `indirect key no longer used in the UI: ${key}`).toContain(key);
      keys.add(key);
    }
    expect(keys.size).toBeGreaterThan(400);
    expect([...keys].filter((key) => dictionary[key] === undefined).sort()).toEqual([]);
  });
});

describe("the language preference", () => {
  it("defaults to following the system, and resolves to a real language", () => {
    // jsdom reports en-US, so the resolved language is English here; what this
    // pins is that an unset preference is not a fixed choice.
    expect(readPreference()).toBe("system");
    expect(["en", "zh"]).toContain(currentLanguage());
    expect(resolve("system")).toBe(currentLanguage());
  });

  it("stores an explicit choice and reports it back", () => {
    writePreference("zh");
    expect(readPreference()).toBe("zh");
    expect(currentLanguage()).toBe("zh");
    writePreference("system");
    expect(readPreference()).toBe("system");
  });

  it("translates only when Chinese is in force", () => {
    writePreference("en");
    expect(t("Cancel")).toBe("Cancel");
    writePreference("zh");
    expect(t("Cancel")).toBe(ZH["Cancel"]);
  });

  it("passes unknown strings and interpolates parameters", () => {
    writePreference("zh");
    expect(t("A string nobody translated")).toBe("A string nobody translated");
    expect(t("Remove tag {tag}", { tag: "EU" })).toBe("移除标签 EU");
    expect(t("Replacement proxy credentials must be {max} characters or fewer.", { max: 512 })).toBe(
      "替换代理凭据的长度不能超过 512 个字符。",
    );
    writePreference("system");
  });
});
