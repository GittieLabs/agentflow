import { expect, test } from "vitest";
import { isKeyName, isVariable, namesIn, splitAddress, toolName, typedFrom, valueFrom } from "./address";

test("what agents know a tool as follows from what it's called", () => {
  for (const [label, name] of [
    ["Weather forecast", "weather_forecast"], ["  Température à Gand! ", "temperature_a_gand"], ["CRM: look-up", "crm_look_up"],
    ["天気", ""], ["a".repeat(80), "a".repeat(60)],
  ]) expect(toolName(label!)).toBe(name);
});

test("names of variables, and what is more likely to be a key", () => {
  for (const name of ["WEATHER_API_KEY", "key", "_x1"]) expect(isVariable(name)).toBe(true);
  for (const name of ["", "1A", "sk-abcdefghij", "a b", "AIzaabcdefghij", "a1b2c3d4e5f6a7b8", "x".repeat(101)]) expect(isVariable(name)).toBe(false);
  for (const name of ["key", "API-Key", "x_api_key", "appid", "access_token", "Authorization"]) expect(isKeyName(name)).toBe(true);
  for (const name of ["units", "keyword", "tokens"]) expect(isKeyName(name)).toBe(false);
});

test("an address is split from what comes after the ?", () => {
  expect(splitAddress("https://x.example/a?units=metric&key=1")).toEqual({
    address: "https://x.example/a", always: [["units", "metric"]], keys: ["key"], inputs: [] });
  expect(splitAddress("https://x.example/{id}?q={text}&day={id}&a=b%20c+d&&flag#part")).toEqual({
    address: "https://x.example/{id}", always: [["a", "b c d"], ["flag", ""]], keys: [], inputs: [["q", "text"], ["day", "id"]] });
  // Something that looks like a key is never kept, whatever it is called
  expect(splitAddress("https://x.example/?id=sk-abcdefghijk").keys).toEqual(["id"]);
  expect(splitAddress("https://x.example/?%E0%A4%A=1").address).toBe("https://x.example/");
  expect(splitAddress("https://x.example/a")).toEqual({ address: "https://x.example/a", always: [], keys: [], inputs: [] });
});

test("the inputs in an address", () => {
  expect(namesIn("https://x.example/{city}/{day-1}/{city}/{}/{a b}")).toEqual(["city", "day-1"]);
});

test("numbers and yes or no in a message are kept as they are, and can be text", () => {
  for (const [typed, value] of [["5", 5], ["-0.5", -0.5], ["true", true], ["false", false], ["1.0", "1.0"], ["007", "007"], ["a", "a"],
    ['"5"', "5"], ['"true"', "true"], ['"a"', '"a"'], ["12345678901234567890", "12345678901234567890"]] as const) {
    expect(valueFrom(typed)).toBe(value);
    expect(typedFrom(value)).toBe(typed);
  }
});

test("keys under other names aren't kept either, and what only sounds like one is", () => {
  const random = "9f8e7d6c5b4a39281706f5e4d3c2b1a0";
  for (const pair of ["api_token=a1", "subscription-key=zz", "apiKey=a", "client_secret=a", "sig=a", `project_key=${random}`, "q=hf_abcdefghijklmnop"]) {
    expect(splitAddress(`https://x.example/a?${pair}`)).toMatchObject({ always: [], keys: [pair.split("=")[0]] });
  }
  for (const pair of ["sort_key=created_at", "max_tokens=200", "token_type=bearer", "monkey=b", "session=5"]) {
    expect(splitAddress(`https://x.example/a?${pair}`)).toMatchObject({ always: [pair.split("=")], keys: [] });
  }
});
