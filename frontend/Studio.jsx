import React, { useState } from "react";
import Editor, { DiffEditor, loader } from "@monaco-editor/react";
import * as monaco from "monaco-editor/esm/vs/editor/editor.api.js";
import "monaco-editor/esm/vs/basic-languages/monaco.contribution.js";
import Worker from "./worker.js?worker";
import { api, language, langs } from "./api";
import { Play, Copy, Download, ShieldCheck, ShieldAlert } from "lucide-react";
import Markdown from "react-markdown";
self.MonacoEnvironment = { getWorker: () => new Worker() };
loader.config({ monaco });
function VerificationSummary({ message }) {
  const result = message.rounds.at(-1),
    rows = result.rows || [];
  const passed = rows.filter((t) => t.passed === true).length;
  const failed = rows.filter((t) => t.passed === false).length;
  const verified =
    rows.length === (result.requested ?? rows.length) &&
    rows.length > 0 &&
    passed === rows.length &&
    result.status === "Verified against executed tests" &&
    !result.error;
  const compiled = ["Java", "C", "C++"].includes(message.language);
  const checks = rows.length
    ? [
        ["Total tests", rows.length],
        ["Passed", passed + "/" + rows.length],
        ["Failed", failed],
        [
          compiled ? "Compilation" : "Syntax check",
          result.syntax ? "Successful" : "Failed",
        ],
        [
          "Execution",
          !result.syntax
            ? "Not completed"
            : rows.some((t) => t.error)
              ? "Error"
              : "Successful",
        ],
        [
          "Execution time",
          rows.reduce((sum, t) => sum + t.ms, 0).toFixed(1) + " ms",
        ],
      ]
    : [];
  return (
    <section
      className={"evidence " + (verified ? "verified" : "pending-evidence")}
      aria-label="Verification summary"
    >
      <h3>
        {verified ? <ShieldCheck /> : <ShieldAlert />}
        {verified ? "Code Verification Successful" : result.status}
      </h3>
      {rows.length > 0 && (
        <>
          <dl>
            {checks.map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          <p>
            {result.status} · {result.score}/100 confidence (heuristic)
          </p>
        </>
      )}
      <p>
        {result.requested > rows.length && <span>Unexecuted or missing results: {result.requested - rows.length} · </span>}
        {!rows.length && <span>No test results available. </span>}
        Automatic corrections: {message.rounds.length - 1} · {message.reason}
      </p>
      {rows.length > 0 && (
        <small>
          Results cover only these inputs. AI-generated expectations may be
          incorrect. Time is summed across the final test cases.
        </small>
      )}
    </section>
  );
}
function Results({ data }) {
  if (!data) return null;
  return (
    <div>
      {data.error && <p className="error">{data.error}</p>}
      {data.warnings && <pre>{data.warnings}</pre>}
      {data.rows?.map((r, i) => (
        <details key={i} open={r.passed !== true}>
          <summary className={r.passed ? "good" : ""}>
            Test {i + 1} ·{" "}
            {r.syntax === false ? "Compilation or syntax failed (not run)" : r.passed === null ? "Executed without comparison" : r.passed ? "Passed" : "Failed"} ·{" "}
            {r.ms} ms · {r.kind} · {r.source || "User"}
          </summary>
          <pre>
            Input: {r.input}
            {"\n"}Expected: {r.expected ?? "Not supplied"}
            {"\n"}Actual: {r.actual}
            {"\n"}
            {r.error}
          </pre>
        </details>
      ))}
    </div>
  );
}
export default function Studio({
  message: m,
  play,
  ask,
  program,
  send,
  tests,
  light,
}) {
  const [source, set] = useState(program.code),
    [lang, choose] = useState(program.language),
    [input, stdin] = useState(program.input || ""),
    [expected, expect] = useState(program.expected || ""),
    [fn, func] = useState(""),
    [result, show] = useState(null),
    [status, setStatus] = useState(""),
    [running, busy] = useState(false),
    [copy, copied] = useState(false),
    [compare, check] = useState(program.compare || false);
  const last = m?.rounds.at(-1),
    code = last?.code || source,
    l = m?.language || lang;
  const props = {
    theme: light ? "vs" : "vs-dark",
    language: language(l),
    height: "410px",
    options: {
      minimap: { enabled: false },
      fontSize: 14,
      automaticLayout: true,
      readOnly: !!m,
      scrollBeyondLastLine: false,
    },
  };
  async function run() {
    setStatus("");
    busy(true);
    show(null);
    try {
      show(
        await api("execute", {
          language: l,
          code,
          function: l === "Python" ? fn : "",
          cases: [{ input, expected: compare || expected ? expected : null }],
        }, "POST", undefined, setStatus),
      );
    } catch (e) {
      show({ error: e.message });
    } finally {
      busy(false);
    }
  }
  const tools = (
    <div className="tools">
      <button
        disabled={!code || running}
        onClick={
          m
            ? () =>
                play({
                  code,
                  language: l,
                  input: last.rows?.[0]?.input,
                  expected: last.rows?.[0]?.expected,
                  compare: !!last.rows?.length,
                })
            : run
        }
      >
        <Play />
        {running ? (status || "Running…") : m ? "Run in playground" : "Run Code"}
      </button>
      <button onClick={() => ask("Optimize this " + l + " code:\n" + code)}>
        Optimize
      </button>
      <button
        onClick={() =>
          ask(
            "Debug this " +
              l +
              " code:\n" +
              code +
              "\n" +
              (result?.rows?.[0]?.error || ""),
          )
        }
      >
        Debug
      </button>
      <button
        onClick={async () => {
          await navigator.clipboard.writeText(code);
          copied(true);
          setTimeout(() => copied(false), 1800);
        }}
      >
        <Copy />
        {copy ? "Copied" : "Copy"}
      </button>
      <button
        onClick={() => {
          const a = document.createElement("a");
          a.href = URL.createObjectURL(new Blob([code]));
          a.download =
            "Main." +
            ({
              Python: "py",
              JavaScript: "js",
              TypeScript: "ts",
              "C#": "cs",
              Kotlin: "kt",
              Ruby: "rb",
              Rust: "rs",
            }[l] || language(l));
          a.click();
          setTimeout(() => URL.revokeObjectURL(a.href), 500);
        }}
      >
        <Download />
        Download
      </button>
    </div>
  );
  if (!m)
    return (
      <section className="panel">
        <div className="tools">
          <select
            aria-label="Editor language"
            value={lang}
            onChange={(e) => {
              choose(e.target.value);
              show(null);
            }}
          >
            {[...new Set([...langs, l])].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
          {tools}
        </div>
        <Editor
          {...props}
          value={source}
          onChange={(v) => {
            set(v || "");
            show(null);
          }}
        />
        {l === "Python" && (
          <input
            placeholder="Optional function name"
            value={fn}
            onChange={(e) => func(e.target.value)}
          />
        )}
        <div className="grid md:grid-cols-2 gap-3">
          <label className="block">
            {fn ? "JSON argument array" : "Standard input"}
            <textarea value={input} onChange={(e) => stdin(e.target.value)} />
          </label>
          <label className="block">
            Expected output
            <textarea
              value={expected}
              onChange={(e) => expect(e.target.value)}
            />
          </label>
        </div>
        <label>
          <input
            type="checkbox"
            checked={compare}
            onChange={(e) => check(e.target.checked)}
          />
          Compare even when expected output is empty
        </label>
        <Results data={result} />
      </section>
    );
  return (
    <div>
      <div className="meta">
        {l} · {m.difficulty} · {m.intent} · {m.tokens} tokens
      </div>
      <VerificationSummary message={m} />
      <Results data={last} />
      <h3>
        {last.status.startsWith("Verified") ? "Solution" : "Unverified code"} ·{" "}
        {l}
      </h3>
      <Editor {...props} value={code} />
      {tools}
      <div className="tools">
        <button onClick={() => ask("Explain this code line by line:\n" + code)}>
          Explain
        </button>
        <button
          onClick={() => {
            const target = prompt("Convert to which language?");
            if (target?.trim())
              ask("Convert this code to " + target + ":\n" + code);
          }}
        >
          Change language
        </button>
        <button
          onClick={() => {
            let input = prompt("Test input");
            if (input === null) return;
            let expected = prompt("Expected output");
            if (expected !== null) {
              ask(
                "Verify and refine this " +
                  l +
                  " solution with my custom test:\n" +
                  code,
              );
              tests([{ input, expected }]);
            }
          }}
        >
          Add custom test
        </button>
        <button onClick={() => send(m.prompt)}>Regenerate</button>
      </div>
      <Markdown>{last.explanation}</Markdown>
      <p>
        Time · {last.time} &nbsp; Space · {last.space}
      </p>
      <details>
        <summary>Sample input and output</summary>
        <pre>{last.sample}</pre>
      </details>
      <Markdown>{last.feedback}</Markdown>
      <details>
        <summary>
          Review history · {m.rounds.length - 1} refinement rounds
        </summary>
        {m.rounds.map((r, i) => (
          <div key={i}>
            <h3>
              {i ? "Revision " + i : "Initial solution"} · {r.passed}/{r.total}{" "}
              passed · {r.score}/100
            </h3>
            <p>{r.review}</p>
            <p>{r.feedback}</p>
            <p>{r.explanation}</p>
            <pre>{r.code}</pre>
            <Results data={r} />
          </div>
        ))}
      </details>
      {m.rounds.length === 1 ? (
        last.status.startsWith("Verified") && <p>No correction required.</p>
      ) : (
        <details>
          <summary>
            Compare initial and final code · {m.rounds[0].passed} →{" "}
            {last.passed} passing
          </summary>
          <DiffEditor
            keepCurrentOriginalModel
            keepCurrentModifiedModel
            onMount={(editor) => {
              const pair = editor.getModel();
              editor.onDidDispose(() =>
                queueMicrotask(() => {
                  pair.original.dispose();
                  pair.modified.dispose();
                }),
              );
            }}
            {...props}
            original={m.rounds[0].code}
            modified={code}
            options={{ ...props.options, renderSideBySide: true }}
          />
        </details>
      )}
    </div>
  );
}
