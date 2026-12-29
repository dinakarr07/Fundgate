// Applies the migrations to a real Postgres engine (PGlite) and tries to break isolation.
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { PGlite } from "@electric-sql/pglite";

const dir = new URL(".", import.meta.url);
const db = new PGlite();
for (const f of readdirSync(dir).filter((f) => f.endsWith(".sql")).sort())
  await db.exec(readFileSync(new URL(f, dir), "utf8"));

const as = (fund, sql) => db.transaction(async (tx) => {
  await tx.exec("SET LOCAL ROLE fundgate_app");
  if (fund) await tx.query("SELECT set_config('app.fund', $1, true)", [fund]);
  return tx.query(sql);
});
await db.exec(`INSERT INTO members VALUES
  ('harbor','H-1','A','a@example.com','1980-01-01','x'),
  ('lakeside','L-1','B','b@example.com','1980-01-01','x')`);

const checks = {
  "a fund sees only its own members": async () => {
    const { rows } = await as("harbor", "SELECT member_id FROM members");
    assert.deepEqual(rows, [{ member_id: "H-1" }]);
  },
  "no fund set means no rows": async () =>
    assert.equal((await as(null, "SELECT * FROM members")).rows.length, 0),
  "a fund can't update another fund's member": async () =>
    assert.equal((await as("harbor",
      "UPDATE members SET email='x' WHERE member_id='L-1'")).affectedRows, 0),
  "a fund can't write rows for another fund": () => assert.rejects(as("harbor",
    "INSERT INTO session_locks (fund, session_id, source) VALUES ('lakeside','s','x')"),
    /row-level security/),
  "the audit log can't be edited": async () => {
    await as("harbor", "INSERT INTO audit_log VALUES ('harbor',0,'{}','0','h')");
    await assert.rejects(as("harbor", "UPDATE audit_log SET hash='z'"), /permission denied/);
    await assert.rejects(as("harbor", "DELETE FROM audit_log"), /permission denied/);
  },
  "a session lock can't be cleared": () =>
    assert.rejects(as("harbor", "DELETE FROM session_locks"), /permission denied/),
};
for (const [name, check] of Object.entries(checks)) { await check(); console.log("ok", name); }
