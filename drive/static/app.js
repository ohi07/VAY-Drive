"use strict";
const $ = (id) => document.getElementById(id);
const paths = {
  drive: "M5 4h14l3 11v5H2v-5L5 4Zm-3 11h20M6 17.5h1m3 0h1",
  star: "m12 2 3 6.5 7 1-5 5 1 7-6-3.5-6 3.5 1-7-5-5 7-1Z",
  trash: "M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7",
  cloud: "M6 19a5 5 0 0 1-.7-10A7 7 0 0 1 19 10a4.6 4.6 0 0 1-1 9H6Z",
  logout: "M10 4H4v16h6m5-13 5 5-5 5M8 12h12",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6",
  plus: "M5 12h14M12 5v14",
  arrow: "M4 12h16m-7-7 7 7-7 7",
  refresh: "M20 10a8 8 0 1 0-1 7m1-13v6h-6",
  back: "M20 12H4m7 7-7-7 7-7",
  user: "M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM4 21a8 7 0 0 1 16 0",
  upload: "M12 16V3m-5 5 5-5 5 5M4 15v6h16v-6",
  download: "M12 3v13m-5-5 5 5 5-5M4 16v5h16v-5",
  folder:
    "M2 6a2 2 0 0 1 2-2h5l3 3h8a2 2 0 0 1 2 2v10a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1Z",
  edit: "M14 5l5 5m-16 11 5-1L21 7l-4-4L4 16Z",
  restore: "M4 5v6h6m-6 0a8 8 0 1 1 1 6",
};
function icon(key) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", paths[key]);
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-width", "1.8");
  svg.setAttribute("fill", "none");
  svg.append(path);
  return svg;
}
document
  .querySelectorAll("[data-icon]")
  .forEach((el) => el.append(icon(el.dataset.icon)));
function node(tag, cls = "", content = "") {
  const el = document.createElement(tag);
  el.className = cls;
  el.textContent = content;
  return el;
}
function button(label, symbol, handler, cls = "") {
  const el = node("button", "mini " + cls);
  el.title = label;
  el.setAttribute("aria-label", label);
  el.append(icon(symbol));
  el.onclick = handler;
  return el;
}
function bytes(n) {
  const i = n ? Math.min(4, Math.floor(Math.log(n) / Math.log(1024))) : 0;
  return (
    Number((n / 1024 ** i).toFixed(1)) +
    " " +
    ["B", "KiB", "MiB", "GiB", "TiB"][i]
  );
}
let state,
  view = "home",
  folder = null,
  busy = false,
  noticeTimer,
  onConfirm,
  revision = 0;
const names = { home: "My drive", star: "Starred", trash: "Trash" };
function notify(text) {
  clearTimeout(noticeTimer);
  $("notice").textContent = text;
  $("notice").hidden = false;
  noticeTimer = setTimeout(() => ($("notice").hidden = true), 5000);
}
function lock() {
  revision++;
  state = null;
  view = "home";
  folder = null;
  $("modal").close();
  $("credentials").close();
  $("accounts").close();
  $("invite").reset();
  $("members").replaceChildren();
  $("crumbs").replaceChildren();
  $("shell").hidden = true;
  $("gate").hidden = false;
  $("list").replaceChildren();
  $("folders").replaceChildren();
  $("query").value = "";
  $("password").value = "";
  $("password").focus();
  $("notice").hidden = true;
}
async function api(path, method = "GET", data) {
  const headers = { "X-VAY-Drive": "1" };
  if (state && path !== "login") headers["X-VAY-User"] = state.username;
  let body;
  if (data instanceof File) body = data;
  else if (data) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(data);
  }
  const res = await fetch("/api/" + path, { method, headers, body });
  if (res.status === 204) return;
  const value = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 && path !== "login" && path !== "password") lock();
    throw new Error(
      typeof value.detail === "string"
        ? value.detail
        : "Request failed. Please try again.",
    );
  }
  return value;
}
async function refresh() {
  const current = ++revision;
  const result = await api("drive");
  if (current !== revision) return;
  state = result;
  $("gate").hidden = true;
  $("shell").hidden = false;
  render();
}
async function change(path, method, data) {
  try {
    await api(path, method, data);
    await refresh();
  } catch (e) {
    notify(e.message);
  }
}
function navigate(page, id = null) {
  folder = id;
  view = page;
  $("query").value = "";
  render();
}
let byId = new Map();
function ancestry(key) {
  const result = [];
  while (byId.has(key)) {
    const item = byId.get(key);
    result.unshift(item);
    key = item.parent;
  }
  return result;
}
function locationName(key) {
  return (
    ancestry(key)
      .map((x) => x.name)
      .join(" / ") || names.home
  );
}
function fileRow(f) {
  const row = node("div", "row");
  const download = () => {
    location.href = "/api/files/" + f.id;
  };
  const name = node(f.trashed ? "div" : "button", "filename");
  const ext = (
    f.name.includes(".") ? f.name.split(".").pop().toUpperCase() : "FILE"
  ).slice(0, 4);
  const style =
    ext === "PDF"
      ? "pdf"
      : /^(JPG|PNG|WEBP|GIF|JPEG)$/.test(ext)
        ? "img"
        : /^(CSV|XLSX|XLS)$/.test(ext)
          ? "sheet"
          : "";
  const text = node("span", "", f.name);

  const subtitle = node("small", "", locationName(f.folder));
  subtitle.append(node("span", "mobile-size", " · " + bytes(f.size)));
  text.append(subtitle);
  name.title = f.name;
  if (!f.trashed) name.onclick = download;
  name.append(node("b", "tag " + style, ext), text);
  const actions = node("div", "buttons");
  const update = (data) => change("files/" + f.id, "PATCH", data);
  if (f.trashed) {
    actions.append(
      button("Restore", "restore", () => update({ trashed: false })),
      button("Delete permanently", "trash", () => ask("purge", f), "danger"),
    );
  } else {
    actions.append(
      button(
        f.starred ? "Unstar" : "Star",
        "star",
        () => update({ starred: !f.starred }),
        f.starred ? "favorite" : "",
      ),
      button("Download", "download", download),
      button("Rename or move", "edit", () => ask("edit", f)),
      button("Move to Trash", "trash", () => update({ trashed: true })),
    );
  }
  const date = new Date(f.created).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
  row.append(
    name,
    node("span", "date", date),
    node("span", "size", bytes(f.size)),
    actions,
  );
  return row;
}
function folderCard(f) {
  const box = node("div", "folder");
  const open = node("button");
  const count = state.files.filter(
    (item) => item.folder === f.id && !item.trashed,
  ).length;
  const label = node("span", "", f.name);
  const children = state.folders.filter((x) => x.parent === f.id).length;
  const path = $("query").value.trim() ? locationName(f.parent) : "";
  label.append(
    node(
      "small",
      "",
      path ||
        [
          children ? children + (children === 1 ? " folder" : " folders") : "",
          count + (count === 1 ? " file" : " files"),
        ]
          .filter(Boolean)
          .join(" · "),
    ),
  );
  open.title = f.name;
  open.append(icon("folder"), label);
  open.onclick = () => navigate("home", f.id);
  box.append(
    open,
    button("Edit folder", "edit", () => ask("move", f)),
    button("Delete folder", "trash", () => ask("folder", f)),
  );
  return box;
}
function render() {
  if (!state) return;
  byId = new Map(state.folders.map((f) => [f.id, f]));
  const current = byId.get(folder);
  $("manage").hidden = state.username !== "owner";
  $("changePassword").hidden = state.username === "owner";
  $("identity").textContent = state.username;
  $("crumbs").replaceChildren();
  if (current) {
    const parents = [
      { name: names.home, id: null },
      ...ancestry(current.parent),
    ];
    for (const parent of parents) {
      const crumb = node("button", "", parent.name);
      crumb.onclick = () => navigate("home", parent.id);
      $("crumbs").append(crumb, node("span", "", "/"));
    }
  }
  if (!current) folder = null;
  const term = $("query").value.trim().toLowerCase();
  const matches = (f) => f.name.toLowerCase().includes(term);
  const root = view === "home" && !folder;
  $("title").textContent = current?.name || names[view];
  $("back").hidden = !folder;
  $("newFolder").hidden = view !== "home";
  $("upload").hidden = view !== "home";
  $("used").textContent =
    bytes(state.used) + " of " + bytes(state.capacity) + " used";
  $("meter").max = state.capacity;
  $("meter").value = state.used;
  document
    .querySelectorAll("[data-view]")
    .forEach((el) =>
      el.setAttribute(
        "aria-current",
        el.dataset.view === view ? "page" : "false",
      ),
    );
  const folders =
    view === "home"
      ? state.folders.filter(
          (f) => matches(f) && ((root && term) || f.parent === folder),
        )
      : [];
  $("folderArea").hidden = !folders.length;
  $("folders").replaceChildren(...folders.map(folderCard));
  const files = state.files.filter((f) => {
    if (!matches(f)) return false;
    if (view === "trash") return f.trashed;
    if (f.trashed) return false;
    if (view === "star") return f.starred;
    return (term && root) || f.folder === folder;
  });
  if ($("sort").value === "size") files.sort((a, b) => b.size - a.size);
  if ($("sort").value === "name")
    files.sort((a, b) => a.name.localeCompare(b.name));
  $("fileTitle").textContent = term
    ? "Matching files"
    : view === "trash"
      ? "Deleted files"
      : "Files";
  $("sort").hidden = files.length < 2;
  const head = node("div", "row");
  head.append(
    node("span", "", "Name"),
    node("span", "date", "Uploaded"),
    node("span", "size", "Size"),
    node("span", "buttons", "Actions"),
  );
  $("list").replaceChildren(head, ...files.map(fileRow));
  $("list").hidden = !files.length;
  $("empty").hidden = !!files.length;
  const [title, hint] = term
    ? ["No matching files", "Try another search."]
    : view === "star"
      ? ["No starred files", "Select the star beside a file to find it here."]
      : view === "trash"
        ? [
            "Trash is empty",
            "Files you move to Trash will stay here until you delete them.",
          ]
        : [
            "Drop files here",
            "Upload up to " + bytes(state.max_file) + " per file.",
          ];
  $("emptyTitle").textContent = title;
  $("hint").textContent = hint;
  $("browse").hidden = view !== "home" || !!term;
}
function ask(mode, item = {}) {
  const destructive = mode === "purge" || mode === "folder";
  $("action").textContent = {
    create: "New folder",
    edit: "Rename or move",
    move: "Edit folder",
    purge: "Delete permanently?",
    folder: "Delete folder?",
  }[mode];
  $("warning").textContent = destructive
    ? "“" + item.name + "” will be removed. This cannot be undone."
    : "";
  $("nameLabel").hidden = destructive;
  $("name").disabled = destructive;
  $("name").value = item.name || "";
  $("placeLabel").hidden = !["edit", "move"].includes(mode);
  $("place").replaceChildren(
    new Option("My drive", ""),
    ...state.folders
      .filter(
        (f) => mode !== "move" || !ancestry(f.id).some((x) => x.id === item.id),
      )
      .map((f) => new Option(locationName(f.id), f.id))
      .sort((a, b) => a.text.localeCompare(b.text)),
  );
  $("place").value = item.parent || item.folder || "";
  $("confirm").textContent = destructive
    ? "Delete"
    : mode === "create"
      ? "Create"
      : "Save";
  $("confirm").classList.toggle("danger", destructive);
  onConfirm = () => {
    if (destructive)
      return change(
        (mode === "folder" ? "folders/" : "files/") + item.id,
        "DELETE",
      );
    const name = $("name").value;
    if (mode === "move")
      return change("folders/" + item.id, "PUT", {
        name,
        parent: $("place").value || null,
      });
    if (mode === "create") {
      $("query").value = "";
      return change("folders", "POST", { name, parent: folder });
    }
    return change("files/" + item.id, "PATCH", {
      name,
      folder: $("place").value || null,
    });
  };
  $("modal").showModal();
  if (!destructive) $("name").select();
}
async function upload(files) {
  if (!files.length || !state || view !== "home" || busy) return;
  busy = true;
  $("upload").disabled = true;
  $("status").hidden = false;
  const target = folder,
    failures = [];
  try {
    for (const [i, f] of files.entries()) {
      if (!state) break;
      $("status").textContent =
        "Uploading " + (i + 1) + " of " + files.length + " · " + f.name;
      const params = new URLSearchParams({ name: f.name });
      if (target) params.set("folder", target);
      try {
        await api("files?" + params, "PUT", f);
      } catch (e) {
        failures.push(f.name + " — " + e.message);
      }
    }
    if (state) {
      $("query").value = "";
      await refresh();
      notify(
        failures.length
          ? failures.length + " failed. " + failures[0]
          : "Upload complete",
      );
    }
  } catch (e) {
    notify(e.message);
  } finally {
    busy = false;
    $("upload").disabled = false;
    $("status").hidden = true;
  }
}
$("login").onsubmit = async (e) => {
  e.preventDefault();
  $("loginError").textContent = "";
  try {
    await api("login", "POST", {
      username: $("username").value,
      password: $("password").value,
    });
    $("password").value = "";
    await refresh();
  } catch (err) {
    $("loginError").textContent = err.message;
  }
};
$("logout").onclick = async () => {
  try {
    await api("logout", "POST");
    lock();
  } catch (e) {
    notify(e.message);
  }
};
$("refresh").onclick = () => refresh().catch((e) => notify(e.message));
$("query").oninput = $("sort").onchange = render;
$("edit").onsubmit = (e) => {
  e.preventDefault();
  $("modal").close();
  onConfirm();
};
$("cancel").onclick = () => $("modal").close();
$("newFolder").onclick = () => ask("create");
$("back").onclick = () => navigate("home", byId.get(folder)?.parent || null);
$("changePassword").onclick = () => {
  $("passwordError").textContent = "";
  $("credentials").showModal();
};
$("cancelPassword").onclick = () => $("credentials").close();
$("credentials").onclose = () => $("updatePassword").reset();
$("updatePassword").onsubmit = async (e) => {
  e.preventDefault();
  try {
    await api("password", "POST", {
      current: $("current").value,
      password: $("replacement").value,
    });
    lock();
    notify("Password updated. Sign in again.");
  } catch (e) {
    $("passwordError").textContent = e.message;
  }
};
async function showMembers() {
  const members = await api("members");
  $("members").replaceChildren(
    ...members.map((member) => {
      const row = node("div", "member");
      const access = node("button", "", member.enabled ? "Disable" : "Enable");
      access.onclick = async () => {
        access.disabled = true;
        try {
          await api("members/" + member.username, "PATCH", {
            enabled: !member.enabled,
          });
          await showMembers();
        } catch (err) {
          $("memberError").textContent = err.message;
          access.disabled = false;
        }
      };
      row.append(node("span", "", member.username), access);
      return row;
    }),
  );
}
$("manage").onclick = async () => {
  $("memberError").textContent = "";
  try {
    await showMembers();
    $("accounts").showModal();
  } catch (e) {
    notify(e.message);
  }
};
$("closeAccounts").onclick = () => {
  $("accounts").close();
};
$("accounts").onclose = () => $("invite").reset();
$("invite").onsubmit = async (e) => {
  e.preventDefault();
  $("memberError").textContent = "";
  $("addMember").disabled = true;
  try {
    await api("members", "POST", {
      username: $("memberName").value,
      password: $("memberPass").value,
    });
    $("invite").reset();
    await showMembers();
  } catch (e) {
    $("memberError").textContent = e.message;
  } finally {
    $("addMember").disabled = false;
  }
};
document
  .querySelectorAll("[data-view]")
  .forEach((el) => (el.onclick = () => navigate(el.dataset.view)));
$("browse").onclick = $("upload").onclick = () => $("picker").click();
$("picker").onchange = (e) => {
  upload(Array.from(e.target.files));
  e.target.value = "";
};
window.ondragover = (e) => {
  e.preventDefault();
  $("drop").hidden =
    !state || view !== "home" || busy || document.querySelector("dialog[open]");
};
window.ondragleave = (e) => {
  if (!e.relatedTarget) $("drop").hidden = true;
};
window.ondrop = (e) => {
  e.preventDefault();
  $("drop").hidden = true;
  if (!document.querySelector("dialog[open]"))
    upload(Array.from(e.dataTransfer.files));
};
refresh().catch((e) => {
  lock();
  if (e.message !== "Sign in to continue.")
    $("loginError").textContent = e.message;
});
