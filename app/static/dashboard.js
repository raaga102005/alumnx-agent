import { FEELINGS, api, bubble, count, el, money } from "./common.js";

const $ = (id) => document.getElementById(id);
const percent = (n, total) => (total ? Math.round((100 * n) / total) + "%" : "0%");

function bars(target, items) { // items: [label, number, text]
  const top = Math.max(1, ...items.map((i) => i[1]));
  target.replaceChildren(...items.map(([label, n, text]) => {
    const bar = el("i");
    bar.style.width = (100 * n) / top + "%";
    return el("div", { class: "bar", title: `${label}: ${text}` }, el("span", {}, label), el("div", {}, bar), el("span", {}, text));
  }));
}
function table(target, heads, rows) { // a head starting with # is a number column
  const cls = heads.map((h) => (h[0] === "#" ? "n" : ""));
  target.replaceChildren(el("tr", {}, ...heads.map((h, i) => el("th", { class: cls[i], scope: "col" }, h.replace("#", "")))),
    ...rows.map((r) => el("tr", {}, ...r.map((c, i) => el("td", { class: cls[i] }, c)))));
}
const feelings = (f) => Object.entries(FEELINGS).filter(([k]) => f[k]).map(([k, t]) => `${t.split(" ")[0]} ${f[k]}`).join("  ") || "–";

function draw(s) {
  const human = Object.values(s.feedback.human).reduce((a, b) => a + b, 0), ai = Object.values(s.feedback.ai).reduce((a, b) => a + b, 0);
  const tiles = [["Conversations", count(s.conversations)], ["Users", count(s.users)], ["Questions", count(s.questions)],
    ["Satisfied (human provided)", human ? percent(s.feedback.human.happy, human) : "–"],
    ["Tokens", count(s.tokens.input + s.tokens.output)], ["Estimated cost", money(s.tokens.cost)]];
  $("tiles").replaceChildren(...tiles.map(([label, value]) => el("div", { class: "card" }, el("b", {}, value), el("span", {}, label))));
  for (const [source, total] of [["human", human], ["ai", ai]])
    bars($(source), Object.entries(FEELINGS).map(([k, t]) => [t, s.feedback[source][k], `${s.feedback[source][k]} (${percent(s.feedback[source][k], total)})`]));
  $("human-sub").textContent = `Buttons users pressed. ${human} of ${s.replies} replies rated.`;
  $("ai-sub").textContent = `Mood inferred by AI from the chat. ${ai} of ${s.replies} replies checked.`;
  bars($("categories"), s.categories.map(([name, n]) => [name, n, String(n)]));
  const top = Math.max(1e-9, ...s.days.map((d) => d.cost));
  $("days").replaceChildren(...s.days.map((d) => {
    const text = `${d.day}: ${money(d.cost)}, ${count(d.input + d.output)} tokens`, column = el("i"), tell = () => { $("tip").textContent = text; };
    column.style.height = (100 * d.cost) / top + "%";
    return el("button", { "aria-label": text, onmouseenter: tell, onfocus: tell }, column);
  }));
  const last = s.days.at(-1);
  $("tip").textContent = last ? `${last.day}: ${money(last.cost)}, ${count(last.input + last.output)} tokens` : "No usage yet";
  table($("stages"), ["Stage", "#Calls", "#Input", "#From cache", "#Output", "#Est. cost"],
    s.stages.map((x) => [x.stage, count(x.calls), count(x.input), count(x.cached), count(x.output), money(x.cost)]));
  table($("chats"), ["Conversation", "User", "#Questions", "Human provided", "AI evaluated", "#Tokens", "#Est. cost"],
    s.chats.map((c) => [el("button", { class: "link", onclick: () => open(c.id) }, c.title), c.user, count(c.questions),
      feelings(c.human), feelings(c.ai), count(c.input + c.output), money(c.cost)]));
}

async function open(id) {
  try {
    const chat = await api("admin/conversations/" + id);
    $("dialog-title").textContent = `${chat.title} · ${chat.user} · ${money(chat.usage.cost)}`;
    $("detail").replaceChildren(...chat.messages.map((m) => bubble(m, () => (m.role === "user" ? [] : [
      m.category ? el("span", {}, m.category) : "", el("span", {}, "Human: " + (FEELINGS[m.feedback.human] || "not rated")),
      el("span", {}, "AI: " + (FEELINGS[m.feedback.ai] || "not checked"))]))));
    $("dialog").showModal();
  } catch (error) { $("state").textContent = error.message; $("state").hidden = false; }
}
$("close").onclick = () => $("dialog").close();

async function load() {
  try {
    draw(await api("admin/stats"));
    $("state").hidden = true;
    $("content").hidden = false;
    if ((await api("admin/label-missing", "POST")).labelled) draw(await api("admin/stats"));
  } catch (error) {
    $("state").replaceChildren(error.message + " ", error.status === 401 ? el("a", { href: "/" }, "Sign in") : "");
    $("state").hidden = false;
  }
}
$("refresh").onclick = load;
load();
