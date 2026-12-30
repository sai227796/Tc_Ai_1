import React, { useState, useEffect, useRef } from "react";
import Chart from "chart.js/auto";
import { api } from "./api";
const sum = (a) => a.reduce((x, y) => x + y, 0);
const avg = (a) => (a.length ? (sum(a) / a.length).toFixed(1) : "—");
const percent = (a, b) => (b ? Math.round((100 * a) / b) + "%" : "—");
const rate = (a) =>
  percent(sum(a.map((x) => x.passed)), sum(a.map((x) => x.total)));
function Plot({ title, type, labels, values }) {
  const ref = useRef();
  useEffect(() => {
    let chart = new Chart(ref.current, {
      type,
      data: {
        labels,
        datasets: values.map(([label, data], i) => ({
          label,
          data,
          borderColor: i ? "#51c8c2" : "#996cff",
          backgroundColor:
            type === "doughnut"
              ? labels.map((_, j) => "hsl(" + j * 79 + " 70% 63%)")
              : i
                ? "#51c8c2"
                : "#996cff",
        })),
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: "#9597b5" } } },
      },
    });
    return () => chart.destroy();
  });
  return (
    <div className="card">
      {title}
      <div style={{ height: 240 }}>
        <canvas ref={ref} />
      </div>
    </div>
  );
}
export default function Analytics() {
  const [data, set] = useState([]),
    [filter, F] = useState({}),
    [error, E] = useState("");
  useEffect(() => {
    api("analytics")
      .then(set)
      .catch((e) => E(e.message));
  }, []);
  let rows = data
    .filter(
      (x) =>
        x.rounds.length &&
        ["language", "difficulty"].every(
          (k) => !filter[k] || x[k] === filter[k],
        ) &&
        (!filter.from || x.date.slice(0, 10) >= filter.from) &&
        (!filter.to || x.date.slice(0, 10) <= filter.to),
    )
    .sort((a, b) => a.date.localeCompare(b.date));
  const final = (x) => x.rounds.at(-1),
    verified = (x) => final(x).status.startsWith("Verified");
  const first = rows.map((x) => x.rounds[0]),
    last = rows.map(final),
    times = rows.flatMap((x) => x.rounds.flatMap((r) => r.times));
  const langs = [...new Set(rows.map((x) => x.language))],
    levels = ["Easy", "Medium", "Hard"],
    count = rows.filter(verified).length;
  return (
    <section className="panel">
      <div className="tools">
        {["language", "difficulty"].map((k) => (
          <select
            key={k}
            onChange={(e) => F({ ...filter, [k]: e.target.value })}
          >
            <option value="">All · {k}</option>
            {[...new Set(data.map((x) => x[k]))].map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
        ))}
        {["from", "to"].map((k) => (
          <label key={k}>
            {k}
            <input
              type="date"
              onChange={(e) => F({ ...filter, [k]: e.target.value })}
            />
          </label>
        ))}
      </div>
      {!rows.length ? (
        <div className="card">
          {error ||
            "No coding attempts to show. Generate a solution in chat to see its results here."}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            {Object.entries({
              "Coding attempts": rows.length,
              Verified: count,
              "Success rate": percent(count, rows.length),
              Tokens: sum(rows.map((x) => x.tokens)),
              "Initial pass rate": rate(first),
              "Final pass rate": rate(last),
              "Mean runtime (ms)": avg(times),
              "Mean revisions": avg(rows.map((x) => x.rounds.length - 1)),
            }).map(([k, v]) => (
              <div key={k} className="card">
                {k}
                <strong>{v}</strong>
              </div>
            ))}
          </div>
          <div className="grid md:grid-cols-2 gap-3">
            <Plot
              title="Languages"
              type="doughnut"
              labels={langs}
              values={[
                [
                  "Attempts",
                  langs.map((l) => rows.filter((x) => x.language === l).length),
                ],
              ]}
            />
            <Plot
              title="Difficulty"
              type="bar"
              labels={levels}
              values={["Attempts", "Verified"].map((n, i) => [
                n,
                levels.map(
                  (l) =>
                    rows.filter(
                      (x) => x.difficulty === l && (!i || verified(x)),
                    ).length,
                ),
              ])}
            />
          </div>
          <Plot
            title="Tests passed by attempt (%)"
            type="line"
            labels={rows.map((_, i) => i + 1)}
            values={[first, last].map((a, i) => [
              i ? "Final" : "Initial",
              a.map((x) => (x.total ? (100 * x.passed) / x.total : null)),
            ])}
          />
          <h3>Recent verification activity</h3>
          {rows
            .slice(-10)
            .reverse()
            .map((x) => (
              <div className="card" key={x.date}>
                {x.date.slice(0, 10)} · {x.language} · {x.prompt}
                <br />
                {final(x).status} · {x.rounds[0].passed} → {final(x).passed}{" "}
                passed
              </div>
            ))}
        </>
      )}
    </section>
  );
}
