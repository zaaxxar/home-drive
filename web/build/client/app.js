// Uploads that carry on after a dropped connection, plus a few small page helpers.
(() => {
  "use strict";

  const PIECE = 8 * 1024 * 1024;
  const AT_ONCE = 2;
  const queue = [];
  let running = 0;
  let tray, list, title, closer;

  // Where uploads go ---------------------------------------------------------

  function openFolder() {
    const el = document.getElementById("drop-target");
    return el && el.dataset.write === "true" ? el.dataset.path : null;
  }

  function pick(folderMode) {
    const folder = openFolder();
    if (folder === null) return;
    const input = document.createElement("input");
    input.type = "file";
    input.multiple = true;
    if (folderMode) input.webkitdirectory = true;
    input.hidden = true;
    input.addEventListener("change", () => {
      add([...input.files].map((f) => [f, f.webkitRelativePath || f.name]), folder);
      input.remove();
    });
    document.body.append(input); // iPhones ignore an input that isn't on the page
    input.click();
  }

  document.addEventListener("click", (event) => {
    const button = event.target.closest?.("[data-pick]");
    if (button) pick(button.dataset.pick === "folder");
  });

  // Dragging files onto the window -------------------------------------------

  let depth = 0;
  const hasFiles = (e) => e.dataTransfer && [...e.dataTransfer.types].includes("Files");
  function stopDropping() {
    depth = 0;
    document.body.classList.remove("dropping");
  }
  addEventListener("dragenter", (e) => {
    if (!hasFiles(e)) return;
    depth++;
    const folder = openFolder();
    document.body.dataset.dropText =
      folder === null ? "Open a folder you can add to first" : `Drop to add to ${folder.split("/").pop()}`;
    document.body.classList.add("dropping");
  });
  addEventListener("dragleave", (e) => {
    if (hasFiles(e) && --depth <= 0) stopDropping();
  });
  addEventListener("dragover", (e) => {
    if (hasFiles(e)) e.preventDefault();
  });
  addEventListener("drop", async (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    stopDropping();
    const folder = openFolder();
    if (folder === null) return;
    const roots = [...e.dataTransfer.items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
    const plain = [...e.dataTransfer.files].map((f) => [f, f.name]);
    if (!roots.some((r) => r.isDirectory)) return add(plain, folder);
    const found = [];
    for (const root of roots) await collect(root, "", found);
    add(found, folder);
  });

  async function collect(entry, prefix, found) {
    if (entry.isFile) {
      const file = await new Promise((ok, no) => entry.file(ok, no)).catch(() => null);
      if (file) found.push([file, prefix + entry.name]);
      return;
    }
    const reader = entry.createReader();
    for (;;) {
      const batch = await new Promise((ok, no) => reader.readEntries(ok, no)).catch(() => []);
      if (!batch.length) return;
      for (const child of batch) await collect(child, `${prefix}${entry.name}/`, found);
    }
  }

  // The list of uploads ------------------------------------------------------

  const make = (tag, className, text) => {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text) el.textContent = text;
    return el;
  };

  function showTray() {
    if (tray?.isConnected) return;
    tray = make("section");
    tray.id = "tray";
    tray.setAttribute("aria-label", "Uploads");
    const header = make("header");
    title = make("span");
    title.setAttribute("role", "status");
    closer = make("button", "", "Close");
    closer.type = "button";
    closer.onclick = () => {
      queue.length = 0;
      tray.remove();
    };
    header.append(title, closer);
    list = make("ul");
    tray.append(header, list);
    document.body.append(tray);
  }

  function describe() {
    if (!tray) return;
    const live = queue.filter((j) => j.state === "waiting" || j.state === "going");
    const done = queue.filter((j) => j.state === "done").length;
    const bad = queue.filter((j) => j.state === "bad").length;
    closer.hidden = live.length > 0;
    title.textContent = live.length
      ? `Uploading ${done + bad + 1} of ${queue.length}`
      : bad
        ? `${done} uploaded, ${bad} didn't make it`
        : done === 1 ? "1 file uploaded" : `${done} files uploaded`;
  }

  function add(files, folder) {
    if (!files.length) return;
    if (!queue.some((j) => j.state === "waiting" || j.state === "going")) {
      queue.length = 0;
      list?.replaceChildren();
    }
    showTray();
    for (const [file, name] of files) {
      const job = { file, name, folder, state: "waiting", sent: 0, id: null };
      job.row = make("li");
      job.status = make("div", "up-state", "Waiting");
      job.bar = make("div", "bar");
      job.fill = make("i");
      job.fill.style.width = "0";
      job.bar.append(job.fill);
      job.button = make("button", "", "Cancel");
      job.button.type = "button";
      job.button.setAttribute("aria-label", `Cancel ${name}`);
      job.button.onclick = () => (job.state === "bad" ? retry(job) : cancel(job));
      job.row.append(make("div", "up-name", name), job.status, job.bar, job.button);
      queue.push(job);
      // Hundreds of photos at once: only list what's moving, plus the first few.
      if (list.children.length < 60) list.append(job.row);
    }
    describe();
    next();
  }

  function next() {
    while (running < AT_ONCE) {
      const job = queue.find((j) => j.state === "waiting");
      if (!job) break;
      running++;
      job.state = "going";
      if (!job.row.isConnected) list.append(job.row);
      send(job)
        .catch((error) => fail(job, error))
        .finally(() => {
          running--;
          describe();
          next();
        });
    }
    describe();
  }

  const size = (n) => (n < 1e6 ? `${Math.round(n / 1e3)} KB` : n < 1e9 ? `${(n / 1e6).toFixed(1)} MB` : `${(n / 1e9).toFixed(2)} GB`);

  function progress(job, sent) {
    const total = job.file.size;
    job.fill.style.width = `${total ? (100 * sent) / total : 100}%`;
    job.status.textContent = `${size(sent)} of ${size(total)}`;
  }

  function fail(job, error) {
    if (job.state === "cancelled") return;
    job.state = "bad";
    job.status.textContent = error.message || "Upload stopped";
    job.row.classList.add("bad");
    job.bar.hidden = true;
    job.button.textContent = "Retry";
    job.button.setAttribute("aria-label", `Retry ${job.name}`);
    list.prepend(job.row);
  }

  function retry(job) {
    job.state = "waiting";
    job.row.classList.remove("bad");
    job.bar.hidden = false;
    job.button.textContent = "Cancel";
    next();
  }

  function cancel(job) {
    job.state = "cancelled";
    job.request?.abort();
    if (job.id) fetch(`/api/uploads/${job.id}`, { method: "DELETE" }).catch(() => {});
    queue.splice(queue.indexOf(job), 1);
    job.row.remove();
    if (!queue.length) tray.remove();
    describe();
  }

  // Sending one file ---------------------------------------------------------

  class Refused extends Error {}
  class Cancelled extends Error {}

  // Resolves with { status, data }. Rejects only when the connection itself failed.
  function request(job, method, url, body, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      job.request = xhr;
      xhr.open(method, url);
      xhr.responseType = "json";
      xhr.timeout = 180000;
      if (onProgress) xhr.upload.onprogress = (e) => onProgress(e.loaded);
      xhr.onload = () => resolve({ status: xhr.status, data: xhr.response || {} });
      xhr.onerror = xhr.ontimeout = () => reject(new Error("offline"));
      xhr.onabort = () => reject(new Cancelled());
      xhr.send(body);
    });
  }

  async function send(job) {
    const { file } = job;
    let offset = null;
    let misses = 0;
    let finishing = false;

    for (;;) {
      if (job.state === "cancelled") return;
      try {
        let reply;
        if (offset === null) {
          reply = await request(job, "POST", "/api/uploads", JSON.stringify({
            folder: job.folder, name: job.name, size: file.size, modified: file.lastModified / 1000,
          }));
          if (reply.status === 200) {
            job.id = reply.data.id;
            offset = reply.data.received;
            progress(job, offset);
            misses = 0;
            continue;
          }
        } else if (offset < file.size) {
          const start = offset;
          reply = await request(job, "PATCH", `/api/uploads/${job.id}?offset=${start}`,
            file.slice(start, start + PIECE), (n) => progress(job, Math.min(start + n, file.size)));
          if (reply.status === 200) {
            offset = reply.data.received;
            misses = 0;
            continue;
          }
          if (reply.status === 409) {
            offset = reply.data.received;
            continue;
          }
        } else {
          job.status.textContent = "Finishing";
          const again = finishing;
          finishing = true;
          reply = await request(job, "POST", `/api/uploads/${job.id}/finish`);
          // If the first "done" reply got lost, the server no longer knows this upload.
          if (reply.status === 200 || (reply.status === 404 && again)) return finished(job);
        }
        if (reply.status !== 423 && reply.status < 500 || reply.status === 507)
          throw new Refused(reply.data.error || "The server refused this file.");
      } catch (error) {
        if (error instanceof Refused) throw error;
        if (error instanceof Cancelled) return;
      }
      // The connection dropped or the server is busy: wait, ask how much arrived, go on.
      misses++;
      if (misses > 1) job.status.textContent = "Waiting for the connection";
      await pause(Math.min(1000 * 2 ** misses, 20000));
      if (offset !== null && !finishing) {
        const reply = await request(job, "GET", `/api/uploads/${job.id}`).catch(() => null);
        if (reply?.status === 200) offset = reply.data.received;
        else if (reply?.status === 404) offset = null;
      }
    }
  }

  const pause = (ms) => new Promise((done) => {
    const timer = setTimeout(end, ms);
    function end() {
      clearTimeout(timer);
      removeEventListener("online", end);
      done();
    }
    addEventListener("online", end);
  });

  function finished(job) {
    job.state = "done";
    job.fill.style.width = "100%";
    job.status.textContent = "Done";
    job.button.remove();
    job.bar.remove();
    if (queue.length > 12) setTimeout(() => job.row.remove(), 1500);
    refresh();
  }

  // Show new files on the page, at most every second and a half.
  let refreshTimer = null;
  function refresh() {
    refreshTimer ??= setTimeout(() => {
      refreshTimer = null;
      document.getElementById("refresh")?.click();
    }, 1500);
  }

  addEventListener("beforeunload", (e) => {
    if (queue.some((j) => j.state === "waiting" || j.state === "going")) e.preventDefault();
  });

  // Small page helpers -------------------------------------------------------

  // A picture or video that can't be shown falls back to the icon or message behind it.
  document.addEventListener("error", (e) => {
    const el = e.target;
    if (el.classList?.contains("thumb")) el.classList.add("broken");
    if (el.classList?.contains("media")) el.classList.add("failed");
  }, true);

  addEventListener("keydown", (e) => {
    if (!document.querySelector(".viewer") || /^(VIDEO|AUDIO|INPUT)$/.test(e.target.tagName)) return;
    const step = { ArrowLeft: "back", ArrowRight: "on" }[e.key];
    if (step) document.querySelector(`.viewer [data-step=${step}]`)?.click();
  });
})();
