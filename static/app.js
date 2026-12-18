"use strict";
const $ = (id) => document.getElementById(id),
  dialog = document.querySelector("dialog");
const icons = {
  eye: "M2 12Q12 -4 22 12Q12 28 2 12Z M15 12a3 3 0 1 1-6 0a3 3 0 1 1 6 0",
  link: "M10 13a5 5 0 0 0 7 0l4-4a5 5 0 0 0-7-7l-2 2 M14 11a5 5 0 0 0-7 0l-4 4a5 5 0 0 0 7 7l2-2",
  refresh: "M21 4v6h-6 M21 10a9 9 0 1 0 0 5",
};
function icon(key) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"),
    path = document.createElementNS(svg.namespaceURI, "path");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  path.setAttribute("d", icons[key]);
  svg.append(path);
  return svg;
}
document
  .querySelectorAll("[data-icon]")
  .forEach((e) => e.append(icon(e.dataset.icon)));
function node(tag, text, cls = "") {
  const e = document.createElement(tag);
  e.textContent = text;
  e.className = cls;
  return e;
}
let cfg,
  target,
  banks = [],
  visible = [],
  page = 0,
  more = false,
  anchor,
  drag,
  busy = false;
const selected = new Map(),
  channels = {};
function reset(key) {
  channels[key]?.abort();
  channels[key] = new AbortController();
  return channels[key].signal;
}
async function api(path, signal, data) {
  const r = await fetch("/api/" + path, {
    signal,
    ...(data
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Linker": "1" },
          body: JSON.stringify(data),
        }
      : {}),
  });
  const value = await r.json();
  if (!r.ok)
    throw Error(value.message || "Request failed. Refresh the connection.");
  return value;
}
function notice(message = "", action) {
  const n = $("notice");
  n.hidden = !message;
  n.textContent = message;
  if (action) {
    const b = node("button", "Undo");
    b.onclick = action;
    n.append(b);
  }
  if (message) document.querySelector("main").scrollTop = 0;
}
const person = (d) =>
  cfg.people[d.correspondent] ||
  (d.correspondent ? "Correspondent #" + d.correspondent : "No correspondent");
const date = (d) =>
  d
    ? new Date(d + "T12:00").toLocaleDateString("en-GB", {
        day: "numeric",
        month: "short",
        year: "numeric",
      })
    : "No date";
const url = (d) => "documents/" + d.id;
function thumbnail(d) {
  const box = node("div", "", "thumb"),
    img = node("img", ""),
    placeholder = node("small", "Loading…"),
    retry = node("button", "Retry");
  img.alt = "Thumbnail of " + d.title;
  img.loading = "lazy";
  img.draggable = false;
  img.onload = () => placeholder.remove();
  img.onerror = () => box.replaceChildren(retry);
  retry.onclick = (e) => {
    e.stopPropagation();
    box.replaceChildren(placeholder, img);
    img.src = "/api/" + url(d) + "/thumb?v=" + Date.now();
  };
  box.append(placeholder, img);
  img.src = "/api/" + url(d) + "/thumb";
  return box;
}
function card(d, role) {
  const small = ["bank", "pin"].includes(role),
    a = node("article", "", small ? "small" : ""),
    info = node("div", "", "info"),
    eye = node("a", "", "eye");
  a.dataset.id = d.id;
  eye.title = "View PDF in new tab";
  eye.setAttribute("aria-label", eye.title + " · " + d.title);
  eye.href = "/api/" + url(d) + "/preview";
  eye.target = "_blank";
  eye.rel = "noopener noreferrer";
  eye.draggable = false;
  eye.append(icon("eye"));
  eye.onclick = (e) => e.stopPropagation();
  eye.ondragstart = (e) => e.preventDefault();
  info.append(
    node("b", small ? person(d) : d.title),
    node(
      "small",
      small
        ? d.title
        : person(d) + " · " + (cfg.types[d.document_type] || "Untyped"),
    ),
    node("small", date(d.created) + " · " + d.links.length + " linked"),
  );
  if (!small) info.append(node("small", "Added " + date(d.added)));
  if (!small && d.correspondent !== target.correspondent)
    info.append(node("b", "Different correspondent"));
  a.append(thumbnail(d), info, eye);
  if (role === "bank") {
    a.classList.toggle("active", target?.id === d.id);
    const pick = node("button", person(d));
    pick.className = "pick";
    info.firstChild.replaceWith(pick);
    a.onclick = () => choose(d);
  }
  if (role === "pin" || role === "bank") {
    a.ondragover = (e) => {
      if (drag && target?.id === d.id) {
        e.preventDefault();
        a.classList.add("drop");
      }
    };
    a.ondragleave = () => a.classList.remove("drop");
    a.ondrop = (e) => {
      e.preventDefault();
      a.classList.remove("drop");
      if (drag && target?.id === d.id) review(drag, "link");
    };
  }
  if (role === "linked") {
    const remove = node("button", "Remove link");
    remove.onclick = () => review([d], "unlink");
    info.append(remove);
  }
  if (role === "candidate") {
    const check = node("input", "");
    check.type = "checkbox";
    check.setAttribute("aria-label", "Select " + d.title);
    a.append(check);
    a.onclick = (e) => {
      if (e.target.closest("button,a")) return;
      const i = visible.indexOf(d);
      if (e.shiftKey && anchor != null)
        visible
          .slice(Math.min(i, anchor), Math.max(i, anchor) + 1)
          .forEach((x) => selected.set(x.id, x));
      else if (selected.has(d.id)) selected.delete(d.id);
      else selected.set(d.id, d);
      anchor = i;
      sync();
    };
    a.draggable = true;
    a.ondragstart = (e) => {
      if (e.target.closest("button,a")) return e.preventDefault();
      drag = selected.has(d.id) ? [...selected.values()] : [d];
      e.dataTransfer.setData("text/plain", drag.length + " documents");
      $("count").textContent =
        "Dragging " + drag.length + " to the pinned confirmation";
      e.dataTransfer.setDragImage($("count"), 0, 0);
    };
    a.ondragend = () => {
      drag = null;
      document
        .querySelectorAll(".drop")
        .forEach((x) => x.classList.remove("drop"));
      sync();
    };
  }
  return a;
}
function sync() {
  let shown = 0;
  for (const a of $("grid").children) {
    const yes = selected.has(+a.dataset.id);
    a.classList.toggle("chosen", yes);
    a.querySelector("input").checked = yes;
    if (yes) shown++;
  }
  $("count").textContent =
    selected.size +
    " selected" +
    (selected.size > shown ? " · " + (selected.size - shown) + " hidden" : "");
  $("submit").disabled = !target || !selected.size || busy;
  $("clear").disabled = !selected.size;
  $("select").disabled = !visible.length;
}
function showBanks() {
  const q = $("filter").value.toLowerCase(),
    list = banks.filter((d) =>
      (d.title + " " + person(d)).toLowerCase().includes(q),
    );
  $("banks").replaceChildren(...list.map((d) => card(d, "bank")));
  if (!list.length)
    $("banks").textContent = more
      ? "No matches on these pages."
      : "No confirmations found.";
  $("more").hidden = !more;
}
async function loadBanks(first = true) {
  const signal = reset("banks");
  if (first) {
    banks = [];
    page = 0;
    $("banks").textContent = "Loading confirmations…";
  }
  $("more").hidden = true;
  try {
    do {
      const result = await api(
        "banks?scope=" + $("scope").value + "&page=" + (page + 1),
        signal,
      );
      if (signal.aborted) return;
      page++;
      more = result.more;
      banks.push(...result.results);
      showBanks();
    } while (more && $("filter").value.trim());
  } catch (e) {
    if (!signal.aborted) $("banks").textContent = e.message;
  }
}
function clearTarget() {
  reset("target");
  reset("search");
  target = null;
  selected.clear();
  visible = [];
  anchor = null;
  $("pin").hidden = $("workspace").hidden = true;
  $("empty").hidden = false;
  $("grid").replaceChildren();
  sync();
}
async function choose(d, keep = false) {
  if (!keep && target?.id === d.id) {
    document.body.classList.remove("open");
    return;
  }
  if (
    !keep &&
    selected.size &&
    !confirm("Discard this confirmation’s selections?")
  )
    return;
  const saved = keep ? [...selected.values()] : [];
  clearTarget();
  notice();
  document.body.classList.remove("open");
  const signal = reset("target");
  $("empty").textContent = "Loading confirmation…";
  try {
    const current = await api(url(d), signal);
    if (signal.aborted) return;
    target = current;
    banks = banks.map((b) => (b.id === d.id ? current : b));
    showBanks();
    saved
      .filter((x) => !current.links.includes(x.id))
      .forEach((x) => selected.set(x.id, x));
    $("pin").replaceChildren(card(target, "pin"));
    $("pin").hidden = $("workspace").hidden = false;
    $("empty").hidden = true;
    if (!keep) {
      $("span").value = target.created ? String(cfg.days) : "custom";
      $("start").value = $("end").value = target.created || "";
      $("title").value = $("kind").value = $("person").value = "";
    }
    $("person").placeholder = person(target);
    $("warning").textContent = [
      !target.correspondent ? "Choose a correspondent or search by title." : "",
      !target.created
        ? "Missing creation date. Choose custom dates or All dates."
        : "",
    ]
      .join(" ")
      .trim();
    $("linked").replaceChildren();
    $("summary").textContent = "Existing links (" + target.links.length + ")";
    $("existing").open = target.links.length > 0;
    search();
    if (target.links.length) {
      $("linked").textContent = "Loading linked documents…";
      const links = await api(url(target) + "/links", signal);
      if (!signal.aborted)
        $("linked").replaceChildren(...links.map((x) => card(x, "linked")));
    }
  } catch (e) {
    if (!signal.aborted) {
      if (target) $("linked").textContent = e.message;
      else $("empty").textContent = e.message;
    }
  }
}
async function search() {
  if (!target) return;
  const signal = reset("search"),
    span = $("span").value,
    custom = span === "custom";
  $("start").hidden = $("end").hidden = !custom;
  visible = [];
  anchor = null;
  $("grid").replaceChildren();
  sync();
  const params = new URLSearchParams({ span, title: $("title").value });
  if (custom) {
    params.set("start", $("start").value);
    params.set("end", $("end").value);
  }
  if ($("kind").value) params.set("kind", $("kind").value);
  const name = $("person").value.trim();
  if (name) {
    const opt = Array.from($("names").options).find((o) => o.value === name);
    if (!opt) {
      $("matches").textContent = "Choose a correspondent from the list.";
      return;
    }
    params.set("person", opt.dataset.id);
  }
  $("matches").textContent = "Finding documents…";
  try {
    const docs = await api(url(target) + "/candidates?" + params, signal);
    if (signal.aborted) return;
    visible = docs;
    $("grid").replaceChildren(...docs.map((d) => card(d, "candidate")));
    $("matches").textContent = docs.length
      ? "Matching documents (" + docs.length + ")"
      : "No matching documents";
    sync();
  } catch (e) {
    if (!signal.aborted) $("matches").textContent = e.message;
  }
}
async function review(docs, action) {
  if (busy || !target || !docs.length) return;
  busy = true;
  sync();
  const body = {
    target: target.id,
    revision: target.revision,
    ids: docs.map((d) => d.id),
    candidates: Object.fromEntries(docs.map((d) => [d.id, d.revision])),
    action,
  };
  const dry = cfg.mode === "dry",
    label = action === "link" ? "Link documents" : "Remove link";
  $("heading").textContent = (dry ? "Dry run · " : "") + label;
  $("review").textContent = "Checking current relationships…";
  $("confirm").hidden = true;
  $("cancel").disabled = false;
  $("cancel").textContent = "Cancel";
  dialog.oncancel = (e) => {
    if ($("cancel").disabled) e.preventDefault();
  };
  dialog.onclose = () => {
    busy = false;
    sync();
  };
  dialog.showModal();
  const signal = reset("review");
  try {
    const r = await api("relationships", signal, body);
    if (signal.aborted || !dialog.open) return;
    const hidden = docs.filter(
      (d) => !visible.some((x) => x.id === d.id),
    ).length;
    $("review").textContent = [
      target.title + " (#" + target.id + ")",
      person(target),
      docs.length +
        " document(s)" +
        (action === "link" && hidden
          ? " including " + hidden + " hidden by filters"
          : ""),
      ...docs.map((d) => "#" + d.id + " · " + d.title + " · " + person(d)),
      "",
      "Existing IDs  " + (r.existing.join(", ") || "None"),
      "Requested IDs  " + r.requested.join(", "),
      "Final IDs  " + (r.final.join(", ") || "None"),
      r.cross.length ? "Different correspondent · " + r.cross.join(", ") : "",
      dry ? "Dry run only. Nothing will be written." : "",
    ].join("\n");
    $("cancel").textContent = dry ? "Close" : "Cancel";
    $("confirm").hidden = dry || !r.changed.length;
    $("confirm").textContent = label;
    $("confirm").onclick = async () => {
      $("cancel").disabled = true;
      $("confirm").hidden = true;
      $("review").textContent = "Saving and verifying both directions…";
      try {
        const result = await api("relationships", null, {
          ...body,
          confirm: true,
        });
        if (!result.verified)
          throw Error("Changes were not verified. Refresh before retrying.");
        const old = target;
        if (action === "link") docs.forEach((d) => selected.delete(d.id));
        await choose(old, true);
        const created = Array.from($("linked").children).length;
        const canUndo =
          action === "link" && target && created && result.changed.length;
        notice(
          "Verified " +
            result.changed.length +
            (action === "link" ? " new link(s)." : " removed link(s)."),
          canUndo
            ? async () => {
                const currentTarget = target;
                try {
                  const links = await api(url(target) + "/links");
                  if (target === currentTarget)
                    review(
                      links.filter((d) => result.changed.includes(d.id)),
                      "unlink",
                    );
                } catch (e) {
                  notice(e.message);
                }
              }
            : null,
        );
        dialog.close();
      } catch (e) {
        $("review").textContent = e.message;
        $("cancel").disabled = false;
        $("cancel").textContent = "Close";
      }
    };
  } catch (e) {
    if (!signal.aborted) {
      $("review").textContent = e.message;
      $("cancel").textContent = "Close";
    }
  }
}
async function boot(refresh = false) {
  const signal = reset("config");
  $("status").textContent = "Connecting…";
  $("status").className = "";
  notice();
  try {
    cfg = await api("config?refresh=" + refresh, signal);
    if (signal.aborted) return;
    $("status").textContent =
      "● Connected · " +
      (cfg.version || "Version unknown") +
      " · " +
      (cfg.mode === "dry" ? "Dry run" : cfg.mode);
    $("status").className = "ok";
    $("verb").textContent =
      cfg.mode === "dry" ? "Review dry run" : "Link selected";
    $("span").replaceChildren(
      ...[...new Set([0, 1, 3, 7, 14, 30, cfg.days])]
        .sort((a, b) => a - b)
        .map(
          (n) =>
            new Option(
              n ? "±" + n + " day" + (n === 1 ? "" : "s") : "Same day",
              n,
            ),
        ),
      new Option("Custom dates", "custom"),
      new Option("All dates", "all"),
    );
    const options = (obj, list) =>
      Object.entries(obj)
        .sort((a, b) => a[1].localeCompare(b[1]))
        .map(([id, name]) => {
          const o = new Option(name, list ? name + " (#" + id + ")" : id);
          o.dataset.id = id;
          return o;
        });
    $("kind").replaceChildren(
      new Option("All document types", ""),
      ...options(cfg.types, false),
    );
    const all = new Option("Any correspondent", "Any correspondent");
    all.dataset.id = 0;
    $("names").replaceChildren(all, ...options(cfg.people, true));
    loadBanks();
  } catch (e) {
    if (!signal.aborted) {
      $("status").textContent = "Disconnected";
      notice(e.message);
    }
  }
}
function debounce(fn) {
  let timer;
  return () => {
    clearTimeout(timer);
    timer = setTimeout(fn, 280);
  };
}
$("drawer").onclick = () => document.body.classList.toggle("open");
$("refresh").onclick = () => {
  if (!selected.size || confirm("Refresh and clear selections?")) {
    clearTarget();
    $("empty").textContent = "Choose a bank confirmation";
    boot(true);
  }
};
$("scope").onchange = () => loadBanks();
$("filter").oninput = debounce(() => {
  showBanks();
  if (more && $("filter").value) loadBanks(false);
});
$("more").onclick = () => loadBanks(false);
for (const key of ["span", "start", "end", "kind"]) $(key).onchange = search;
for (const key of ["title", "person"]) {
  const later = debounce(search);
  $(key).oninput = () => {
    reset("search");
    later();
  };
}
$("size").onchange = () =>
  document
    .querySelectorAll(".grid")
    .forEach((g) => (g.className = "grid " + $("size").value));
$("select").onclick = () => {
  visible.forEach((d) => selected.set(d.id, d));
  sync();
};
$("clear").onclick = () => {
  selected.clear();
  anchor = null;
  sync();
};
$("submit").onclick = () => review([...selected.values()], "link");
$("cancel").onclick = () => dialog.close();
sync();
boot();
