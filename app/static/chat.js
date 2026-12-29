import { FEELINGS, api, bubble, count, el, money } from "./common.js";

const $ = (id) => document.getElementById(id);
const STARTERS = ["What is the AI FDE Accelerator and what does it cost?", "When does the next cohort start?", "Find AI Engineer jobs"];
let current = null; // open chat id
let busy = false;

function note(message = "") { $("note").textContent = message; $("note").hidden = !message; }
function fail(error) { if (error.status === 401) showLogin(); else note(error.message); }

function showLogin() { $("app").hidden = true; $("login").hidden = false; }
$("login").onsubmit = async (event) => {
  event.preventDefault();
  const out = $("login-note"), action = event.submitter?.value || "login";
  out.hidden = true;
  try {
    const result = await api(action, "POST", { email: $("email").value, password: $("password").value });
    if (result.ok) { $("password").value = ""; return start(); }
    out.textContent = result.message;
  } catch (error) { out.textContent = error.message; }
  out.hidden = false;
};

async function showMe() {
  const me = await api("me");
  const link = (text, run) => el("button", { onclick: run }, text);
  $("me").replaceChildren(el("div", {}, me.email));
  if (me.resume) $("me").append(el("div", {}, "Resume: " + me.resume), link("Delete resume details", async () => {
    try { await api("resume", "DELETE"); await showMe(); } catch (e) { fail(e); }
  }));
  if (me.admin) $("me").append(link("Dashboard", () => { location.href = "/dashboard"; }));
  $("me").append(link("Sign out", async () => { await api("logout", "POST"); location.reload(); }));
}

async function showList() {
  const chats = await api("conversations");
  const opened = chats.find((c) => c.id === current);
  if (opened) $("title").textContent = opened.title;
  $("list").replaceChildren(...chats.map((c) => el("div", { class: "chat" + (c.id === current ? " on" : "") },
    el("button", { onclick: () => open(c.id) }, c.title),
    el("button", { class: "del", "aria-label": "Delete chat: " + c.title, title: "Delete chat", onclick: () => remove(c) }, "✕"))));
}

async function remove(chat) {
  if (busy || !confirm(`Delete "${chat.title}"? This cannot be undone.`)) return;
  try {
    await api("conversations/" + chat.id, "DELETE");
    if (chat.id === current) blank();
    await showList();
  } catch (error) { fail(error); }
}

function blank() {
  current = null;
  note();
  $("title").textContent = "Alumnx assistant";
  $("total").textContent = "Usually replies in a few seconds";
  $("log").replaceChildren(el("div", { id: "hello" }, el("b", {}, "Hi! How can I help?"),
    el("div", {}, "Ask about Alumnx, or attach your resume with 📎 to see matching jobs."),
    ...STARTERS.map((s) => el("button", { onclick: () => ask(s) }, s))));
  $("app").classList.remove("side");
}

function rating(m) {
  if (m.role !== "assistant") return [];
  return Object.entries(FEELINGS).map(([value, text]) => el("button", {
    class: "rate", "aria-pressed": String(m.feedback.human === value),
    onclick: async (event) => {
      const buttons = event.currentTarget.parentElement.querySelectorAll(".rate"), chosen = event.currentTarget;
      try {
        await api(`messages/${m.id}/feedback`, "POST", { value });
        m.feedback.human = value;
        buttons.forEach((b) => b.setAttribute("aria-pressed", String(b === chosen)));
      } catch (error) { fail(error); }
    },
  }, text));
}

function show(view) {
  $("log").replaceChildren(...view.messages.map((m) => bubble(m, rating)));
  $("total").textContent = `This chat: ${count(view.usage.input + view.usage.output)} tokens · ${money(view.usage.cost)} estimated`;
  $("log").scrollTop = $("log").scrollHeight;
}

async function open(id) {
  if (busy) return;
  try {
    const view = await api("conversations/" + id);
    current = id;
    note();
    $("title").textContent = view.title;
    show(view);
    $("app").classList.remove("side");
    await showList();
  } catch (error) { fail(error); }
}

// Shows the user's message at once, sends it, then shows the reply.
async function exchange(preview, waiting, send) {
  if (busy) return false;
  busy = true;
  note();
  $("send").disabled = $("clip").disabled = true;
  $("hello")?.remove();
  const mine = bubble({ role: "user", text: preview, created_at: new Date() });
  const typing = el("div", { class: "m" }, el("p", {}, waiting));
  $("log").append(mine, typing);
  $("log").scrollTop = $("log").scrollHeight;
  let ok = false;
  try {
    if (!current) current = (await api("conversations", "POST")).id;
    const id = current, view = await send(id);
    show(view);
    ok = true;
    // Labels and summary run now, without making the user wait. Only the totals need refreshing.
    api(`messages/${view.reply_id}/after`, "POST").then((after) => {
      if (current === id && !busy && after.usage)
        $("total").textContent = `This chat: ${count(after.usage.input + after.usage.output)} tokens · ${money(after.usage.cost)} estimated`;
    }).catch(() => {});
  } catch (error) { mine.remove(); typing.remove(); fail(error); }
  busy = false;
  $("send").disabled = $("clip").disabled = false;
  if (ok) await Promise.all([showList(), showMe()]).catch(fail);
  return ok;
}

async function ask(text) {
  text = text.trim();
  if (!text || busy) return;
  $("text").value = "";
  resize();
  if (!(await exchange(text, "typing…", (id) => api(`conversations/${id}/messages`, "POST", { text })))) $("text").value = text;
  $("text").focus();
}

function resize() { $("text").style.height = "auto"; $("text").style.height = $("text").scrollHeight + 2 + "px"; }
$("text").oninput = resize;
$("text").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask($("text").value); } };
$("form").onsubmit = (e) => { e.preventDefault(); ask($("text").value); };
$("clip").onclick = () => $("file").click();
$("file").onchange = async () => {
  const file = $("file").files[0];
  $("file").value = "";
  if (!file) return;
  if (file.size > 4 * 1024 * 1024) return note("That file is too big. Please upload one under 4 MB.");
  const data = new FormData();
  data.append("file", file);
  await exchange("Resume uploaded", "Reading your resume and searching jobs…", (id) => api(`conversations/${id}/resume`, "POST", data));
};
$("new").onclick = () => { if (!busy) { blank(); showList().catch(fail); $("text").focus(); } };
$("menu").onclick = () => $("app").classList.add("side");

async function start() {
  try { await showMe(); } catch (error) { if (error.status !== 401) alert(error.message); return showLogin(); }
  $("login").hidden = true;
  $("app").hidden = false;
  blank();
  await showList().catch(fail);
}
start();
