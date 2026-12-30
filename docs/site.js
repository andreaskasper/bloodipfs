/* bloodipfs project site - no dependencies, no build step. */
(function () {
  "use strict";

  /* --- theme: follow the system, allow an override ---------------------- */
  var KEY = "bloodipfs-theme";
  try {
    var saved = localStorage.getItem(KEY);
    if (saved === "light" || saved === "dark") {
      document.documentElement.setAttribute("data-theme", saved);
    }
  } catch (e) { /* private mode: stay on the system preference */ }

  function currentTheme() {
    var set = document.documentElement.getAttribute("data-theme");
    if (set) return set;
    return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }

  document.addEventListener("click", function (ev) {
    var toggle = ev.target.closest && ev.target.closest(".theme-toggle");
    if (!toggle) return;
    var next = currentTheme() === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem(KEY, next); } catch (e) {}
  });

  /* --- mobile navigation ------------------------------------------------ */
  var navToggle = document.querySelector(".nav-toggle");
  var nav = document.querySelector(".nav");
  if (navToggle && nav) {
    navToggle.addEventListener("click", function () {
      var open = nav.classList.toggle("open");
      navToggle.setAttribute("aria-expanded", String(open));
    });
    nav.addEventListener("click", function (ev) {
      if (ev.target.tagName === "A") {
        nav.classList.remove("open");
        navToggle.setAttribute("aria-expanded", "false");
      }
    });
  }

  /* --- copy buttons ----------------------------------------------------- */
  document.querySelectorAll(".code").forEach(function (block) {
    var head = block.querySelector(".code-head");
    var pre = block.querySelector("pre");
    if (!head || !pre || head.querySelector(".copy")) return;

    var btn = document.createElement("button");
    btn.className = "copy";
    btn.type = "button";
    btn.textContent = "Copy";
    btn.addEventListener("click", function () {
      var text = pre.innerText;
      var done = function () {
        btn.textContent = "Copied";
        btn.classList.add("done");
        setTimeout(function () {
          btn.textContent = "Copy";
          btn.classList.remove("done");
        }, 1600);
      };
      var fallback = function () {
        var ta = document.createElement("textarea");
        ta.value = text;
        ta.setAttribute("readonly", "");
        ta.style.position = "absolute";
        ta.style.left = "-9999px";
        document.body.appendChild(ta);
        ta.select();
        try { document.execCommand("copy"); done(); } catch (e) {}
        document.body.removeChild(ta);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done, fallback);
      } else {
        fallback();
      }
    });
    head.appendChild(btn);
  });

  /* --- tiny syntax highlighter -------------------------------------------
     Deliberately simple: comments and strings are set aside first, then
     keywords and numbers are coloured in what remains. Good enough for the
     YAML, JSON, Markdown and shell snippets on this site, and it cannot
     break the page if it gets something wrong.                             */
  var KEYWORDS = {
    yaml: /\b(services|image|build|ports|environment|restart|network_mode|ulimits|nofile|read_only|cap_drop|security_opt|scrape_configs|job_name|static_configs|targets|labels)\b(?=\s*:)/g,
    shell: /\b(docker|compose|curl|git|blood|cd|cp|sudo|sysctl|python3|clang|bipfs|bloodipfs|ipfs|systemctl|install)\b/g
  };

  // Placeholders live in the Unicode private use area and contain no digits
  // or ASCII letters, so the keyword and number passes cannot match inside
  // one and corrupt the restore. Written as escapes to keep this file ASCII.
  var PU_START = 0xE100;
  var PLACEHOLDER = new RegExp("[\\uE100-\\uEFFF]", "g");

  document.querySelectorAll("pre[data-lang]").forEach(function (pre) {
    var lang = pre.getAttribute("data-lang");
    var slots = [];

    function stash(html) {
      slots.push(html);
      return String.fromCharCode(PU_START + slots.length - 1);
    }

    var out = pre.textContent
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

    // Comments first, so a # inside a string is never mistaken for one.
    if (lang !== "md") {
      out = out.replace(/(^|\n)([^\n]*?)(#[^\n]*)/g, function (m, nl, before, comment) {
        if ((before.match(/&quot;/g) || []).length % 2 === 1) return m;
        return nl + before + stash('<span class="t-com">' + comment + "</span>");
      });
    }

    out = out.replace(/(&quot;(?:(?!&quot;)[\s\S])*&quot;)/g, function (m) {
      return stash('<span class="t-str">' + m + "</span>");
    });

    if (lang === "md") {
      // Headings, wiki links and checkboxes carry the meaning in a note.
      out = out.replace(/(^|\n)(#{1,6} [^\n]*)/g, function (m, nl, h) {
        return nl + stash('<span class="t-key">' + h + "</span>");
      });
      out = out.replace(/(\[\[[^\]\n]*\]\])/g, function (m) {
        return stash('<span class="t-fn">' + m + "</span>");
      });
      out = out.replace(/(^|\n)(- \[[ x]\])/g, function (m, nl, box) {
        return nl + stash('<span class="t-op">' + box + "</span>");
      });
    }

    if (KEYWORDS[lang]) {
      out = out.replace(KEYWORDS[lang], function (m) {
        return '<span class="t-key">' + m + "</span>";
      });
    }
    out = out.replace(/\b(\d[\d_.]*)\b/g, '<span class="t-num">$1</span>');

    out = out.replace(PLACEHOLDER, function (ch) {
      return slots[ch.charCodeAt(0) - PU_START];
    });
    pre.innerHTML = out;
  });

  /* --- table of contents highlighting ----------------------------------- */
  var links = Array.prototype.slice.call(document.querySelectorAll(".toc a"));
  if (links.length && "IntersectionObserver" in window) {
    var byId = {};
    links.forEach(function (a) { byId[a.getAttribute("href").slice(1)] = a; });

    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        var link = byId[entry.target.id];
        if (!link) return;
        if (entry.isIntersecting) {
          links.forEach(function (a) { a.classList.remove("active"); });
          link.classList.add("active");
        }
      });
    }, { rootMargin: "-88px 0px -70% 0px", threshold: 0 });

    Object.keys(byId).forEach(function (id) {
      var el = document.getElementById(id);
      if (el) observer.observe(el);
    });
  }

  /* --- year -------------------------------------------------------------- */
  document.querySelectorAll("[data-year]").forEach(function (el) {
    el.textContent = String(new Date().getFullYear());
  });

  /* --- the living DAG -----------------------------------------------------
     Eight blocks of four bytes, hashed with the browser's own SHA-256. Every
     parent is the hash of its children, so one letter changes a whole path. */
  var dag = document.querySelector(".dag");
  if (dag && window.crypto && crypto.subtle) (function () {
    var NS = "http://www.w3.org/2000/svg";
    var svg = dag.querySelector("svg"), input = dag.querySelector("input"), out = dag.querySelector("output");
    var LEAVES = 8, SIZE = 4, W = 860, rows = [28, 100, 172, 252];
    var nodes = [], links = [], last = [], turn = 0;
    var B32 = "abcdefghijklmnopqrstuvwxyz234567";

    function make(tag, attrs, parent) {
      var el = document.createElementNS(NS, tag);
      Object.keys(attrs).forEach(function (k) { el.setAttribute(k, attrs[k]); });
      parent.appendChild(el);
      return el;
    }
    function x(level, i) { var n = 1 << level; return W * (i + 0.5) / n; }

    // Heap order: 1 is the root, 2 and 3 its children, 8 to 15 the leaves.
    for (var id = 2; id < 16; id++) {
      var lv = Math.floor(Math.log2(id)), up = id >> 1;
      var x1 = x(lv - 1, up - (1 << (lv - 1))), x2 = x(lv, id - (1 << lv)), y1 = rows[lv - 1] + 18, y2 = rows[lv] - 18;
      links[id] = make("path", { "class": "dag-link", d: "M" + x1 + " " + y1 + " C" + x1 + " " + (y1 + 22) + " " + x2 + " " + (y2 - 22) + " " + x2 + " " + y2 }, svg);
    }
    for (id = 1; id < 16; id++) {
      lv = Math.floor(Math.log2(id));
      var leaf = lv === 3, w = leaf ? 92 : 104, cx = x(lv, id - (1 << lv)), g = make("g", { "class": "dag-node" + (id === 1 ? " dag-root" : "") }, svg);
      make("rect", { x: cx - w / 2, y: rows[lv] - 18, width: w, height: leaf ? 54 : 36, rx: 9 }, g);
      var h = make("text", { "class": "h", x: cx, y: rows[lv] + 5 }, g);
      var c = leaf ? make("text", { "class": "c", x: cx, y: rows[lv] + 25 }, g) : null;
      nodes[id] = { g: g, h: h, c: c };
    }

    function sha(bytes) { return crypto.subtle.digest("SHA-256", bytes).then(function (b) { return new Uint8Array(b); }); }
    function hex(b) { return Array.prototype.slice.call(b, 0, 4).map(function (v) { return (v + 256).toString(16).slice(1); }).join(""); }
    function join(a, b) { var r = new Uint8Array(a.length + b.length); r.set(a); r.set(b, a.length); return r; }
    function base32(b) {
      var s = "", acc = 0, bits = 0;
      for (var i = 0; i < b.length; i++) {
        acc = (acc << 8 | b[i]) & 0xffff; bits += 8;
        while (bits >= 5) { bits -= 5; s += B32[acc >> bits & 31]; }
      }
      return bits ? s + B32[acc << (5 - bits) & 31] : s;
    }
    function show(id, text, changed) {
      nodes[id].h.textContent = text;
      if (!changed) return;
      // Leaves first, the root last.
      setTimeout(function () {
        [nodes[id].g, links[id]].forEach(function (el) {
          if (!el) return;
          el.classList.add("hot");
          setTimeout(function () { el.classList.remove("hot"); }, 420);
        });
      }, (3 - Math.floor(Math.log2(id))) * 130);
    }

    function draw() {
      var mine = ++turn, bytes = new TextEncoder().encode(input.value), work = [];
      for (var i = 0; i < LEAVES; i++) work.push(sha(bytes.slice(i * SIZE, i * SIZE + SIZE)));
      Promise.all(work).then(function (level) {
        var all = [];
        level.forEach(function (d, i) { all[8 + i] = d; });
        function climb(from) {
          var up = [];
          for (var i = from; i < from * 2; i++) up.push(sha(join(all[i * 2], all[i * 2 + 1])));
          return Promise.all(up).then(function (ds) {
            ds.forEach(function (d, i) { all[from + i] = d; });
            return from > 1 ? climb(from >> 1) : all;
          });
        }
        return climb(4);
      }).then(function (all) {
        return sha(bytes).then(function (whole) {
          if (mine !== turn) return;
          for (var id = 15; id > 0; id--) {
            var t = hex(all[id]);
            show(id, t, last.length > 0 && last[id] !== t);
            last[id] = t;
            if (nodes[id].c) {
              var part = new TextDecoder().decode(bytes.slice((id - 8) * SIZE, (id - 7) * SIZE));
              nodes[id].c.textContent = part ? "\u201c" + part + "\u201d" : "empty";
            }
          }
          out.textContent = "b" + base32(join(new Uint8Array([1, 0x55, 0x12, 0x20]), whole));
        });
      });
    }
    input.addEventListener("input", draw);
    draw();
  })();
})();
