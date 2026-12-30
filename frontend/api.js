export async function api(path, body, method = body ? "POST" : "GET", signal, progress) {
  const r = await fetch("/api/" + path, {
    method,
    headers: { "Content-Type": "application/json", ...(path === "chat" && import.meta.env.VITE_CLOUD === "1" ? {Prefer: "respond-async"} : {}), ...(path === "execute" && import.meta.env.VITE_CLOUD === "1" ? {Accept: "text/event-stream"} : {}) },
    body: JSON.stringify(body),
    signal: signal || AbortSignal.timeout(295000),
  });
  if (!r.ok) {
    let msg = (await r.json().catch(() => ({}))).detail;
    throw Error(
      typeof msg === "string" ? msg : "Check your input or backend connection.",
    );
  }
  if (path === "execute" && r.headers.get("content-type")?.includes("text/event-stream"))
    return stream(r, (_, data) => progress?.(data));
  return path === "chat" ? r : r.json();
}
export async function stream(r, receive) {
  let buffer = "";
  for await (const piece of r.body.pipeThrough(new TextDecoderStream())) {
    buffer += piece;
    let parts = buffer.split("\n\n");
    buffer = parts.pop();
    for (let part of parts) {
      let { event, data } = JSON.parse(part.slice(6));
      if (event === "error") throw Error(data);
      if (event === "done") return data;
      receive(event, data);
    }
  }
  throw Error("Connection interrupted.");
}
export const langs =
  "Python Java C C++ JavaScript TypeScript C# Go Rust PHP Ruby Kotlin Swift SQL HTML CSS".split(
    " ",
  );
export const language = (l) =>
  ({ "C++": "cpp", "C#": "csharp" })[l] || l.toLowerCase();
