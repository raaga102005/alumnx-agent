// Shared by the chat and the dashboard. Text is always set as text, never as HTML.
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith("aria-") || k === "class") node.setAttribute(k, v); else node[k] = v;
  }
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== ""));
  return node;
}
export async function api(path, method = "GET", body) {
  const options = { method };
  if (body instanceof FormData) options.body = body;
  else if (body) Object.assign(options, { body: JSON.stringify(body), headers: { "Content-Type": "application/json" } });
  let response;
  try { response = await fetch("/api/" + path, options); } catch { throw new Error("You seem to be offline. Please try again."); }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(typeof data.detail === "string" ? data.detail : "Please check what you entered and try again.");
    error.status = response.status;
    throw error;
  }
  return data;
}
export const money = (n) => "$" + (n >= 1 ? n.toFixed(2) : n.toFixed(4));
export const count = (n) => n.toLocaleString("en-IN");
export const FEELINGS = { happy: "😊 Happy", neutral: "😐 Neutral", not_happy: "🙁 Not happy" };

export function usageTable(usage) {
  const cell = (t, c = "n") => el("td", { class: c }, t);
  const rows = usage.stages.map((s) => el("tr", {}, cell(s.stage, ""), cell(count(s.input)), cell(count(s.output)), cell(money(s.cost))));
  const head = el("tr", {}, el("th", {}, "Stage"), el("th", { class: "n" }, "Input"), el("th", { class: "n" }, "Output"), el("th", { class: "n" }, "Est. cost"));
  return el("details", {}, el("summary", {}, `${count(usage.input + usage.output)} tokens · ${money(usage.cost)}`), el("table", {}, head, ...rows));
}
function jobCard(job) {
  const safe = /^https?:\/\//.test(job.link);
  return el("div", { class: "job" },
    typeof job.score === "number" ? el("span", { class: "fit" }, `${job.score}% fit`) : "",
    el("b", {}, job.title), el("small", {}, [job.company, job.location].filter(Boolean).join(" · ")),
    job.why ? el("div", {}, job.why) : "", job.missing ? el("small", {}, "To build: " + job.missing) : "",
    safe ? el("a", { href: job.link, target: "_blank", rel: "noopener noreferrer" }, "View job") : "");
}
export function bubble(m, extra) {
  const node = el("div", { class: "m " + m.role });
  const [, body, source] = m.text.match(/^([\s\S]*?)(?:\n+(Source: [^\n]+))?$/) || [0, m.text];
  node.append(el("p", {}, body));
  if (source) node.append(el("div", { class: "src" }, source));
  for (const job of m.jobs || []) node.append(jobCard(job));
  const time = m.created_at ? new Date(m.created_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";
  node.append(el("div", { class: "meta" }, ...(extra ? extra(m) : []), el("time", {}, time)));
  if (m.role === "assistant" && m.usage?.stages.length) node.append(usageTable(m.usage));
  return node;
}
