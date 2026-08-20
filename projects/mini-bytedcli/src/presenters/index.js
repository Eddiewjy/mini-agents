"use strict";
// Presenter layer — mirrors bytedcli src/presenters/*.
// Pure text rendering, invoked by handlers only in text mode.

function renderPagedTable(title, columns, rows, meta) {
  const widths = columns.map((c, i) =>
    Math.max(c.length, ...rows.map((r) => String(r[i] ?? "").length), 0),
  );
  const line = (cells) => cells.map((c, i) => String(c ?? "").padEnd(widths[i])).join("  ");
  console.log(`\n${title}`);
  console.log(line(columns));
  console.log(widths.map((w) => "-".repeat(w)).join("  "));
  for (const row of rows) console.log(line(row));
  if (meta) {
    console.log(
      `\nPage ${meta.page} · ${rows.length}/${meta.total} rows · size ${meta.size}`,
    );
  }
}

module.exports = { renderPagedTable };
