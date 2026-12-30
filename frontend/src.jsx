import React, {
  useState as state,
  useEffect as effect,
  useRef,
  lazy,
  Suspense,
} from "react";
import { createRoot } from "react-dom/client";
import {
  ShieldCheck,
  Plus,
  PanelLeft,
  ChartNoAxesCombined,
  SquareTerminal,
  History,
  Sun,
  Moon,
  Settings,
  Info,
  MessageSquare,
  Trash2,
  Pencil,
  Paperclip,
  ArrowUp,
  Square,
  CodeXml,
  Bug,
  Repeat2,
  Network,
  Layers,
  ChevronDown,
  Globe,
  Braces,
  Zap,
  Sparkles,
  X,
  FileCode2,
  LoaderCircle,
} from "lucide-react";
import { motion } from "framer-motion";
import Markdown from "react-markdown";
import { api, stream, langs } from "./api";
import bot from "./bot.svg";
import "./style.css";
const Studio = lazy(() => import("./Studio"));
const Analytics = lazy(() => import("./Analytics"));
const examples = [
  [
    Braces,
    "Generate Python code",
    "Write a Python program to generate the Fibonacci sequence.",
  ],
  [Network, "Linked list in Java", "Implement a linked list in Java."],
  [Layers, "Tower of Hanoi in C++", "Solve Tower of Hanoi in C++."],
  [Bug, "Debug my code", "Find and explain the errors in this code:\n"],
  [
    Zap,
    "Optimize an algorithm",
    "Optimize this algorithm and explain the complexity:\n",
  ],
  [Repeat2, "Convert Python to Java", "Convert this Python code into Java:\n"],
];
function App() {
  const [page, go] = state("Chat"),
    [open, toggle] = state(innerWidth > 810),
    [light, theme] = state(localStorage.theme === "light"),
    [items, list] = state([]),
    [id, select] = state(null),
    [health, status] = state({}),
    [prompt, edit] = state(""),
    [lang, choose] = state("Auto Detect"),
    [file, attach] = state(null),
    [pending, busy] = state(""),
    [steps, track] = state([]),
    [partial, write] = state(""),
    [error, warn] = state(""),
    [program, load] = state({ language: "Python", code: "" }),
    [cases, tests] = state([]);
  const abort = useRef(),
    input = useRef(),
    bottom = useRef();
  let current = items.find((i) => i.id === id);
  const refresh = () =>
    api("history")
      .then(list)
      .catch((e) => warn(e.message));
  const check = () =>
    api("health")
      .then(status)
      .catch((e) => warn(e.message));
  effect(() => {
    refresh();
    check();
    if (import.meta.env.VITE_CLOUD === "1" && sessionStorage.aiJob) {
      abort.current = new AbortController();
      busy("Resuming your question");
      watchJob(sessionStorage.aiJob, abort.current.signal)
        .then(async key => { await refresh(); select(key); })
        .catch(e => warn(e.message))
        .finally(() => { busy(""); write(""); });
    }
  }, []);
  effect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [pending, partial, steps, id, items]);
  function nav(name, chat = null) {
    if (pending) return;
    go(name);
    warn("");
    select(chat);
    edit("");
    attach(null);
    tests([]);
    if (innerWidth <= 810) toggle(false);
    if (name === "Settings") check();
  }
  async function change(item, remove) {
    const title = remove
      ? confirm("Delete this conversation?")
      : window.prompt("Conversation name", item.title)?.trim();
    if (!title) return;
    try {
      await api(
        "history/" + item.id,
        remove ? undefined : { title },
        remove ? "DELETE" : "PATCH",
      );
      if (remove && id === item.id) nav("Chat");
      await refresh();
    } catch (e) {
      warn(e.message);
    }
  }
  async function watchJob(id, signal) {
    sessionStorage.aiJob = id;
    let retries = 0;
    try {
      while (true) {
        const r = await fetch("/api/jobs/" + id, { signal, cache: "no-store" })
          .catch(e => { if (signal.aborted) throw e; return null; });
        if ((!r || r.status >= 500) && retries++ < 5) {
          await new Promise(resolve => setTimeout(resolve, Math.min(12000, 1000 * 2 ** retries)));
          continue;
        }
        if (!r || r.status >= 500) throw Error("Connection lost. Reload to resume.");
        if (!r.ok) {
          sessionStorage.removeItem("aiJob");
          throw Error("Job unavailable or session expired.");
        }
        retries = 0;
        const state = await r.json();
        track(state.stages);
        write(state.partial);
        if (state.state === "done" || state.state === "error") {
          sessionStorage.removeItem("aiJob");
          if (state.state === "error") throw Error(state.result);
          return state.result;
        }
        await new Promise(resolve => setTimeout(resolve, 3000));
      }
    } finally {
      if (signal.aborted) {
        sessionStorage.removeItem("aiJob");
        await fetch("/api/jobs/" + id, { method: "DELETE" }).catch(() => {});
      }
    }
  }
  async function send(text = prompt) {
    if (!text.trim() || pending) return;
    let question =
      text + (file ? "\nFile " + file.name + "\n" + file.content : "");
    abort.current = new AbortController();
    busy(question);
    track([]);
    write("");
    warn("");
    edit("");
    try {
      const r = await api(
        "chat",
        { prompt: question, id, language: lang, cases },
        "POST",
        abort.current.signal,
      );
      const key = r.status === 202
        ? await watchJob((await r.json()).job, abort.current.signal)
        : await stream(r, (event, data) =>
        event === "stage" ? track((a) => [
          ...(a.at(-1)?.startsWith("Waiting for sandbox") ? a.slice(0, -1) : a),
          data,
        ]) : write((a) => a + data),
      );
      await refresh();
      select(key);
      attach(null);
      tests([]);
    } catch (e) {
      edit(text);
      warn(e.name === "AbortError" ? "Generation stopped." : e.message);
    } finally {
      busy("");
      write("");
    }
  }
  function fill(value) {
    edit(value);
    requestAnimationFrame(() => input.current?.focus());
  }
  const ask = (value) => {
    nav("Chat", id);
    fill(value);
  };
  const play = (p) => {
    load(p);
    nav("Code Playground", id);
  };
  const studioProps = { ask, play, send, program, health, tests, light };
  const welcome = !current && !pending;
  const composer = (
    <div className="composer">
      {file && (
        <button onClick={() => attach(null)}>
          <FileCode2 />
          {file.name}
          <X />
        </button>
      )}
      {cases.length > 0 && (
        <button onClick={() => tests([])}>
          {cases.length} custom test(s)
          <X />
        </button>
      )}
      <textarea
        ref={input}
        aria-label="Programming question"
        placeholder="Ask a coding question or paste your code..."
        value={prompt}
        onChange={(e) => edit(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            send();
          }
        }}
      />
      <div className="flex items-center gap-3">
        <label className="clip" title="Attach source file">
          <Paperclip />
          <input
            hidden
            type="file"
            onChange={async (e) => {
              const f = e.target.files[0];
              e.target.value = "";
              if (!f) return;
              if (
                f.size > 50000 ||
                !/[.](py|java|c|cpp|h|js|ts|jsx|tsx|cs|go|rs|php|rb|kt|swift|sql|html|css|txt)$/i.test(
                  f.name,
                )
              )
                return warn("Choose a source file up to 50 KB.");
              try {
                attach({ name: f.name, content: await f.text() });
                warn("");
              } catch {
                warn("Cannot read file.");
              }
            }}
          />
        </label>
        <label className="selector">
          <Globe />
          <select
            aria-label="Language"
            value={lang}
            onChange={(e) => choose(e.target.value)}
          >
            {["Auto Detect", ...langs].map((l) => (
              <option key={l}>{l}</option>
            ))}
          </select>
          <ChevronDown />
        </label>
        <button
          className="send"
          aria-label={pending ? "Stop" : "Send"}
          onClick={() => (pending ? abort.current.abort() : send())}
        >
          {pending ? <Square /> : <ArrowUp />}
        </button>
      </div>
    </div>
  );
  return (
    <div className={"app " + (light ? "light " : "") + (open ? "open" : "")}>
      {open && <div className="veil" onClick={() => toggle(false)} />}
      <aside>
        <div className="brand">
          <span>
            <ShieldCheck />
          </span>
          TrustCode <b>AI</b>
        </div>
        <button className="new" onClick={() => nav("Chat")}>
          <Plus /> New Chat
        </button>
        {[
          [SquareTerminal, "Code Playground"],
          [ChartNoAxesCombined, "Analytics Dashboard"],
        ].map(([I, n]) => (
          <button
            className={page === n ? "active" : ""}
            key={n}
            onClick={() => nav(n)}
          >
            <I />
            {n}
          </button>
        ))}
        <div className="history">
          <h5>
            <History />
            Chat History
          </h5>
          {!items.length && <small>No conversations yet</small>}
          {items.map((i) => (
            <div
              key={i.id}
              className={"record " + (id === i.id ? "active" : "")}
            >
              <button onClick={() => nav("Chat", i.id)}>
                <MessageSquare />
                <span className="truncate">{i.title}</span>
              </button>
              <button title="Rename" onClick={() => change(i)}>
                <Pencil />
              </button>
              <button title="Delete" onClick={() => change(i, true)}>
                <Trash2 />
              </button>
            </div>
          ))}
        </div>
        <button onClick={() => nav("About TrustCode AI")}>
          <Info />
          About TrustCode AI
        </button>
        <button onClick={() => nav("Settings")}>
          <Settings />
          Settings
        </button>
        <button
          onClick={() => {
            localStorage.theme = light ? "dark" : "light";
            theme(!light);
          }}
        >
          {light ? <Moon /> : <Sun />}
          {light ? "Dark" : "Light"} mode
        </button>
      </aside>
      <main>
        <header>
          <button aria-label="Toggle sidebar" onClick={() => toggle(!open)}>
            <PanelLeft />
          </button>
          <span className="truncate">
            {page === "Chat" ? current?.title || "New Chat" : page}
          </span>
          <button className="model" onClick={() => nav("Settings")}>
            <Sparkles />
            TrustCode AI
            <ChevronDown />
          </button>
        </header>
        <div className="scroll">
          <Suspense fallback={<LoaderCircle className="spin" />}>
            {page === "Chat" ? (
              welcome ? (
                <motion.section
                  className="welcome"
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                >
                  <img src={bot} alt="TrustCode robot" />
                  <h1>
                    What can I help you <em>code?</em>
                  </h1>
                  <p>Generate. Verify. Refine. Code with Confidence.</p>
                  {composer}
                  {error && <div className="error">{error}</div>}
                  <div className="examples">
                    {examples.map(([I, n, t], i) => (
                      <button key={n} onClick={() => fill(t)}>
                        <i className={"tone" + i}>
                          <I />
                        </i>
                        {n}
                      </button>
                    ))}
                  </div>
                </motion.section>
              ) : (
                <section className="thread">
                  {current?.messages.map((m) => (
                    <article key={m.date}>
                      <pre className="question">{m.prompt}</pre>
                      <h3>
                        <ShieldCheck />
                        TrustCode AI
                      </h3>
                      {m.answer ? (
                        <Markdown>{m.answer}</Markdown>
                      ) : (
                        <Studio {...studioProps} message={m} />
                      )}
                    </article>
                  ))}
                  {pending && (
                    <>
                      <pre className="question">{pending}</pre>
                      {steps.map((s, i) => (
                        <div className="step" key={i}>
                          {i === steps.length - 1 ? (
                            <LoaderCircle className="spin" />
                          ) : (
                            <ShieldCheck />
                          )}
                          {s}
                        </div>
                      ))}
                      <Markdown>{partial}</Markdown>
                    </>
                  )}
                  <div ref={bottom} />
                </section>
              )
            ) : page === "Code Playground" ? (
              <Studio {...studioProps} />
            ) : page === "Analytics Dashboard" ? (
              <Analytics />
            ) : (
              <section className="panel">
                <h2>{page}</h2>
                {page === "Settings" ? (
                  <>
                    <h3>Model and services</h3>
                    <p>
                      AI assistant ·{" "}
                      {health.gemini
                        ? "Key configured"
                        : health.cloud ? "Awaiting private server configuration" : "Set the API key in .env and restart"}
                    </p>
                    <p>Database · {health.database || "Unavailable"}</p>
                    <p>
                      Isolated execution ·{" "}
                      {health.cloud ? "On demand" : health.docker ? "Ready" : "Unavailable"}
                    </p>
                    <p>
                      Semantic comparison ·{" "}
                      {health.semantic ? "Enabled" : "Disabled"}
                    </p>
                    <button onClick={check}>Refresh status</button>
                    <h3>Preferred language</h3>
                    <select
                      value={lang}
                      onChange={(e) => choose(e.target.value)}
                    >
                      {["Auto Detect", ...langs].map((l) => (
                        <option key={l}>{l}</option>
                      ))}
                    </select>
                  </>
                ) : (
                  <>
                    <p>
                      TrustCode AI pairs a Student Agent with a Tutor Agent. A
                      separate sandbox checks supported programs against
                      test cases. AI expectations can be wrong.
                    </p>
                    <p>
                      Confidence combines pass rate (60), distinct inputs (10),
                      test variety (5), syntax (10), clean diagnostics (5) and
                      review (10). It is a heuristic, never a guarantee.
                    </p>
                    <p>
                      Questions, attached source and recent context go to
                      the external AI provider. Keep secrets out of prompts. Conversations are
                      stored locally.
                    </p>
                  </>
                )}
              </section>
            )}
          </Suspense>
        </div>
        {!(welcome && page === "Chat") && error && (
          <div className="error">{error}</div>
        )}
        {page === "Chat" && !welcome && <div className="dock">{composer}</div>}
        {page === "Chat" && (
          <footer>
            <ShieldCheck />
            AI can make mistakes. Always review generated code.
          </footer>
        )}
      </main>
    </div>
  );
}
function BrowserSession() {
  const [access, grant] = state(null);
  effect(() => {
    fetch("/api/session", { method: "POST", cache: "no-store" })
      .then(r => grant(r.ok)).catch(() => grant(false));
  }, []);
  if (access === null) return <p>Connecting to TrustCode AI…</p>;
  if (access) return <App />;
  return <p role="alert">Unable to start a session. <button onClick={() => location.reload()}>Retry</button></p>;
}
createRoot(document.getElementById("root")).render(import.meta.env.VITE_CLOUD === "1" ? <BrowserSession /> : <App />);
