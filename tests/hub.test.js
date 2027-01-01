import { test } from "node:test";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";
import { movies, publicMovie } from "../src/movies.js";
import { musicRow, compareMusic } from "../web/music.js";

const request = (query = "", method = "GET") =>
  new Request("https://example.invalid/api/movies" + query, { method });

test("migration is repeatable and starts empty; categories and delivery are constrained", async () => {
  const db = new DatabaseSync(":memory:");
  try {
    const ddl = readFileSync(
      new URL("../migrations/0001_movies.sql", import.meta.url),
      "utf8",
    );
    db.exec(ddl);
    db.exec(ddl);
    db.exec(
      readFileSync(
        new URL("../migrations/0002_movie_monitor.sql", import.meta.url),
        "utf8",
      ),
    );
    const env = {
      MOVIES_DB: {
        prepare(sql) {
          const stmt = db.prepare(sql);
          const bind = (...args) => ({
            all: async () => ({ results: stmt.all(...args) }),
          });
          return { ...bind(), bind };
        },
      },
    };
    assert.deepEqual(await (await movies(request(), env)).json(), {
      items: [],
    });
    const insert = db.prepare(
      "INSERT INTO movie_sources VALUES (?,?,?,?,?,?,?)",
    );
    for (const category of ["single", "multi", "local", "site", "live"]) {
      const upstream = ["local", "site"].includes(category);
      insert.run(
        category,
        category,
        category,
        upstream ? "upstream" : "import",
        "https://example.invalid/import",
        "https://example.invalid/source",
        Number(category === "live"),
      );
      const response = await movies(request("?category=" + category), env);
      const { items } = await response.json();
      assert.equal(items.length, 1);
      assert.equal(items[0].warn, category === "live");
      assert.equal(
        items[0].url,
        upstream
          ? "https://example.invalid/source"
          : "https://example.invalid/import",
      );
      assert(!("import_url" in items[0]));
    }
    assert.throws(() =>
      insert.run(
        "bad",
        "bad",
        "local",
        "import",
        "https://example.invalid/",
        null,
        0,
      ),
    );
    assert.equal((await movies(request("?category=bad"), env)).status, 400);
    assert.equal((await movies(request("", "POST"), env)).status, 405);
    assert.equal((await movies(request(), {})).status, 503);
  } finally {
    db.close();
  }
});
test("invalid movie destinations are not published", () => {
  for (const import_url of [
    "javascript:void(0)",
    "https://user@example.invalid",
    "data:,",
    "file:///bad",
  ]) {
    assert.equal(
      publicMovie({ category: "live", delivery: "import", import_url }),
      null,
    );
  }
});
test("availability, risk, latency and missing values", () => {
  const rows = [
    musicRow({ name: "missing" }),
    musicRow(
      { name: "slow" },
      { status: "available", latency_ms: { proxy: 210 } },
    ),
    musicRow(
      { name: "fast" },
      { status: "partial", latency_ms: { proxy: 30 } },
    ),
    musicRow(
      { name: "blocked" },
      { status: "available", security: { risk: "high" } },
    ),
  ];
  assert.equal(rows[3].warn, true);
  assert.equal(rows[0].ms, null);
  assert.deepEqual(
    rows.sort(compareMusic("status")).map((r) => r.name),
    ["slow", "fast", "missing", "blocked"],
  );
  assert.deepEqual(
    rows.sort(compareMusic("latency")).map((r) => r.ms),
    [30, 210, null, null],
  );
});
