/* Безопасный DOM-рендерер Markdown для ответов Акакия (без innerHTML / Zero XSS). */
(function () {
  function el(tag, attrs, text) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (k === "class") node.className = v;
        else if (k === "onclick") node.addEventListener("click", v);
        else if (v !== undefined && v !== null) node.setAttribute(k, String(v));
      }
    }
    if (text !== undefined && text !== null && text !== "") {
      node.textContent = String(text);
    }
    return node;
  }

  function safeUrl(raw) {
    const s = String(raw || "").trim();
    if (/^(https?:\/\/|mailto:)/i.test(s)) return s;
    return null;
  }

  function copyText(text, btn, idleLabel) {
    const done = () => {
      btn.textContent = "✓ Скопировано";
      btn.classList.add("copied");
      setTimeout(() => {
        btn.textContent = idleLabel;
        btn.classList.remove("copied");
      }, 1500);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(() => {});
      return;
    }
    try {
      const ta = el("textarea", { style: "position:fixed;opacity:0" });
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      done();
    } catch {
      /* ignore */
    }
  }

  function appendInline(parent, text) {
    const src = String(text || "");
    // Токены: `code`, [label](url), **bold**, __bold__, ~~strike~~, *italic*
    const re = /(`[^`\n]+`)|(\[([^\]\n]+)\]\(([^)\s]+)\))|(\*\*([^*\n]+)\*\*)|(__([^_\n]+)__)|(~~([^~\n]+)~~)|(\*([^*\n]+)\*)/g;
    let last = 0;
    let m;
    while ((m = re.exec(src)) !== null) {
      if (m.index > last) {
        parent.appendChild(document.createTextNode(src.slice(last, m.index)));
      }
      if (m[1]) {
        parent.appendChild(el("code", { class: "md-inline-code" }, m[1].slice(1, -1)));
      } else if (m[2]) {
        const href = safeUrl(m[4]);
        if (href) {
          parent.appendChild(el("a", {
            href,
            target: "_blank",
            rel: "noopener noreferrer",
            class: "md-link",
          }, m[3]));
        } else {
          parent.appendChild(document.createTextNode(m[3]));
        }
      } else if (m[5]) {
        const s = el("strong");
        appendInline(s, m[6]);
        parent.appendChild(s);
      } else if (m[7]) {
        const s = el("strong");
        appendInline(s, m[8]);
        parent.appendChild(s);
      } else if (m[9]) {
        const d = el("del");
        appendInline(d, m[10]);
        parent.appendChild(d);
      } else if (m[11]) {
        const em = el("em");
        appendInline(em, m[12]);
        parent.appendChild(em);
      }
      last = re.lastIndex;
    }
    if (last < src.length) {
      parent.appendChild(document.createTextNode(src.slice(last)));
    }
  }

  function isTableDivider(line) {
    return /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
  }

  function splitTableRow(line) {
    let s = line.trim();
    if (s.startsWith("|")) s = s.slice(1);
    if (s.endsWith("|")) s = s.slice(0, -1);
    return s.split("|").map((c) => c.trim());
  }

  function renderCodeBlock(lang, codeText) {
    const wrap = el("div", { class: "md-code-block" });
    const head = el("div", { class: "md-code-head" });
    head.appendChild(el("span", { class: "md-code-lang" }, (lang || "code").toUpperCase()));
    const btn = el("button", { type: "button", class: "md-copy-btn" }, "Копировать");
    btn.addEventListener("click", () => copyText(codeText, btn, "Копировать"));
    head.appendChild(btn);
    const pre = el("pre", { class: "scroller" });
    pre.appendChild(el("code", {}, codeText));
    wrap.appendChild(head);
    wrap.appendChild(pre);
    return wrap;
  }

  function render(container, rawText) {
    const lines = String(rawText || "").replace(/\r\n/g, "\n").split("\n");
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();

      // Пустые строки
      if (!trimmed) {
        i += 1;
        continue;
      }

      // Fenced code block ```lang
      const fence = line.match(/^\s*```([^\s`]*)\s*$/);
      if (fence) {
        const lang = fence[1] || "code";
        const buf = [];
        i += 1;
        while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) {
          buf.push(lines[i]);
          i += 1;
        }
        if (i < lines.length) i += 1;
        container.appendChild(renderCodeBlock(lang, buf.join("\n")));
        continue;
      }

      // Горизонтальная линия
      if (/^(\s*[-*_]\s*){3,}$/.test(trimmed)) {
        container.appendChild(el("hr", { class: "md-hr" }));
        i += 1;
        continue;
      }

      // Заголовок # .. ####
      const h = line.match(/^(#{1,4})\s+(.+)$/);
      if (h) {
        const level = Math.min(4, h[1].length);
        const heading = el(`h${level}`, { class: `md-h md-h${level}` });
        appendInline(heading, h[2].trim());
        container.appendChild(heading);
        i += 1;
        continue;
      }

      // Таблица Markdown
      if (line.includes("|") && i + 1 < lines.length && isTableDivider(lines[i + 1])) {
        const headers = splitTableRow(line);
        const wrap = el("div", {
          class: "md-table-wrap scroller",
          tabindex: "0",
          role: "region",
          "aria-label": "Таблица из ответа",
        });
        const table = el("table", { class: "md-table" });
        const thead = el("thead");
        const htr = el("tr");
        for (const col of headers) {
          const th = el("th", { scope: "col" });
          appendInline(th, col);
          htr.appendChild(th);
        }
        thead.appendChild(htr);
        table.appendChild(thead);

        const tbody = el("tbody");
        i += 2;
        while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
          const cells = splitTableRow(lines[i]);
          const tr = el("tr");
          for (let c = 0; c < Math.max(headers.length, cells.length); c += 1) {
            const td = el("td");
            appendInline(td, cells[c] || "");
            tr.appendChild(td);
          }
          tbody.appendChild(tr);
          i += 1;
        }
        table.appendChild(tbody);
        wrap.appendChild(table);
        container.appendChild(wrap);
        continue;
      }

      // Цитата > ...
      if (/^\s*>\s?/.test(line)) {
        const qLines = [];
        while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
          qLines.push(lines[i].replace(/^\s*>\s?/, ""));
          i += 1;
        }
        const bq = el("blockquote", { class: "md-quote" });
        render(bq, qLines.join("\n"));
        container.appendChild(bq);
        continue;
      }

      // Маркированный список
      if (/^\s*[-*•]\s+/.test(line)) {
        const ul = el("ul", { class: "md-list" });
        while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
          const itemLine = lines[i].replace(/^\s*[-*•]\s+/, "");
          const indent = (lines[i].match(/^(\s*)/) || ["", ""])[1].length;
          const li = el("li", indent >= 2 ? { class: "md-subitem" } : null);
          appendInline(li, itemLine);
          ul.appendChild(li);
          i += 1;
        }
        container.appendChild(ul);
        continue;
      }

      // Нумерованный список
      if (/^\s*\d+[.)]\s+/.test(line)) {
        const ol = el("ol", { class: "md-list md-ol" });
        while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
          const itemLine = lines[i].replace(/^\s*\d+[.)]\s+/, "");
          const li = el("li");
          appendInline(li, itemLine);
          ol.appendChild(li);
          i += 1;
        }
        container.appendChild(ol);
        continue;
      }

      // Обычный абзац (собираем подряд идущие строки до пустой/блочной)
      const pLines = [];
      while (
        i < lines.length &&
        lines[i].trim() &&
        !/^\s*```/.test(lines[i]) &&
        !/^(#{1,4})\s+/.test(lines[i]) &&
        !/^\s*>\s?/.test(lines[i]) &&
        !/^\s*[-*•]\s+/.test(lines[i]) &&
        !/^\s*\d+[.)]\s+/.test(lines[i]) &&
        !/^(\s*[-*_]\s*){3,}$/.test(lines[i].trim()) &&
        !(lines[i].includes("|") && i + 1 < lines.length && isTableDivider(lines[i + 1]))
      ) {
        pLines.push(lines[i]);
        i += 1;
      }
      const p = el("p", { class: "md-p" });
      pLines.forEach((pl, idx) => {
        if (idx > 0) p.appendChild(document.createElement("br"));
        appendInline(p, pl);
      });
      container.appendChild(p);
    }
  }

  window.AkakiyMarkdown = { render, copyText };
})();
